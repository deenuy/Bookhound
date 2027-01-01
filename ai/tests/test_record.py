"""The record of conversations: nothing is written while it is off, nothing is lost in a crash, and nobody reads what is not theirs."""
import asyncio
import json
import os
import stat
import subprocess
import sys
import uuid
from types import SimpleNamespace

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from bookhound import db, record, spool, story, tracing
from bookhound.agent import ask, personal
from bookhound.config import settings
from bookhound.connector import tools
from bookhound.llm import decide, models
from bookhound.online import errors as online_errors, history, safe_http
from bookhound.retrieval.search import Scope, search_passages
from bookhound.server import app
from test_connector import local_only, reader  # noqa: F401  (fixtures, shared)
from test_connector_transport import live, run_http  # noqa: F401

TABLES = ("conversations", "retrievals", "retrieved_chunks", "citations", "mcp_calls", "egress_log", "memory_changes", "library_events", "system_health", "conversation_summary")
ASKED = "What is reciprocal rank fusion?"
OUTSIDE = "How do I prune an apple tree in winter?"
PRICE = "What was the closing price of gold yesterday?"
ME = {"x-user": "me"}


def empty():
    db.rows("TRUNCATE " + ", ".join(TABLES))
    db.rows("DELETE FROM app_state WHERE key = 'record_conversations'")


@pytest.fixture
def recording(library, monkeypatch, tmp_path):
    empty()
    monkeypatch.setattr(settings(), "record_conversations", True)
    monkeypatch.setattr(settings(), "data_dir", tmp_path)
    monkeypatch.setattr(record, "_swept", float("-inf"))
    record.start()
    token = tracing.run_id.set(None)
    yield monkeypatch
    tracing.run_id.reset(token)
    empty()


def count(table: str, where: str = "true", *params) -> int:
    return db.one(f"SELECT count(*) AS n FROM {table} WHERE {where}", params or None)["n"]


def conversation(id) -> dict:
    return db.one("SELECT * FROM conversations WHERE id = %s", (id,))


def summary(id) -> dict:
    return db.one("SELECT * FROM conversation_summary WHERE conversation_id = %s", (id,))


def run(id) -> dict:
    return db.one("SELECT * FROM agent_runs WHERE id = %s", (id,))


# Off

def test_off_writes_nothing(library, reader, monkeypatch, tmp_path):
    empty()
    monkeypatch.setattr(settings(), "data_dir", tmp_path)
    record.start()
    r = ask(ASKED, Scope("me"))
    record.sent("other", "example.com", "x", "y")
    assert record.recover() == 0 and not record.close(r["id"], "me")
    asyncio.run(tools.find_documents(query="retrieval"))
    record.tend()
    assert {t: count(t) for t in TABLES} == dict.fromkeys(TABLES, 0) and not spool.waiting() and not count("app_state", "key = 'record_conversations'")
    assert run(r["id"])["path"] is run(r["id"])["first_words_ms"] is run(r["id"])["error_code"] is None


# A conversation

def test_a_turn_is_kept_with_its_searches_passages_and_citations(recording):
    r = ask(ASKED, Scope("me"))
    c = conversation(r["id"])
    assert c["user_id"] == "me" and c["client"] == "ask_bookhound_app" and c["ended_at"] is None and c["app_version"] and c["library_snapshot_id"] and c["llm_model"] == "offline" and c["prompt_version"]
    searches = db.rows("SELECT * FROM retrievals WHERE run_id=%s", (r["id"],))
    assert searches and all(x["results_count"] == count("retrieved_chunks", "retrieval_id = %s", x["id"]) for x in searches)
    cited = {(s["document_id"], s["page"]) for s in r["sources"] if s["cited"]}
    assert cited and {(x["document_id"], x["page"]) for x in db.rows("SELECT document_id, page FROM citations WHERE run_id=%s", (r["id"],))} == cited
    assert {(x["document_id"], x["page"]) for x in db.rows("SELECT c.* FROM retrieved_chunks c JOIN retrievals r ON r.id=c.retrieval_id WHERE r.run_id=%s AND c.used_in_answer", (r["id"],))} == cited
    turns = db.rows("SELECT * FROM turns WHERE conversation_id=%s ORDER BY seq", (r["id"],))
    assert [(t["speaker"], t["text"]) for t in turns] == [("user", ASKED), ("bookhound", r["answer"])]
    assert turns[1]["langgraph_path"][0] == "guard" and "verify" in turns[1]["langgraph_path"] and turns[1]["trace_id"] == uuid.UUID(r["id"]).hex
    assert turns[1]["context_used_pct"] is None and turns[1]["total_latency_ms"] == r["latency_ms"]
    q = db.one("SELECT * FROM answer_quality WHERE run_id=%s", (r["id"],))
    assert q["citation_count"] == count("citations", "run_id = %s", r["id"]) and q["no_answer"] is False and q["judge_score"] is None
    assert q["grounded_pct"] == pytest.approx(100 * r["checks"]["supported"] / r["checks"]["claims"], abs=.01)
    h = db.one("SELECT * FROM system_health WHERE run_id=%s", (r["id"],))
    assert h["ram_mb"] > 0 and h["gpu_pct"] is h["ollama_queue"] is h["model_load_ms"] is None


