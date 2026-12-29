"""Every AI feature is a graph, and every run of a graph is one trace. Spans are collected in memory, nothing is sent."""
import json
from functools import lru_cache

import pytest
from langfuse import Langfuse
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from bookhound import db, tracing
from bookhound.agent import ask
from bookhound.ingestion import ingest
from bookhound.retrieval import recommend
from bookhound.retrieval.search import Scope, search_passages


@lru_cache  # the client keeps one connection for each key, so each mode has one collector
def collector(content: bool):
    return Traces(content)


class Traces:
    def __init__(self, content: bool):
        self.out = InMemorySpanExporter()
        self.scores = []
        self.lf = Langfuse(public_key=f"pk-test-{content}", secret_key="sk-test", base_url="http://127.0.0.1:9", span_exporter=self.out,
                           tracer_provider=TracerProvider(), mask=None if content else tracing._withhold)
        self.lf.create_score = lambda **kw: self.scores.append(kw)

    def spans(self):
        self.lf._resources.tracer_provider.force_flush()
        return self.out.get_finished_spans()

    def names(self):
        return [s.name for s in self.spans()]

    def text(self):
        return json.dumps([[s.name, dict(s.attributes)] for s in self.spans()], default=str)


@pytest.fixture(params=[False, True], ids=["text withheld", "text kept"])
def traces(library, monkeypatch, request):
    t = collector(request.param)
    t.content = request.param
    t.scores.clear()
    monkeypatch.setattr(tracing, "_langfuse", lambda: t.lf)
    t.spans()  # what the test before left in the queue
    t.out.clear()
    return t


def test_an_answer_is_one_trace_with_every_step(traces):
    r = ask("Why does reciprocal rank fusion use ranks instead of scores?", Scope("reader@example.org"))
    assert {"ask_bookhound", "plan", "act", "write", "verify", "search", "by_words", "by_meaning", "combine", "explain", "embed_query"} <= set(traces.names())
    assert {f"{s.context.trace_id:032x}" for s in traces.spans()} == {r["id"].replace("-", "")}  # the same id as the row in Postgres
    assert {s["name"] for s in traces.scores} >= {"answered", "statements supported"}
    assert "reader@example.org" not in traces.text()
    assert ("reciprocal rank" in traces.text()) == traces.content


def test_a_trace_of_the_web_framework_does_not_swallow_ours(traces):
    """FastAPI opens a span for each request once Langfuse has set the global provider. The run must still get its own id, reader and conversation."""
    with TracerProvider().get_tracer("fastapi").start_as_current_span("POST /ask"):
        r = ask("Why does reciprocal rank fusion use ranks instead of scores?", Scope("reader@example.org"))
        with tracing.trace("recommend", user="reader@example.org"):
            pass
    ours = [s for s in traces.spans() if s.name != "recommend"]
    assert {f"{s.context.trace_id:032x}" for s in ours} == {r["id"].replace("-", "")}
    assert {s.attributes.get("session.id") for s in ours} == {r["id"]} and all(s.attributes.get("user.id") for s in ours)
    [other] = [s for s in traces.spans() if s.name == "recommend"]
    assert other.attributes.get("user.id") and other.context.trace_id != ours[0].context.trace_id


def test_every_stage_of_a_book_is_traced(traces, tmp_path):
    (tmp_path / "harbour.md").write_text("# Harbour log\n\n" + "The keeper wrote the weather down every morning. " * 400)
    ingest.add_documents(tmp_path)
    ingest.process_documents()
    d = db.one("SELECT id, stage FROM documents WHERE starts_with(path, %s)", (str(tmp_path),))
    names = traces.names()
    assert d["stage"] == "ready" and {"ingest: identify", "ingest: extract", "ingest: embed"} <= set(names)
    assert {"read_first_pages", "identify_document", "rules", "embed_summary", "save_catalogue", "read_text_layer", "split_passages", "embed_passages"} <= set(names)
    assert {s.attributes.get("session.id") for s in traces.spans()} == {f"document {d['id']}"}  # a book's stages are read together
    assert "The keeper wrote" not in traces.text() or traces.content
    db.rows("DELETE FROM documents WHERE id=%s", (d["id"],))


def test_a_collection_that_opted_out_leaves_no_text_in_a_trace(traces, tmp_path):
    (tmp_path / "sealed.md").write_text("# Sealed matter Quillfeather\n\n" + "Nobody else may read this. " * 60)
    db.rows("INSERT INTO collections (name, ai_enabled) VALUES ('Sealed traces', false) ON CONFLICT DO NOTHING")
    ingest.add_documents(tmp_path, "Sealed traces")
    ingest.process_documents()
    assert "ingest: extract" in traces.names() and "embed" not in traces.names()
    assert "Quillfeather" not in traces.text() and "Nobody else" not in traces.text()
    db.rows("DELETE FROM documents WHERE collection='Sealed traces'")


