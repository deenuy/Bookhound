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

    def reply(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def live(library, monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/v1"
    for k, v in {"model_provider": "openai_compatible", "model_base_url": url, "embed_base_url": url}.items():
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


def test_reader_leaving_stops_the_run(live):
    def gone(_): raise InterruptedError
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
    assert r["checks"] == {"answered": True, "claims": 1, "supported": 1, "unsupported": [], "complete": True}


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
    assert (d["doc_type"], d["type_source"]) == ("report", "decision")


def test_a_prompt_on_trial_reaches_the_model(live, tmp_path, monkeypatch):
    import shutil

    from bookhound import prompts
    shutil.copytree(prompts.HERE, tmp_path / "prompts")
    monkeypatch.setattr(prompts, "HERE", tmp_path / "prompts")
    (tmp_path / "prompts" / "write" / "v2.md").write_text("Answer in one line.")
    for trial, told in (({}, "You answer from the numbered passages only."), ({"write": "v2"}, "Answer in one line.")):
        SEEN.clear()
        REPLIES.update(Plan=[plan("chunk size", simple=True)], write=["Large chunks blur the vector [1]."], Verdicts=[json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})])
        with prompts.trying(trial):
            ask("What about chunk size?", Scope("me"))
        systems = [b["messages"][0]["content"] for b in SEEN if "messages" in b]
        assert [x.startswith(told) for x in systems] == [False, True, False]