def test_a_question_that_the_library_can_not_answer_is_counted(recording):
    r = ask(OUTSIDE, Scope("me"))
    assert db.one("SELECT no_answer FROM answer_quality WHERE run_id=%s", (r["id"],))["no_answer"]
    assert record.close(r["id"], "me") and summary(r["id"])["no_answer_count"] == 1


def test_a_search_outside_a_conversation_is_not_one_of_its_searches(recording):
    search_passages("fusion", Scope("me"))
    assert not count("retrievals")


# The end

def test_leaving_ends_it_with_a_summary_and_a_later_question_opens_it_again(recording):
    web, r = TestClient(app), ask(ASKED, Scope("me"))
    assert web.post(f"/conversations/{r['id']}/close", headers={"x-user": "you"}).json() == {"ok": False}, "of another reader"
    assert web.post(f"/conversations/{r['id']}/close", headers=ME).json() == {"ok": True}
    c, s = conversation(r["id"]), summary(r["id"])
    assert c["end_reason"] == "user_closed" and c["duration_s"] >= 0 and s["turns"] == s["questions_answered"] == 1 and s["errors"] == 0
    assert s["latency_max_ms"] == r["latency_ms"] and s["citations_total"] and s["books_touched"] and ASKED in s["summary_text"]
    assert not record.close(r["id"], "me"), "it has ended"
    ask("How do I measure relevance?", Scope("me"), thread_id=uuid.UUID(r["id"]))
    assert conversation(r["id"])["ended_at"] is None and count("conversations") == 1
    record.close(r["id"], "me")
    assert summary(r["id"])["turns"] == 2


def test_half_an_hour_of_silence_ends_it_at_the_last_answer(recording):
    r = ask(ASKED, Scope("me"))
    assert record.sweep() == 0
    db.rows("UPDATE agent_runs SET created_at = created_at - make_interval(mins => %s) WHERE id = %s", (record.QUIET_MINUTES + 1, r["id"]))
    record.tend()
    c = conversation(r["id"])
    last = db.one("SELECT created_at + latency_ms * interval '1 millisecond' AS t FROM agent_runs WHERE id=%s", (r["id"],))["t"]
    assert c["end_reason"] == "timeout" and c["ended_at"] == last and count("conversation_summary") == 1


def test_an_answer_that_fails_ends_it_with_an_error(recording):
    recording.setattr("bookhound.agent.graph.GRAPH", None)
    seen = []
    with pytest.raises(AttributeError):
        ask(ASKED, Scope("me"), emit=seen.append)
    id = seen[0]["id"]
    assert conversation(id)["end_reason"] == "engine_error" and run(id)["error_code"] == "INTERNAL"
    assert summary(id)["errors"] == 1 and summary(id)["questions_answered"] == 0


def test_a_reader_who_stops_an_answer_made_no_error(recording):
    def emit(e):
        seen.append(e)
        if e["type"] == "step":
            raise InterruptedError
    seen = []
    with pytest.raises(InterruptedError):
        ask(ASKED, Scope("me"), emit=emit)
    id = seen[0]["id"]
    assert run(id)["error_code"] == "STOPPED" and conversation(id)["ended_at"] is None
    assert record.close(id, "me") and summary(id)["errors"] == 0