def test_recommendations_are_one_trace(traces):
    recommend.recommend("me", 5)
    assert {"recommend", "interests", "by_content", "by_session", "by_answers", "by_clicks", "by_novelty", "rank", "pick"} == set(traces.names())


def test_giving_way_is_not_an_error_and_a_failure_is(traces):
    with pytest.raises(ingest.Yielded), tracing.trace("pause"):
        raise ingest.Yielded
    with pytest.raises(ValueError), tracing.trace("broken"):
        raise ValueError("bad file")
    assert {s.name: s.status.status_code.name == "ERROR" for s in traces.spans()} == {"pause": False, "broken": True}


def test_an_unusable_answer_is_visible_in_the_trace(traces, monkeypatch):
    """The run goes on without the model, so without this mark nobody would ever know that it failed."""
    from types import SimpleNamespace as N

    from bookhound.ingestion.identify import Identity
    from bookhound.llm import models
    monkeypatch.setattr(models, "_create_json", lambda *_: N(choices=[N(message=N(content='{"title": "A secret title"}'))], usage=None))
    with pytest.raises(ValueError), tracing.trace("ingest"):
        models.ask_json("identify", Identity, "", "")
    call = next(s for s in traces.spans() if s.name == "identify")
    marked = json.dumps(dict(call.attributes))
    assert "WARNING" in marked and "authors: missing" in marked and "v1 " in marked  # what was wrong, and which prompt it was
    assert ("A secret title" in marked) == traces.content
    assert db.one("SELECT ok FROM model_calls ORDER BY id DESC LIMIT 1")["ok"] is False


def test_test_questions_are_kept_apart_from_use(traces):
    with tracing.trace("ask_bookhound", user="eval"):
        pass
    with tracing.trace("search", user="reader@example.org"):
        pass
    where = {s.name: s.attributes.get("langfuse.environment") for s in traces.spans()}
    assert where["ask_bookhound"] == "eval" and where["search"] != "eval"


def test_a_readers_verdict_reaches_the_trace_once(traces):
    from fastapi.testclient import TestClient

    from bookhound.server import app
    run = ask("Why does reciprocal rank fusion use ranks instead of scores?", Scope("reader@example.org"))["id"]
    web = TestClient(app)
    for good, step in ((False, "write"), (True, None)):
        db.rows("INSERT INTO reviews (run_id, good, step, note) VALUES (%s,%s,%s,'private words') ON CONFLICT (run_id) DO UPDATE SET good=excluded.good, step=excluded.step", (run, good, step))
        assert web.post(f"/reviews/{run}/trace", headers={"x-user": "reader@example.org"}).json() == {"ok": True}
    assert web.post(f"/reviews/{run}/trace", headers={"x-user": "someone@example.org"}).json() == {"ok": False}
    sent = [s for s in traces.scores if s["name"].startswith("reader: ")]
    assert [s["value"] for s in sent] == [0.0, "write", 1.0, "nothing"]
    assert len({s["score_id"] for s in sent}) == 2  # the second verdict replaces the first
    assert "private words" not in json.dumps(sent)


def test_a_thumb_reaches_the_trace_without_the_comment(traces):
    from fastapi.testclient import TestClient

    from bookhound.server import app
    run = ask("Why does reciprocal rank fusion use ranks instead of scores?", Scope("reader@example.org"))["id"]
    web = TestClient(app)
    db.rows("""INSERT INTO answer_feedback (run_id, user_id, page, workflow, good, reasons, comment)
               VALUES (%s, 'reader@example.org', 'ask', 'ask', false, '{too_long,inaccurate}', 'private words')""", (run,))
    assert web.post(f"/runs/{run}/feedback/trace", headers={"x-user": "someone@example.org"}).json() == {"ok": False}
    assert web.post(f"/runs/{run}/feedback/trace", headers={"x-user": "reader@example.org"}).json() == {"ok": True}
    db.rows("DELETE FROM answer_feedback WHERE run_id=%s", (run,))
    web.post(f"/runs/{run}/feedback/trace", headers={"x-user": "reader@example.org"})
    sent = [s for s in traces.scores if s["name"].startswith("reader: ")]
    assert [s["value"] for s in sent] == ["down", "inaccurate, too_long", "taken back", "nothing"]
    assert len({s["score_id"] for s in sent}) == 2 and "private words" not in json.dumps(sent)


def test_search_runs_only_the_retriever_it_needs(traces):
    search_passages('"rank fusion"', Scope("me"))
    assert "by_words" in traces.names() and "by_meaning" not in traces.names()
