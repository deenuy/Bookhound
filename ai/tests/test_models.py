"""Exercises the real model client against a stub HTTP server, including the failure paths."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from bookhound import db
from bookhound.llm import models, offline
from bookhound.agent import ask
from bookhound.config import settings
from bookhound.retrieval.search import Scope

REPLIES: dict[str, list] = {}
SEEN: list[dict] = []
NO_GRAMMAR: set[str] = set()  # models that answer 501 to structured output
NOUL: dict[str, float] = {}  # word in the question -> probability returned


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *_): pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        SEEN.append(body)
        if self.path == "/v1/systemone":
            out = {}
            for name, q in body["questions"].items():
                if q["type"] == "choice":
                    rest = (1 - 0.95) / (len(q["criteria"]) - 1)
                    out[name] = {"type": "choice", "choice": "report", "confidence": 0.9, "probabilities": {k: 0.95 if k == "report" else rest for k in q["criteria"]}}
                else:
                    out[name] = {"type": "noul", "noul": next((p for w, p in NOUL.items() if w in q["instructions"]), 0.5)}
            return self.reply({"model": body["model"], "answers": out, "usage": {"input_tokens": 11, "output_tokens": 1}})
        if self.path.endswith("/embeddings"):
            texts = [t.removeprefix(models.QUERY_INSTRUCTION) for t in body["input"]]
            return self.reply({"object": "list", "model": "m", "data": [{"object": "embedding", "index": i, "embedding": v.tolist()} for i, v in enumerate(offline.embed(texts))], "usage": {"prompt_tokens": 9, "total_tokens": 9}})
        if "response_format" in body and body["model"] in NO_GRAMMAR:
            return self.reply({"error": {"message": "structured output is unavailable"}}, 501)
        kind = body["response_format"]["json_schema"]["name"] if "response_format" in body else "write"
        text = REPLIES[kind].pop(0)
        if not body.get("stream"):
            return self.reply({"id": "1", "object": "chat.completion", "created": 0, "model": "m", "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}], "usage": {"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12}})
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for part in text.split(" "):
            self.wfile.write(("data: " + json.dumps({"id": "1", "object": "chat.completion.chunk", "created": 0, "model": "m", "choices": [{"index": 0, "delta": {"content": part + " "}}]}) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def reply(self, obj, status=200):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def live(library, monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    # Running text here: it is what is left when a form can not be filled in. The forms have a file of their own, test_blocks.py.
    for k, v in {"model_provider": "openai_compatible", "model_base_url": url, "embed_base_url": url, "answer_mode": "prose"}.items():
        monkeypatch.setattr(settings(), k, v)
    REPLIES.clear()
    SEEN.clear()
    NOUL.clear()
    monkeypatch.setattr(settings(), "decision_base_url", url.removesuffix("/v1"))
    yield
    server.shutdown()


def plan(*queries, simple=False):
    return json.dumps({"question": "q", "simple": simple, "parts": list(queries), "calls": [{"tool": "search_passages", "why": "x", "query": q} for q in queries]})


def test_full_run_reflects_then_revises(live):
    REPLIES.update(
        Plan=[plan("reciprocal rank fusion")],
        Reflection=[json.dumps({"missing": ["reranking"], "calls": [{"tool": "search_passages", "why": "find reranking", "query": "cross-encoder reranks candidates"}]}), json.dumps({"missing": [], "calls": []})],
        write=["Fusion uses ranks because raw scores differ [1]. The moon is made of cheese [1].", "Fusion uses ranks because raw scores differ [1]."],
        Verdicts=[json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}, {"claim": 1, "supported": False, "reason": "not in passage"}]}),
                  json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})])
    events = []
    r = ask("How do fusion and reranking work?", Scope("me"), emit=events.append)
    assert "cheese" not in r["answer"] and r["checks"]["supported"] == 1
    assert [s["name"] for s in r["steps"]] == ["plan", "act", "reflect", "act", "reflect", "write", "verify", "write", "verify"]
    assert any(e["type"] == "token" for e in events) and events[-1]["type"] == "done"


def test_the_answer_is_saved_before_questions_are_suggested(live):
    from bookhound import db
    good = json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})
    ask_next = ["How large should chunks be?", "What about chunk size?", "Who won the football cup?", "Chunks are nice", "How large should the chunks be?"]
    REPLIES.update(Plan=[plan("chunk size", simple=True).replace('"q"', '"What about chunk size?"')] * 2, write=["Large chunks blur the vector [1]."] * 2, Verdicts=[good] * 2, FollowUps=[json.dumps({"follow_ups": [{"label": "Next", "query": q} for q in ask_next]}), "nope", "nope"])
    events = []

    def emit(e):
        events.append(e)
        if e["type"] == "done":  # what a reader who leaves now would find in the list of earlier questions
            assert db.one("SELECT answer FROM agent_runs WHERE id=%s", (e["id"],))["answer"].startswith("Large chunks")
            assert REPLIES["FollowUps"]  # and nothing was asked of the model yet
    r = ask("What about chunk size?", Scope("me"), emit=emit, follow_ups=True)
    assert [e["type"] for e in events][-2:] == ["done", "step"]
    assert events[-1]["questions"] == ["How large should chunks be?"]  # not the same question again, nothing the passages do not hold, nothing said twice
    assert db.one("SELECT steps FROM agent_runs WHERE id=%s", (r["id"],))["steps"][-1]["name"] == "suggest"
    assert ask("What about chunk size?", Scope("me"), follow_ups=True)["checks"]["supported"] == 1  # a model that can not suggest costs nothing


def test_a_late_answer_is_not_written_again_but_still_gets_questions(live, monkeypatch):
    monkeypatch.setattr("bookhound.agent.graph.MAX_SECONDS", -1)
    REPLIES.update(Plan=[plan("chunk size", simple=True)], write=["Large chunks blur the vector [1]. The moon is made of cheese [1]."],
                   Verdicts=[json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}, {"claim": 1, "supported": False, "reason": "not in passage"}]})],
                   FollowUps=[json.dumps({"follow_ups": [{"label": "Chunk size", "query": "How large should chunks be?"}]})])
    events = []
    r = ask("What about chunk size?", Scope("me"), emit=events.append, follow_ups=True)
    assert len(r["checks"]["unsupported"]) == 1 and [e["type"] for e in events].count("done") == 1
    assert events[-1]["questions"] == ["How large should chunks be?"]


def test_code_that_is_not_in_the_passages_is_reported(live):
    text = "Large chunks blur the vector [1].\n\n```python\nimport antigravity\nlaunch(rocket, orbit=7)\n```"
    REPLIES.update(Plan=[plan("chunk size", simple=True)], write=[text, text], Verdicts=[json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})] * 2)
    bad = ask("What about chunk size?", Scope("me"))["checks"]["unsupported"]
    assert [(b["text"], b["reason"]) for b in bad] == [("Code: import antigravity", "this code is not in the passages")]


def test_bad_json_is_repaired_once(live):
    REPLIES.update(Plan=["not json", plan("chunk size", simple=True)], write=["Large chunks blur the vector [1]."], Verdicts=[json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})])
    assert ask("What about chunk size?", Scope("me"))["checks"]["supported"] == 1


def test_planner_failure_degrades_to_search(live):
    REPLIES.update(Plan=["nope", "nope"], write=["Large chunks blur the vector [1]."], Verdicts=["nope", "nope"])
    r = ask("What goes wrong when chunks are too large?", Scope("me"))
    assert r["sources"] and r["checks"]["complete"] is False  # an unfinished check is reported as unfinished


def test_invented_citation_is_caught(live):
    REPLIES.update(Plan=[plan("chunk size", simple=True)], write=["Large chunks blur the vector badly [99].", "Large chunks blur the vector badly [99]."], Verdicts=[])
    r = ask("What about chunk size?", Scope("me"))
    assert r["checks"]["unsupported"][0]["reason"] == "cites a passage that does not exist"


def test_queries_carry_the_instruction_and_documents_do_not(live):
    models.embed(["a"], query=True)
    models.embed(["a"])
    assert SEEN[0]["input"][0].startswith("Instruct:") and SEEN[1]["input"] == ["a"]


def test_a_stopped_run_asks_the_model_nothing_more(live):
    def gone(e):
        if e["type"] != "started":
            raise InterruptedError
    REPLIES.update(Plan=[plan("x")])
    with pytest.raises(InterruptedError):
        ask("anything here", Scope("me"), emit=gone)
    assert not REPLIES["Plan"] and len(SEEN) == 1


def use_decisions(monkeypatch, yes=0.9, no=0.1):
    for k, v in {"decision_model": "tev1", "decide_yes_at": yes, "decide_no_at": no}.items():
        monkeypatch.setattr(settings(), k, v)


def test_sure_decisions_skip_the_llm(live, monkeypatch):
    use_decisions(monkeypatch)
    NOUL.update({"chunk": 0.97, "chunks": 0.96})
    REPLIES.update(Plan=[plan("large chunk size")], write=["Large chunks blur the vector [1]."])  # no Reflection or Verdicts queued
    r = ask("What about chunk size?", Scope("me"))
    assert {k: v for k, v in r["checks"].items() if k != "labels"} == {"answered": True, "claims": 1, "supported": 1, "unsupported": [], "complete": True, "measured": {"arguments_valid": True, "citation_support": 1.0}}


def test_unsure_decisions_escalate_and_become_labels(live, monkeypatch):
    use_decisions(monkeypatch)
    NOUL.update({"blur": 0.6, "part": 0.97})
    REPLIES.update(Plan=[plan("chunk size")], write=["Large chunks blur the vector [1]."], Verdicts=[json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})])
    r = ask("What about chunk size?", Scope("me"))
    row = db.one("SELECT * FROM decisions WHERE run_id=%s AND kind='support'", (r["id"],))
    assert (row["accepted"], row["final"]) == (False, True) and abs(row["probability"] - 0.6) < 1e-5


def test_default_thresholds_accept_nothing(live, monkeypatch):
    use_decisions(monkeypatch, 1.01, -0.01)
    NOUL.update({"blur": 1.0})
    REPLIES.update(Plan=[plan("chunk size", simple=True)], write=["Large chunks blur the vector [1]."], Verdicts=[json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})])
    ask("What about chunk size?", Scope("me"))
    assert not REPLIES["Verdicts"]  # the LLM was still asked


def test_decision_server_down_falls_back(live, monkeypatch):
    use_decisions(monkeypatch)
    monkeypatch.setattr(settings(), "decision_base_url", "http://127.0.0.1:9")
    REPLIES.update(Plan=[plan("chunk size", simple=True)], write=["Large chunks blur the vector [1]."], Verdicts=[json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})])
    assert ask("What about chunk size?", Scope("me"))["checks"]["complete"]


def test_document_type_from_decision_model(live, monkeypatch, tmp_path):
    from bookhound.ingestion.extract import Front
    from bookhound.ingestion.identify import identify
    use_decisions(monkeypatch)
    d = identify(Front(20, ["Some prose with no signals at all"]), tmp_path / "x.pdf")
    assert (d["doc_type"], d["type_source"], d["models"]) == ("report", "decision", [settings().decision_model])


def test_a_prompt_on_trial_reaches_the_model(live, tmp_path, monkeypatch):
    import shutil

    from bookhound import prompts
    shutil.copytree(prompts.HERE, tmp_path / "prompts")
    monkeypatch.setattr(prompts, "HERE", tmp_path / "prompts")
    (tmp_path / "prompts" / "write" / "v99.md").write_text("Answer in one line.")
    for trial, told in (({}, "You answer from the numbered passages only."), ({"write": "v99"}, "Answer in one line.")):
        SEEN.clear()
        REPLIES.update(Plan=[plan("chunk size", simple=True)], write=["Large chunks blur the vector [1]."], Verdicts=[json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})])
        with prompts.trying(trial):
            ask("What about chunk size?", Scope("me"))
        systems = [b["messages"][0]["content"] for b in SEEN if "messages" in b]
        assert [x.startswith(told) for x in systems] == [False, True, False]


FOUND = {"doc_type": "report", "confidence": 0.9, "evidence": ["logo"], "title": "Seen Title", "authors": ["Ada Seen"], "year": 2020, "publisher": "Seen House",
         "summary": "What it covers.", "topics": ["Databases", "Not on the list"]}


def _book(**more):
    from bookhound.ingestion.extract import Front
    return Front(300, ["A Handbook", "Copyright 2021. All rights reserved."], images=[b"jpeg"], headline="A Handbook", **more)


def test_vision_fills_gaps_without_overruling_sure_rules(live, tmp_path):
    from bookhound.ingestion.identify import identify
    REPLIES["Identity"] = [json.dumps(FOUND)]
    d = identify(_book(), tmp_path / "x.pdf")
    assert (d["doc_type"], d["type_source"], d["title"], d["year"]) == ("book", "rules", "A Handbook", 2021)  # known already
    assert (d["authors"], d["publisher"], d["topics"]) == (["Ada Seen"], "Seen House", ["Databases"])
    assert d["models"] == [settings().vision_model]  # kept with the entry, so that the Ingestion page can name it
    SEEN.clear()
    assert identify(_book(meta_title="A Handbook", meta_author="Known Writer"), tmp_path / "x.pdf")["authors"] == ["Known Writer"]
    assert SEEN == []  # nothing was missing, so nothing was asked


def test_an_unusable_vision_answer_leaves_the_rules(live, tmp_path):
    from bookhound.ingestion.identify import identify
    REPLIES["Identity"] = ["not json", "still not json"]
    d = identify(_book(), tmp_path / "x.pdf")
    assert (d["doc_type"], d["title"], d["authors"]) == ("book", "A Handbook", []) and "no usable answer" in d["evidence"][-1] and d["models"] == []


def test_a_collection_that_opted_out_reaches_no_model(live, tmp_path, monkeypatch):
    from bookhound.ingestion import ingest, ocr
    from test_library import _scan
    monkeypatch.setattr(settings(), "ocr_model", "ocr-test")
    monkeypatch.setattr(settings(), "vision_mode", "always")
    use_decisions(monkeypatch)
    monkeypatch.setattr(ocr, "engine", lambda: ("fake", lambda _, pages: ["Words that were read from the page by the classical engine." for _ in pages]))
    db.rows("INSERT INTO collections (name, ai_enabled) VALUES ('Sealed', false) ON CONFLICT (name) DO UPDATE SET ai_enabled=false")
    _scan(tmp_path / "sealed.pdf")
    ingest.add_documents(tmp_path, "Sealed")
    ingest.process_documents()
    d = db.one("SELECT * FROM documents WHERE collection='Sealed'")
    assert (d["stage"], d["extractor"]) == ("ready", "fake") and SEEN == []
    db.rows("DELETE FROM documents WHERE id=%s", (d["id"],))


def test_vision_ocr_is_used_only_when_it_agrees_and_goes_when_ai_is_turned_off(live, tmp_path, monkeypatch):
    from bookhound.ingestion import ingest, ocr
    from test_library import _scan
    words = "The keeper wrote the weather down every morning before the boats left the harbour."
    monkeypatch.setattr(settings(), "ocr_model", "ocr-test")
    monkeypatch.setattr(settings(), "vision_mode", "off")
    monkeypatch.setattr(ocr, "engine", lambda: ("fake", lambda _, pages: [words for _ in pages]))
    REPLIES["write"] = [f"```markdown\n## Log\n{words}\n```", "Something else entirely, which nobody ever wrote on this page.", words[:30]]
    _scan(tmp_path / "log.pdf")
    ingest.add_documents(tmp_path, "Logs")
    ingest.run_stage("identify", ingest.claim("identify"))
    assert len(REPLIES["write"]) == 3  # cataloguing does not wait for the slow reader
    ingest.process_documents()
    d = db.one("SELECT * FROM documents WHERE collection='Logs'")
    def texts(): return [r["text"] for r in db.rows("SELECT text FROM pages WHERE document_id=%s ORDER BY page_no", (d["id"],))]
    assert d["extractor"] == "vision:ocr-test" and texts() == [f"## Log\n{words}", words, words]
    assert db.one("SELECT count(*) AS n FROM model_calls WHERE purpose='ocr' AND model='ocr-test'")["n"] == 3
    ingest.set_ai("Logs", False)
    assert texts() == []
    SEEN.clear()
    ingest.process_documents()
    assert texts() == [words] * 3 and SEEN == [] and db.one("SELECT extractor FROM documents WHERE id=%s", (d["id"],))["extractor"] == "fake"
    db.rows("DELETE FROM documents WHERE id=%s", (d["id"],))


def test_a_missing_ocr_model_does_not_stop_the_worker(live, monkeypatch):
    s = settings()
    monkeypatch.setattr(s, "ocr_model", "ocr-test")
    monkeypatch.setattr(models, "_ollama", lambda: "http://ollama")
    have = [s.embed_model, s.chat_model, s.vision_model]
    monkeypatch.setattr(models.httpx, "get", lambda *_, **__: models.httpx.Response(200, json={"models": [{"name": n} for n in have]}))
    state = models.status()
    assert state["ready"] and [m["name"] for m in state["models"] if not m["installed"]] == ["ocr-test"]
    have.remove(s.embed_model)
    assert not models.status()["ready"]


def test_a_server_without_structured_output_still_answers(live, monkeypatch):
    monkeypatch.setattr(models, "_unconstrained", set())
    monkeypatch.setitem(globals(), "NO_GRAMMAR", {settings().vision_model})
    from bookhound.ingestion.identify import Identity
    REPLIES["write"] = ["```json\n" + json.dumps(FOUND) + "\n```", "no json", json.dumps(FOUND)]
    assert models.ask_json("identify", Identity, "s", "u", [b"x"]).title == "Seen Title"
    SEEN.clear()
    assert models.ask_json("identify", Identity, "s", "u", [b"x"]).title == "Seen Title"  # repaired once, as usual
    assert len(SEEN) == 2 and all("response_format" not in b for b in SEEN)  # the refusal is remembered


def test_without_a_grammar_a_flat_answer_is_asked_for_with_a_form_and_not_a_schema(live, monkeypatch):
    from bookhound.evaluate import Judgement
    monkeypatch.setattr(models, "_unconstrained", set())
    monkeypatch.setitem(globals(), "NO_GRAMMAR", {"judge-model"})
    REPLIES["write"] = [json.dumps(dict.fromkeys(Judgement.model_fields, "pass"))]
    assert models.ask_json("judge", Judgement, "RULES", "u", model="judge-model").supported == "pass"
    told = SEEN[-1]["messages"][0]["content"]
    assert told.startswith("RULES") and '"supported": "pass or fail or unclear"' in told and "properties" not in told  # it sent the schema back otherwise