KILLED = """
import os, sys, uuid
from bookhound.agent import ask
from bookhound.retrieval.search import Scope

def emit(e):
    if e["type"] == "started":
        print(e["id"], flush=True)
    if e["type"] == "sources" or e["type"] == "step" and e["name"] == "write":
        os._exit(9)  # as the system kills a program: nothing is tidied up
ask("How do I measure relevance?", Scope("me"), thread_id=uuid.UUID(sys.argv[1]), emit=emit)
"""


STARTED = """
from bookhound.server import app
from fastapi.testclient import TestClient
with TestClient(app):  # the service starts again, in a program of its own, because its end closes the connections
    pass
"""


def test_a_crash_loses_nothing_that_was_finished(recording):
    first = ask(ASKED, Scope("me"))
    env = os.environ | {"RECORD_CONVERSATIONS": "on", "DATABASE_URL": settings().database_url, "DATA_DIR": str(settings().data_dir)}
    p = subprocess.run([sys.executable, "-c", KILLED, first["id"]], env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 9, p.stderr[-2000:]
    cut = p.stdout.split()[0]
    assert conversation(first["id"])["ended_at"] is None and not record.close(first["id"], "me"), "an answer seems to be on its way"
    again = subprocess.run([sys.executable, "-c", STARTED], env=env, capture_output=True, text=True, timeout=120)
    assert again.returncode == 0, again.stderr[-2000:]
    assert conversation(first["id"])["end_reason"] == "crash" and run(cut)["error_code"] == "CUT_OFF" and run(cut)["path"][0] == "guard", "as far as it came"
    assert run(first["id"])["answer"] == first["answer"] and count("citations", "run_id = %s", first["id"]) and count("retrievals", "run_id = %s", cut)
    s = summary(first["id"])
    assert (s["turns"], s["questions_answered"], s["errors"]) == (2, 1, 1)


@pytest.mark.parametrize("name", ["conversations", "retrievals"])
def test_a_record_that_fails_costs_no_answer(recording, name):
    db.rows(f"ALTER TABLE {name} RENAME TO away")
    try:
        assert ask(ASKED, Scope("me"))["checks"]["answered"]
    finally:
        db.rows(f"ALTER TABLE away RENAME TO {name}")


# Whose it is

def test_one_reader_never_sees_the_record_of_another(recording):
    r = ask(ASKED, Scope("me"))
    record.close(r["id"], "me")
    assert story.conversation(r["id"], "you") is None and r["answer"][:40] in story.conversation(r["id"], "me")
    assert "Nothing." in story.report("you").split("## Slowest")[1] and "fusion" in story.report("me").split("## Slowest")[1]


def test_a_reader_who_refused_has_no_record_but_what_left_is_noted(recording):
    db.rows("INSERT INTO accounts (user_id, record_activity) VALUES ('shy', false) ON CONFLICT (user_id) DO UPDATE SET record_activity = false")
    try:
        ask(ASKED, Scope("shy"))
        personal.save("shy", personal.Profile())
        with record.about("shy", "a book"):
            record.sent("web_search", "example.com", "a book", "ONLINE_SEARCH")
        assert not any(count(t) for t in TABLES if t != "egress_log") and count("egress_log", "user_id = 'shy'") == 1
    finally:
        db.rows("DELETE FROM reader_profiles WHERE user_id = 'shy'")
        db.rows("DELETE FROM accounts WHERE user_id = 'shy'")


def test_a_collection_that_opted_out_never_gets_into_the_record(recording):
    shut = [d["id"] for d in db.rows("SELECT id FROM documents WHERE collection = 'Client matters'")]
    r = ask("What does the premises liability file say about slip and fall?", Scope("lawyer"))
    record.close(r["id"], "lawyer")
    assert shut and count("retrieved_chunks") and not count("retrieved_chunks", "document_id = ANY(%s)", shut) and not count("citations", "document_id = ANY(%s)", shut)


def test_a_book_that_is_closed_later_is_gone_from_the_story(recording):
    r = ask(ASKED, Scope("me"))
    record.close(r["id"], "me")
    book = db.one("SELECT d.title, d.collection, c.statement FROM documents d JOIN citations c ON c.document_id = d.id WHERE c.run_id=%s LIMIT 1", (r["id"],))
    told = story.conversation(r["id"], "me")
    assert book["title"] in told and book["statement"][:30] in told
    was = db.one("SELECT members FROM collections WHERE name=%s", (book["collection"],))["members"]
    db.rows("UPDATE collections SET members = '{lawyer}' WHERE name=%s", (book["collection"],))
    try:
        told = story.conversation(r["id"], "me")
        assert book["title"] not in told and book["statement"][:30] not in told and r["answer"][:30] not in told and story.HIDDEN in told
        assert book["title"] not in story.report("me")
    finally:
        db.rows("UPDATE collections SET members = %s WHERE name=%s", (was, book["collection"]))


def test_what_is_deleted_takes_its_record_along(recording):
    r = ask(ASKED, Scope("me"))
    record.sent("model_service", "example.com", ASKED, "a test", work=r["id"])
    record.close(r["id"], "me")
    db.rows("DELETE FROM agent_runs WHERE user_id = 'me' AND (id = %s OR thread_id = %s)", (r["id"], r["id"]))  # as api/src/notebooks.ts does it
    assert {t: count(t) for t in TABLES} == dict.fromkeys(TABLES, 0)
    sid = str(uuid.uuid4())
    db.rows("INSERT INTO searches (id, user_id, query, mode, results, latency_ms) VALUES (%s, 'me', 'rank', 'hybrid', 0, 1)", (sid,))
    record.sent("model_service", "example.com", "rank", "a test", work=sid)
    assert count("egress_log") == 1
    db.rows("DELETE FROM searches WHERE id=%s", (sid,))
    assert not count("egress_log"), "a search that is forgotten takes along what was sent for it"


# What leaves the computer

def last() -> dict | None:
    return db.one("SELECT destination, host, exact_text_sent AS text, user_id, query FROM egress_log ORDER BY id DESC LIMIT 1")


def test_every_online_request_is_noted_before_it_leaves_and_forgotten_with_the_search(recording):
    noted = []

    def web(request):
        noted.append(count("egress_log"))
        return httpx.Response(302, headers={"location": "https://openlibrary.org/two"}) if request.url.path == "/one" else httpx.Response(200, json={})
    go = lambda method, url, **kw: safe_http.call(method, url, hosts={"openlibrary.org"}, accept={"application/json"}, max_bytes=99, timeout=5, transport=httpx.MockTransport(web), resolve=lambda *a: None, **kw)  # noqa: E731
    with record.about("me", "Rank Fusion"):
        go("GET", "https://openlibrary.org/one?q=rank+fusion")
        assert noted == [1, 2] and last() == {"destination": "book_metadata_api", "host": "openlibrary.org", "text": "GET https://openlibrary.org/two", "user_id": "me", "query": "Rank Fusion"}
        with pytest.raises(online_errors.OnlineError):
            go("GET", "https://elsewhere.example/")
        assert count("egress_log") == 2, "a request that was refused never left"
        go("POST", "https://openlibrary.org/mcp", body={"query": "rank fusion é"}, purpose="web_search")
    assert last()["destination"] == "web_search" and last()["text"].endswith('{"query": "rank fusion é"}')
    id = history.add_search("me", "rank fusion", [])
    record.forget_online("you", id)
    assert count("egress_log") == 3
    history.forget("me", id)
    assert not count("egress_log")


def test_the_pools_of_the_online_search_know_the_reader(recording):
    from bookhound.online.graph import COVER_POOL, SEARCH_POOL
    with record.about("me", "a book"):
        for pool in (SEARCH_POOL, COVER_POOL):
            pool.submit(record.sent, "web_search", "example.com", "a book", "a test").result()
    assert count("egress_log", "user_id = 'me' AND query = 'a book'") == 2


def test_a_model_elsewhere_is_noted_and_one_at_home_is_not(recording):
    answer = httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    hooks = {"chat and embeddings": models._client("https://api.example.com/v1")._client.event_hooks, "decisions": decide._http().event_hooks}
    for hook in hooks.values():
        client, before = httpx.Client(event_hooks=hook, transport=answer), count("egress_log")
        client.post("http://127.0.0.1:11434/v1/chat/completions", json={"q": "at home"})
        client.get("https://api.example.com/v1/models")
        assert count("egress_log") == before, "at home, and a request that carries nothing"
        client.post("https://api.example.com/v1/chat/completions", json={"q": "a question", "image": "data:image/png;base64,QUJDRA=="}, headers={"authorization": "Bearer secret-key"})
        row = last()
        assert count("egress_log") == before + 1 and row["destination"] == "model_service" and "a question" in row["text"] and "[a picture of" in row["text"]
        assert "secret-key" not in row["text"] and "QUJD" not in row["text"]


def test_what_goes_to_a_langfuse_elsewhere_is_noted(recording):
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    r = ask(ASKED, Scope("me"))
    recording.setattr(OTLPSpanExporter, "export", lambda self, spans: "sent")
    made = tracing._noted(SimpleNamespace(langfuse_base_url="https://trace.example.com", langfuse_public_key="pk", langfuse_secret_key="sk"))
    span = SimpleNamespace(to_json=lambda indent: '{"name": "guard"}', context=SimpleNamespace(trace_id=uuid.UUID(r["id"]).int))
    assert made["span_exporter"].export([span]) == "sent"
    assert db.one("SELECT run_id::text, destination, host, exact_text_sent AS t FROM egress_log") == {"run_id": r["id"], "destination": "trace_service", "host": "trace.example.com", "t": '{"name": "guard"}'}
    httpx.Client(event_hooks=made["httpx_client"].event_hooks, transport=httpx.MockTransport(lambda q: httpx.Response(200))).post("https://trace.example.com/api/public/ingestion", json={"score": 1})
    assert last()["destination"] == "trace_service" and last()["text"].endswith('{"score":1}')


def test_a_model_that_is_downloaded_is_noted(recording):
    recording.setattr(models, "_ollama", lambda: "http://ollama")
    recording.setattr(models, "status", lambda: {"models": [{"name": "small:1b", "installed": False}, {"name": "here:1b", "installed": True}]})
    recording.setattr(models.httpx, "stream", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("no")))
    try:
        list(models.download())
    except Exception:  # only the note matters here
        pass
    assert [(x["destination"], x["exact_text_sent"]) for x in db.rows("SELECT * FROM egress_log")] == [("model_download", "small:1b")]


