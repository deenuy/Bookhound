"""A question is kept from the start, and its answer is made to the end when the reader leaves the page."""
import json
import threading
import time

from bookhound import db
from bookhound.agent import ask, live
from bookhound.retrieval.search import Scope
from bookhound.server import app
from fastapi.testclient import TestClient

ME = {"x-user": "me"}


def events(text):
    return [json.loads(p[6:]) for p in text.split("\n\n") if p.startswith("data: ")]


def test_the_question_is_kept_before_the_answer(library):
    seen = []

    def emit(e):
        if e["type"] == "started":
            seen.append(db.one("SELECT question, answer FROM agent_runs WHERE id=%s", (e["id"],)))
    r = ask("What is reciprocal rank fusion?", Scope("me"), emit=emit)
    assert seen == [{"question": "What is reciprocal rank fusion?", "answer": None}]
    assert db.one("SELECT answer FROM agent_runs WHERE id=%s", (r["id"],))["answer"] == r["answer"]


def test_a_reloaded_page_reads_along_from_the_start(library):
    more = threading.Event()

    def work(run):
        ask("What is reciprocal rank fusion?", Scope("me"), emit=lambda e: (more.wait(20) if e["type"] == "step" else None, run.emit(e)))
    run = live.begin("me", work)
    first = run.read()
    rid = json.loads(next(first)[6:])["id"]
    first.close()  # the page is closed here, before anything was searched
    web = TestClient(app)
    assert web.get(f"/runs/{rid}/live", headers={"x-user": "you"}).status_code == 404
    more.set()
    again = events(web.get(f"/runs/{rid}/live", headers=ME).text)
    assert again[0]["type"] == "started" and again[0]["ms"] >= 0 and again[-1]["type"] == "done" and again[-1]["id"] == rid
    assert events(web.get(f"/runs/{rid}/live", headers=ME).text)[1:] == again[1:]  # just ended, and still there


def test_only_the_reader_who_asked_can_stop_it(library):
    go, done = threading.Event(), []

    def work(run):
        try:
            ask("What is reciprocal rank fusion?", Scope("me"), emit=lambda e: (go.wait(20) if e["type"] == "step" else None, run.emit(e)))
            done.append("finished")
        except InterruptedError:
            done.append("stopped")
    run, web = live.begin("me", work), TestClient(app)
    rid = json.loads(next(run.read())[6:])["id"]
    assert web.post(f"/runs/{rid}/stop", headers={"x-user": "you"}).json() == {"ok": False}
    assert web.post(f"/runs/{rid}/stop", headers=ME).json() == {"ok": True}
    go.set()
    for _ in range(100):
        if done:
            break
        time.sleep(.05)
    assert done == ["stopped"] and db.one("SELECT answer FROM agent_runs WHERE id=%s", (rid,)) == {"answer": None}


def test_a_failure_is_told_to_a_page_that_comes_back(library, monkeypatch):
    monkeypatch.setattr("bookhound.agent.graph.GRAPH", None)
    got = events(TestClient(app).post("/ask", json={"question": "What is fusion?"}, headers=ME).text)
    assert [e["type"] for e in got] == ["started", "error"]
    assert events(TestClient(app).get(f"/runs/{got[0]['id']}/live", headers=ME).text)[-1] == got[-1]


def test_an_answer_that_is_not_being_made_is_not_found(library):
    assert TestClient(app).get(f"/runs/{ask('What is fusion?', Scope('me'))['id']}/live", headers=ME).status_code == 404
