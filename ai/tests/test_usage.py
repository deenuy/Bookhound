"""The ledger of AI use: who each call was for, what it cost, and when a budget stops it."""
from types import SimpleNamespace as N

import pytest
from psycopg.types.json import Jsonb

from bookhound import db, errors, tracing
from bookhound.llm import models


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    s = tracing.settings()
    monkeypatch.setattr(s, "model_provider", "openai_compatible")
    monkeypatch.setattr(s, "model_base_url", "https://api.example.com/v1")
    yield
    db.rows("DELETE FROM model_calls WHERE model LIKE 'usage-%%'")
    db.rows("DELETE FROM model_prices WHERE model LIKE 'usage-%%'")
    db.rows("DELETE FROM app_state WHERE key='ai_budget'")


def call(model="usage-a", purpose="write", address=None, **counts):
    with tracing.model_call(purpose, model, address=address) as u:
        u.update({"in": 1_000_000, "out": 100_000} | counts)
    return db.one("SELECT * FROM model_calls WHERE model=%s ORDER BY id DESC LIMIT 1", (model,))


def price(model="usage-a", input=2, cached=0.5, output=10, since="2020-01-01"):
    db.rows("INSERT INTO model_prices (model, input_usd, cached_usd, output_usd, effective_from) VALUES (%s,%s,%s,%s,%s)", (model, input, cached, output, since))


def test_a_call_is_stamped_with_its_reader_and_feature():
    with tracing.trace("ask_bookhound", user="ann@example.com"), tracing.trace("search", user="other"):  # a search inside a question is part of asking
        r = call()
    assert (r["feature"], r["user_id"]) == ("ask", "ann@example.com")
    with tracing.trace("ingest: added"):
        r = call(purpose="identify")
    assert (r["feature"], r["user_id"]) == ("reading", None)
    with tracing.trace("ask_bookhound", user="eval"):
        assert (call()["feature"], call()["user_id"]) == ("eval", None)
    assert call(purpose="embed_query")["feature"] == "search"  # outside any run, and nothing is left over from the runs before


def test_cost_is_free_at_home_unknown_without_a_price_and_exact_with_one():
    assert call(address="http://127.0.0.1:11434/v1")["cost_usd"] == 0
    assert call()["cost_usd"] is None
    price()
    price(input=99, since="2999-01-01")  # not yet
    r = call(cached=400_000, thinking=50_000)
    assert float(r["cost_usd"]) == pytest.approx(0.6 * 2 + 0.4 * 0.5 + 0.1 * 10) and r["price_id"] and r["thinking_tokens"] == 50_000
    assert call(address="http://127.0.0.1:4000/v1")["cost_usd"] > 0  # a program here can pass calls on to a paid service


@pytest.mark.parametrize("address,own", [("http://127.0.0.1:11434/v1", True), ("http://localhost:1/v1", True), ("http://192.168.1.5:11434", True), ("http://100.101.102.103:11434", True),
                                         ("http://mini.tail1234.ts.net:11434", True), ("", True), ("https://api.example.com/v1", False), ("http://8.8.8.8/v1", False)])
def test_own_computers_are_told_from_services(address, own):
    assert tracing.is_own(address) is own


def test_a_spent_budget_stops_paid_calls_and_nothing_else():
    price()
    call()
    db.rows("INSERT INTO app_state VALUES ('ai_budget', %s) ON CONFLICT (key) DO UPDATE SET value=excluded.value", (Jsonb({"usd": 1, "stop": True}),))
    with pytest.raises(errors.AppError) as e:
        call()
    assert e.value.code == "BUDGET_REACHED" and errors.classify(e.value).status == 402 and "BUDGET_REACHED" in errors.RETRY_LATER
    with pytest.raises(errors.AppError):
        call(address="http://127.0.0.1:4000/v1")  # it has a price, so it costs money
    assert call("usage-home", address="http://127.0.0.1:11434/v1")["cost_usd"] == 0
    db.rows("""UPDATE app_state SET value='{"usd": 1, "stop": false}' WHERE key='ai_budget'""")
    assert call()["cost_usd"] > 0


def test_tokens_are_read_from_every_kind_of_answer():
    def read(**u):
        usage = {}
        models._count(usage, N(**u))
        return usage
    assert read(prompt_tokens=10, completion_tokens=4, total_tokens=14) == {"in": 10, "out": 4, "cached": 0, "thinking": 0}
    assert read(prompt_tokens=10, completion_tokens=4, total_tokens=20) == {"in": 10, "out": 10, "cached": 0, "thinking": 6}  # thinking is only in the total
    assert read(prompt_tokens=10, completion_tokens=9, total_tokens=19, prompt_tokens_details=N(cached_tokens=8), completion_tokens_details=N(reasoning_tokens=5)) == {"in": 10, "out": 9, "cached": 8, "thinking": 5}
    assert read(prompt_tokens=7, total_tokens=7) == {"in": 7, "out": 0, "cached": 0, "thinking": 0}  # vectors


def test_a_stopped_answer_still_counts(monkeypatch):
    chunk = N(usage=None, choices=[N(delta=N(content="word "))])
    monkeypatch.setattr(models, "_client", lambda *_: N(chat=N(completions=N(create=lambda **_: iter([chunk] * 50)))))
    monkeypatch.setattr(models.settings(), "chat_model", "usage-stream")
    s = models.stream_text("write", "system " * 40, "question")
    assert next(s) == "word " and next(s) == "word "
    s.close()
    r = db.one("SELECT input_tokens, output_tokens FROM model_calls WHERE model='usage-stream'")
    assert r["output_tokens"] == 2 and r["input_tokens"] > 50


def test_older_rows_get_a_feature_once():
    db.rows("INSERT INTO model_calls (purpose, model, latency_ms) VALUES ('ocr', 'usage-old', 1), ('plan', 'usage-old', 1)")
    db.migrate()
    db.migrate()
    assert [r["feature"] for r in db.rows("SELECT feature, own, cost_usd FROM model_calls WHERE model='usage-old' ORDER BY id")] == ["reading", "ask"]