# Memory and the library

def test_memory_is_named_and_never_repeated(recording):
    personal.save("me", p := personal.Profile(about="An unusual occupation"))
    personal.save("me", p)
    personal.forget("me")
    rows = db.rows("SELECT action, store, fields FROM memory_changes WHERE user_id='me' ORDER BY id")
    assert [(x["action"], x["fields"]) for x in rows] == [("add", ["about"]), ("update", ["about"]), ("delete", [])] and "unusual" not in json.dumps(rows)


def test_changes_of_the_library_are_recorded_while_it_is_on(recording):
    d = db.one("SELECT id, title, collection FROM documents WHERE stage='ready' LIMIT 1")
    again = lambda: [db.rows("UPDATE documents SET stage=%s WHERE id=%s", (s, d["id"])) for s in ("extracted", "ready")]  # noqa: E731
    again()
    new = db.one("""INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage) VALUES ('new', 'new.pdf', %s, '.pdf', 1, 1, 'A new book', 'extracted') RETURNING id""", (d["collection"],))["id"]
    db.rows("UPDATE documents SET stage='ready' WHERE id=%s", (new,))
    db.rows("DELETE FROM documents WHERE id=%s", (new,))
    assert [(e["event"], e["title"]) for e in db.rows("SELECT event, title FROM library_events ORDER BY id")] == [("reindexed", d["title"]), ("book_added", "A new book"), ("book_removed", "A new book")]
    recording.setattr(settings(), "record_conversations", False)
    record.start()
    again()
    assert count("library_events") == 3


