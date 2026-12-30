"""The friendly lines around an answer: always from the list, never a fact, never in the answer, and no model sees that they exist. All names and questions are invented."""
import json
import re
import uuid

import pytest
from bookhound import db, log, tracing
from bookhound.agent import ask, authors, personal, warmth
from bookhound.agent.personal import Profile
from bookhound.agent.warmth import Warmth
from bookhound.config import settings
from bookhound.llm import models, offline
from bookhound.retrieval.search import Scope
from bookhound.server import app
from fastapi.testclient import TestClient

ME, WARM = {"x-user": "me"}, Warmth("warm", "Zelda")
SHELF = [{"id": 1, "title": "Data Mesh", "authors": ["Zelda Quill"], "publisher": ""}, {"id": 2, "title": "Vector Search in Practice", "authors": ["Tom Reed"], "publisher": ""}]


@pytest.fixture
def shelf(monkeypatch):
    monkeypatch.setattr(authors, "catalogue", lambda scope: authors.Catalogue(SHELF))


@pytest.fixture
def on(library, monkeypatch):
    monkeypatch.setattr(settings(), "personalise_ask", True)
    monkeypatch.setattr(settings(), "feature_warmth", True)
    db.rows("INSERT INTO accounts (user_id, name) VALUES ('me', 'Zelda Example') ON CONFLICT (user_id) DO UPDATE SET name='Zelda Example'")
    yield TestClient(app)
    db.rows("DELETE FROM reader_profiles")
    db.rows("DELETE FROM accounts WHERE user_id='me'")


def events(text):
    return [json.loads(p[6:]) for p in text.split("\n\n") if p.startswith("data: ")]


def lines(question, turn=0, w=WARM, scope=None, conversation=uuid.UUID(int=0)):
    return warmth.Wrapper(question, scope or Scope("me"), w, conversation, turn)


def test_every_line_is_short_and_holds_no_fact():
    for pool, all_lines in warmth.LINES.items():
        assert len(all_lines) >= 4 and len(set(all_lines)) == len(all_lines), pool
        for line in all_lines:
            for name in ("", "Zelda"):
                for topic in ("", "chunk size"):
                    for place in ("your library", "this notebook", "this document"):
                        text = warmth.fill(line, name=name, topic=topic, place=place)
                        said = [x for x in re.split(r"(?<=[.?:])\s+", text) if x]
                        assert not re.search(r"[\d\[\]{}!]|\s[,.]|\s\s|^\s|\s$", text) and text.isascii(), text
                        assert len(said) <= 2 and all(len(x.split()) <= 18 for x in said) and text.count("Zelda") <= 1, text


@pytest.mark.parametrize("question, said", [
    ("Why is chunk size important in retrieval-augmented generation?", "chunk size"), ("What is RAG?", "RAG"), ("How does the attention mechanism work?", "the attention mechanism"),
    ("explain query rewriting", "query rewriting"), ("Tell me about consensus.", "consensus"), ("What does quorum mean?", "quorum")])
def test_a_clear_subject_is_said_back(question, said, shelf):
    assert warmth.topic(question, Scope("me")) == said


@pytest.mark.parametrize("question", [
    "What is a data race?", "What is BM25?", "What is Kafka?", "Explain why my index is slow", "What does he mean?", 'What is "late binding"?', "How do I tune it?", "Which books cover search?",
    "Tell me about one very long subject with far too many words", "What is data mesh?", "Explain data mesh governance", "Tell me about quill", "What is <b>bold</b>?", "What is {name}?"])
def test_a_subject_that_could_sound_odd_or_names_a_work_is_left_out(question, shelf):
    assert warmth.topic(question, Scope("me")) == ""


def test_no_line_comes_back_within_three_answers(shelf):
    for seed in range(12):
        for question in ("Why is chunk size important?", "Compare trees and hashes", "Summarise the paper", "Which books cover search?"):
            for w in (WARM, Warmth("light", "Zelda")):
                seen = [lines(question, turn, w, conversation=uuid.UUID(int=seed)).opening()["id"] for turn in range(12)]
                assert all(len(set(seen[i:i + 3])) == 3 for i in range(10)), seen


def test_the_name_comes_now_and_then(shelf):
    named = ["Zelda" in lines("How is it tuned?", turn).opening()["text"] for turn in range(7)]
    assert named == [True, False, False, True, False, False, True]
    assert all("Zelda" not in json.dumps(lines("How is it tuned?", turn).closing({"answered": True, "complete": True}, [])) for turn in range(7))


