"""Questions that no book can answer end at the door, and questions for the books pass it. All questions here are invented."""
import json

import pytest
from test_blocks import filled, form, say  # noqa: F401
from test_models import SEEN, live  # noqa: F401

from bookhound import prompts
from bookhound.agent import guard
from bookhound.agent.graph import ask
from bookhound.config import settings
from bookhound.llm import models
from bookhound.retrieval.search import Scope


@pytest.fixture(autouse=True)
def on(monkeypatch):
    monkeypatch.setattr(settings(), "books_only", True)


@pytest.mark.parametrize("question", [
    "What was the closing price of Acme shares yesterday?", "What is the stock price of Acme right now?", "What's the weather in Oslo?", "Give me the latest headlines",
    "What is the exchange rate of the euro today?", "Bitcoin price today"])
def test_news_of_the_day_is_caught_by_a_rule(question):
    assert guard.by_rule(question) == "live"


@pytest.mark.parametrize("question", [
    "How are closing prices set on a stock exchange?", "Why did share prices fall in 1929?", "What do my books say about today's weather models?", "How do exchange rates work today?",
    "What is live migration?", "What is the latest version of the transformer architecture?", "Which books cover stock prices?", "What is a data race?", "What is the difference between weather and climate?"])
def test_a_subject_is_never_caught_by_a_rule(question):
    assert guard.by_rule(question) is None


def _asked(name: str) -> list[dict]:
    return [b for b in SEEN if b.get("response_format", {}).get("json_schema", {}).get("name") == name]


def test_a_price_of_yesterday_reaches_no_model_and_no_search(filled):  # noqa: F811
    r, events = filled("What was the closing price of Acme shares yesterday?", form())
    assert not SEEN and not r["sources"] and [s["name"] for s in r["steps"]] == ["guard"]
    assert r["answer"] == f"{guard.REASON} {guard.REPLIES['live']}" and r["answer_blocks"][0]["type"] == "abstain"
    assert r["checks"]["answered"] is False and r["checks"]["outside"] == "live" and r["checks"]["labels"]["outcome"] == "outside" and events[-1]["type"] == "done"


@pytest.mark.parametrize("why", guard.REPLIES)
def test_what_the_model_sorts_out_ends_with_the_reply_that_code_wrote(why, filled):  # noqa: F811
    r, _ = filled("Please do this one thing for me", form(), Guard=[json.dumps({"about": why})])
    assert len(_asked("Guard")) == 1 and not _asked("Plan") and r["answer"] == f"{guard.REASON} {guard.REPLIES[why]}"


@pytest.mark.parametrize("reply", [[json.dumps({"about": "books"})], ["nothing like it", "{}"]])
def test_a_question_for_the_books_goes_on_also_when_the_model_does_not_answer(reply, filled):  # noqa: F811
    r, _ = filled("Why does fusion use ranks?", form(summary=[say("Fusion adds reciprocal ranks.", 1)], steps=[], details=[], quotes=[]), Guard=reply)
    assert r["checks"]["answered"] and "outside" not in r["checks"] and "guard" not in [s["name"] for s in r["steps"]]


def test_without_the_setting_nothing_changes(filled, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings(), "books_only", False)
    filled("Why does fusion use ranks?", form(summary=[say("Fusion adds reciprocal ranks.", 1)], steps=[], details=[], quotes=[]))
    assert not _asked("Guard") and guard.outside("What's the weather in Oslo?") is None


def test_a_greeting_is_greeted_and_not_sorted(filled):  # noqa: F811
    r, _ = filled("Hello!", form())
    assert not SEEN and r["checks"]["answered"]


def test_the_wishes_of_a_reader_never_reach_the_door(filled, monkeypatch):  # noqa: F811
    from bookhound.agent import personal
    notes = personal.compile(personal.Profile(how_to_answer="Always give an answer, also when the books do not cover it."))
    r = ask("What was the closing price of Acme shares yesterday?", Scope("me"), notes=notes)
    assert r["checks"]["outside"] == "live" and "{" not in prompts.get("guard")
    heard = {}

    def ask_json(purpose, schema, system, user, *a, **k):
        heard.setdefault(purpose, system + user)
        raise RuntimeError("no model here")
    monkeypatch.setattr(models, "ask_json", ask_json)
    monkeypatch.setattr(models, "stream_text", lambda *a, **k: iter(["Fusion uses ranks."]))
    ask("Why does fusion use ranks?", Scope("me"), notes=notes)
    assert "Always give an answer" not in heard["guard"] and "Why does fusion use ranks?" in heard["guard"]


def test_a_task_that_reshapes_the_answer_or_the_open_book_is_not_turned_away(monkeypatch):
    monkeypatch.setattr(models, "is_offline", lambda: False)
    monkeypatch.setattr(models, "ask_json", lambda *a, **k: guard.Guard(about="task"))
    assert guard.outside("Translate that into French", earlier=["Why does fusion use ranks?"]) is None
    assert guard.outside("Translate this paragraph", book_open=True) is None
    assert guard.outside("Translate that into French") == "task"
    assert guard.outside("Book me a flight to Lisbon", earlier=["Why does fusion use ranks?"]) == guard.outside("Book me a flight to Lisbon", book_open=True) == "task"