# The connector

def test_the_ids_of_another_app_reach_the_record_without_a_write_by_the_connector(recording, reader, live):
    turn, trace = "turn-7f3a", "0123456789abcdef0123456789abcdef"

    async def action(session):
        await session.call_tool("bookhound_search_passages", {"query": "rank fusion"}, meta={"turn_id": turn, "trace_id": trace})
        await session.call_tool("bookhound_read_pages", {"document_id": 1, "start_page": 1, "end_page": 9}, meta={"turn_id": "no id; at all", "trace_id": 5})
        return await session.call_tool("bookhound_find_documents", {"query": "retrieval"})
    assert not run_http(live, action).is_error
    files = spool.waiting()
    assert len(files) == 3 and not count("mcp_calls") and stat.S_IMODE(files[0].stat().st_mode) == 0o600
    (spool.folder() / "0.json").write_text("half a fi")
    assert record.take_in() == 4 and not spool.waiting()
    rows = db.rows("SELECT * FROM mcp_calls ORDER BY created_at")
    assert [(x["tool_name"], x["status"], x["turn_id"], x["trace_id"]) for x in rows] == [("bookhound_search_passages", "ok", turn, trace), ("bookhound_read_pages", "refused", None, None), ("bookhound_find_documents", "ok", None, None)]
    assert all(x["caller"] == "project-a" and x["user_id"] == "me" for x in rows) and rows[0]["args"]["query"] == "rank fusion" and rows[0]["result_summary"]["count"]
    told = story.calls(turn, "me")
    assert trace in told and story.calls(trace, "me").split("\n")[1:] == told.split("\n")[1:] and story.calls(turn, "you") is None
    title = db.one("SELECT title FROM documents WHERE id=%s", (rows[0]["result_summary"]["documents"][0]["document_id"],))["title"]
    assert title in told and title not in json.dumps(rows, default=str), "the record holds numbers, and the title comes from the catalogue"