def test_the_first_line_fits_the_question(shelf):
    pool = lambda q, turn=0, scope=None: lines(q, turn, scope=scope).pool
    assert [pool("Why do trees split?"), pool("Compare trees and hashes"), pool("Which books cover search?"), pool("Give me a summary of the paper")] == ["ask", "cmp", "list", "sum"]
    assert pool("And how is it tuned?", 1) == "more" and pool("Compare both", 2) == "cmp"
    assert pool("What helps against grief?") == "plain" and lines("What is depression?").about == ""
    assert pool("Hello") is None and lines("Thank you").opening() is None and lines("Hello").closing({"answered": True, "complete": True}, []) is None
    assert "this document" in warmth.fill("{place}", place=lines("Why?", scope=Scope("me", document_id=1)).place)


def test_a_question_for_no_book_gets_no_friendly_promise(monkeypatch, shelf):
    monkeypatch.setattr(settings(), "books_only", True)
    assert lines("What is the share price of Acme today?").opening() is None
    assert lines("Please do this for me").closing({"answered": False, "outside": "task"}, []) is None


@pytest.mark.parametrize("checks, gaps, pool", [
    ({"answered": True, "complete": True, "unsupported": []}, [], "ok"), ({"answered": True, "complete": True, "unsupported": []}, ["the cost"], "part"),
    ({"answered": False, "unsupported": []}, [], "none"), ({"answered": True, "complete": False, "unsupported": []}, [], "care"),
    ({"answered": True, "complete": True, "unsupported": [{"text": "x"}]}, ["the cost"], "care"), ({"answered": True, "complete": True, "unsupported": [], "withdrawn": [{"text": "x"}]}, [], "care")])
def test_the_last_line_fits_what_came_of_it(checks, gaps, pool, shelf):
    assert lines("Why do trees split?").closing(checks, gaps)["id"].split(".")[0] == pool
    assert lines("Why do trees split?", w=Warmth("light")).closing(checks, gaps) is None


def test_nothing_follows_a_question_back(shelf):
    assert lines("What does Reed say?").closing({"answered": False, "asked_back": True}, []) is None


def test_light_pays_no_compliment(shelf):
    assert all("Good question" not in lines("Why do trees split?", w=Warmth("light"), conversation=uuid.UUID(int=i)).opening()["text"] for i in range(30))


@pytest.mark.parametrize("text, name", [("Zelda", "Zelda"), (" Mary  Ann ", "Mary Ann"), ("Jean-Luc", "Jean-Luc"), ("O'Neil", "O'Neil"), ("A", ""), ("Dr", ""), ("admin", ""), ("zelda@example.org", ""), ("Zelda1", ""), ("[x]", "")])
def test_only_a_name_is_used_as_a_name(text, name):
    assert warmth._name(text) == name


def test_whose_name_it_is(on):
    assert warmth.called(Profile(), "me") == "Zelda" and warmth.called(Profile(), "you") == ""
    assert warmth.called(Profile(call_me="Bea"), "me") == "Bea" and warmth.called(Profile(use_name=False, call_me="Bea"), "me") == ""


def test_no_model_hears_of_it(library, monkeypatch):
    """Every call of one answer, byte for byte, with the lines off, light and warm. The wishes of the reader give the same note as well."""
    def heard(w):
        calls = []

        def ask_json(purpose, schema, system, user, *a, **k):
            calls.append((purpose, system, user))
            raise RuntimeError("no model here")

        def stream_text(purpose, system, user, **k):
            calls.append((purpose, system, user))
            yield "Reciprocal rank fusion joins several ranked lists into one list [1]."
        with monkeypatch.context() as m:
            m.setattr(models, "is_offline", lambda: False)
            m.setattr(models, "embed", lambda texts, query=False: offline.embed(texts))
            m.setattr(models, "ask_json", ask_json)
            m.setattr(models, "stream_text", stream_text)
            m.setattr(settings(), "answer_mode", "prose")
            ask("What is reciprocal rank fusion?", Scope("me"), warm=w)
        return calls
    off = heard(warmth.OFF)
    assert len(off) >= 3 and off == heard(Warmth("light", "Zelda")) == heard(WARM)
    a = Profile(about="I run a search team")
    assert personal.compile(a) == personal.compile(a.model_copy(update={"warmth": "off", "use_name": False, "call_me": "Bea"}))