def test_the_connector_stays_read_only_while_it_records(recording, reader, local_only):
    record.sent("model_service", "example.com", "a query", "a test")
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        db.rows("INSERT INTO mcp_calls (id, user_id, caller, tool_name, status, duration_ms, created_at) VALUES (gen_random_uuid(), 'me', 'x', 'y', 'ok', 1, now())")
    [f] = spool.waiting()
    assert json.loads(f.read_text())["user"] == "me"
    db.read_only(False)
    assert record.take_in() == 1 and last()["text"] == "a query"


# Keeping

def test_old_details_go_only_when_the_owner_said_so(recording):
    r = ask(ASKED, Scope("me"))
    record.close(r["id"], "me")
    db.rows("UPDATE retrievals SET created_at = created_at - interval '40 days'")
    assert record.tidy() == {} and count("retrievals")
    recording.setattr(settings(), "record_keep_days", 30)
    assert record.tidy()["retrievals"] and not count("retrievals") and not count("retrieved_chunks")
    assert count("conversation_summary") and count("citations") and run(r["id"])["answer"]


def test_the_story_and_the_report_hold_what_was_recorded(recording):
    r = ask(ASKED, Scope("me"))
    ask(OUTSIDE, Scope("me"), thread_id=uuid.UUID(r["id"]))
    assert "no summary yet" in story.conversation(r["id"], "me")
    recording.setattr(settings(), "books_only", True)
    ask(PRICE, Scope("me"), thread_id=uuid.UUID(r["id"]))
    record.close(r["id"], "me")
    told = story.conversation(r["id"], "me")
    assert all(x in told for x in ("## Turn 1", "## Turn 2", ASKED, OUTSIDE, "### Search 1.1", "### Citations of turn 1", "### Left the computer in turn 1", "user_closed", "## Summary"))
    report = story.report("me")
    gaps = report.split("## Questions without")[1].split("\n## ")[0]
    assert all(f"## {name}" in report for name in story.REPORT) and f"{OUTSIDE} | nothing in the library" in gaps and f"{PRICE} | no book can answer it" in gaps and ASKED not in gaps


def test_the_schema_can_be_applied_again(recording):
    r = ask(ASKED, Scope("me"))
    db.migrate()
    db.migrate()
    assert conversation(r["id"]) and count("retrievals")