def test_the_answer_is_the_same_with_and_without(library):
    def made(w):
        seen = []
        r = ask("What is reciprocal rank fusion?", Scope("me"), emit=seen.append, warm=w)
        return {k: r[k] for k in ("answer", "answer_blocks", "sources")} | {"checks": {k: r["checks"].get(k) for k in ("answered", "claims", "supported", "unsupported")}}, r, seen
    (off, _, quiet), (warm, r, seen) = made(warmth.OFF), made(WARM)
    assert off == warm and "closing" not in r and "opening" not in r
    assert "opening" not in quiet[0] and "closing" not in next(e for e in quiet if e["type"] == "done")
    assert seen[0]["type"] == "started" and "Zelda" in seen[0]["opening"]["text"] and next(e for e in seen if e["type"] == "done")["closing"]["text"]


def test_nothing_of_it_is_kept(on, monkeypatch):
    written = []
    for level in ("info", "warning"):
        monkeypatch.setattr(log.get(), level, lambda *a, **k: written.append((a, k)))
    got = events(on.post("/ask", json={"question": "What is reciprocal rank fusion?"}, headers=ME).text)
    first, last = got[0], next(e for e in got if e["type"] == "done")
    row = db.one("SELECT to_jsonb(agent_runs)::text AS whole FROM agent_runs WHERE id=%s", (first["id"],))["whole"]
    assert "Zelda" in first["opening"]["text"] and first["opening"]["text"] not in row and last["closing"]["text"] not in row and "Zelda" not in row
    assert "Zelda" not in str(written)


def test_a_follow_up_goes_on_without_the_name(on):
    ask_ = lambda q, **more: events(on.post("/ask", json={"question": q, **more}, headers=ME).text)[0]
    first = ask_("What is reciprocal rank fusion?")
    second = ask_("Why does it use ranks?", thread_id=first["id"])
    assert second["opening"]["id"].startswith("more.") and "Zelda" not in second["opening"]["text"]


def test_each_agent_has_its_own_last_lines(shelf):
    ends = lambda persona: warmth.Wrapper("Why is fusion useful?", Scope("me"), WARM, uuid.UUID(int=0), 0, persona).closing({"answered": True, "complete": True}, [])["id"].split(".")[0]  # noqa: E731
    assert [ends(p) for p in ("", "coach", "exec")] == ["ok", "coach", "exec"]


def test_a_failure_brings_the_apology_and_its_code(on, monkeypatch):
    monkeypatch.setattr("bookhound.agent.graph.GRAPH", None)
    got = events(on.post("/ask", json={"question": "What is reciprocal rank fusion?"}, headers=ME).text)
    assert [e["type"] for e in got] == ["started", "error"] and got[1]["code"] == "INTERNAL" and got[0]["opening"]["sorry"]["timeout"].startswith("Sorry")


def test_a_fault_in_the_lines_never_costs_the_answer(on, monkeypatch):
    monkeypatch.setattr(warmth, "topic", lambda *a: 1 / 0)
    got = events(on.post("/ask", json={"question": "Why is fusion useful?"}, headers=ME).text)
    assert "opening" not in got[0] and any(e["type"] == "done" for e in got)


def test_a_reader_can_turn_it_off_and_try_it_first(on, monkeypatch):
    seen = on.get("/preferences", headers=ME).json()
    assert seen["warmth"] is True and seen["called"] == "Zelda" and seen["profile"]["warmth"] == "warm"
    tried = events(on.post("/preferences/try", json={"question": "What is reciprocal rank fusion?", "profile": {"call_me": "Bea"}}, headers=ME).text)
    assert "Bea" in tried[0]["opening"]["text"]
    on.put("/preferences", json={"warmth": "off"}, headers=ME)
    assert "opening" not in events(on.post("/ask", json={"question": "What is reciprocal rank fusion?"}, headers=ME).text)[0]
    on.put("/preferences", json={}, headers=ME)
    monkeypatch.setattr(settings(), "feature_warmth", False)
    assert "opening" not in events(on.post("/ask", json={"question": "What is reciprocal rank fusion?"}, headers=ME).text)[0]


def test_a_trace_gets_codes_and_no_words():
    said = warmth.codes(WARM, {"id": "ask.1", "text": "Good question, Zelda."}, None)
    assert said == {"warmth": "warm", "opener": "ask.1"} and all(isinstance(v, tracing.Code) for v in said.values()) and warmth.codes(warmth.OFF, None, None) == {}
