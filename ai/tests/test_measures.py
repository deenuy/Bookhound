"""The scores of an answer and the scorecard: what happened is measured, and what nobody measured stays empty."""
import random
import uuid
from types import SimpleNamespace

import pytest
from psycopg.types.json import Jsonb

from bookhound import db, evals, measures
from bookhound.agent import ask, authors
from bookhound.retrieval.search import Scope


def state(**over):
    return {"checks": {"answered": True, "claims": 4, "supported": 3, "unsupported": [{}], "complete": True}, "evidence": [{"document_id": 1}, {"document_id": 2}], "rounds": 1, "first_found": 2, "named": None} | over


def test_what_did_not_happen_has_no_score():
    assert measures.of_run(state()) == {"citation_support": .75}  # one round, nobody named, no plan by a model
    assert measures.of_run(state(checks={"answered": False, "asked_back": True, "claims": 0, "unsupported": []}, evidence=[])) == {}
    assert "citation_support" not in measures.of_run(state(checks={"answered": True, "claims": 4, "supported": 4, "unsupported": [], "complete": False}))  # a check that did not finish says nothing


def test_another_round_is_a_recovery_only_when_it_found_something_and_the_question_was_answered():
    refused = {"answered": False, "claims": 0, "unsupported": []}
    assert measures.of_run(state(rounds=2, first_found=0))["recovery_success"] is True
    assert measures.of_run(state(rounds=2, first_found=2))["recovery_success"] is False and measures.of_run(state(rounds=2))["evidence_gain"] == 0
    assert measures.of_run(state(rounds=2, first_found=0, checks=refused)) == {"evidence_gain": 2.0, "recovery_success": False}


def test_a_passage_by_somebody_else_breaks_the_constraint():
    known = lambda *ids: SimpleNamespace(status="known", documents=list(ids))  # noqa: E731
    assert measures.of_run(state(named=known(1, 2)))["constraint_preserved"] is True
    assert measures.of_run(state(named=known(1)))["constraint_preserved"] is False
    assert "constraint_preserved" not in measures.of_run(state(named=SimpleNamespace(status="unknown", documents=[])))


def test_a_plan_that_needed_a_repair_is_not_valid():
    assert measures.of_run(state(), (2, 2))["arguments_valid"] is True and measures.of_run(state(), (1, 2))["arguments_valid"] is False


def test_every_score_of_an_answer_is_stored_and_sent_under_a_name_from_the_list(library, monkeypatch):
    sent = {}
    monkeypatch.setattr("bookhound.tracing.score", lambda name, value, *a, **k: sent.__setitem__(name, value))
    r = ask("What is vocabulary mismatch in search?", Scope("measured"))
    kept = db.one("SELECT checks FROM agent_runs WHERE id=%s", (r["id"],))["checks"]["measured"]
    assert kept and set(kept) <= {k for k, (_, when, _) in measures.SCORES.items() if when == "answer"} and kept.items() <= sent.items()


@pytest.fixture
def answers():
    """Two answers of one reader and one of somebody else."""
    def add(user, supported, measured, ms):
        rid = str(uuid.uuid4())
        db.rows("INSERT INTO agent_runs (id, user_id, question, answer, checks, latency_ms) VALUES (%s,%s,'q','a',%s,%s)", (rid, user, Jsonb({"answered": True, "claims": 10, "supported": supported, "unsupported": [], "complete": True, "measured": measured}), ms))
        db.rows("INSERT INTO model_calls (run_id, purpose, model, latency_ms, ok) VALUES (%s,'plan','m',1,%s)", (rid, supported == 10))
        return rid
    ids = [add("score-ann", 10, {"recovery_success": True}, 1000), add("score-ann", 8, {}, 3000), add("score-ben", 0, {"recovery_success": False}, 90000)]
    yield ids
    db.rows("DELETE FROM model_calls WHERE run_id = ANY(%s::uuid[])", (ids,))
    db.rows("DELETE FROM agent_runs WHERE id = ANY(%s::uuid[])", (ids,))


def test_the_scorecard_counts_only_the_readers_own_answers(library, answers):
    card = measures.scorecard("score-ann")
    by = {g["name"]: g for g in card["goals"]}
    assert (by["Citation precision"]["value"], by["Citation precision"]["n"]) == (.9, 20) and by["Unsupported answer rate"]["value"] == .5
    assert (by["Valid tool calls"]["value"], by["Valid tool calls"]["n"]) == (.5, 2) and (by["Recoverable failure recovery"]["value"], by["Recoverable failure recovery"]["n"]) == (1, 1)
    assert 1000 < by["P95 agent answer latency"]["value"] <= 3000 and by["P95 agent answer latency"]["state"] == "baseline"
    assert by["Valid tool calls"]["state"] == "few"  # two cases are shown and not judged


def test_what_nobody_measured_is_empty_and_says_what_it_needs(library):
    card = measures.scorecard("score-nobody")
    by = {g["name"]: g for g in card["goals"]}
    for name in ("Intent accuracy", "Evidence coverage", "Citation precision", "P95 search latency"):
        assert by[name]["value"] is None and by[name]["state"] == "missing" and by[name]["needs"]
    assert card["evaluators"] is None  # they are off, which is not the same as having found nothing


def test_names_and_titles_from_the_catalogue_are_found(library):
    r = evals.lookups(50)
    assert r["config"]["names"] and r["config"]["titles"] and r["metrics"]["author search mrr@5"] == 1 and r["metrics"]["title in top 5"] == 1
    # "Sample Author" and "A. Sample" hold a word that is no name in a question. Every other name is found.
    assert all(set(authors.words(f["typed"])) & authors.NOT_NAMES for f in r["failures"] if f["cause"] == "name")
    assert {g["name"]: g for g in measures.scorecard("score-nobody")["goals"]}["Author resolution accuracy"]["value"] == r["metrics"]["author resolved"]


def test_a_slip_changes_one_word_by_one_letter():
    rng = random.Random(3)
    made = {evals._slip("Gardener", rng) for _ in range(200)}
    assert "Gardener" not in made and all(abs(len(w) - 8) <= 1 for w in made)


def test_a_missed_question_says_how_far_down_its_page_was(library):
    r = evals.retrieval(k=1)
    assert all(f["rank"] is None or f["rank"] > 1 for f in r["failures"]) and r["metrics"]["hybrid"]["recall@20"] >= r["metrics"]["hybrid"]["recall@1"]


def row(run, who, verdicts, good=None, random=False, step=None, person_step=None, status="done"):
    return {"run": run, "evaluator": who, "model": f"{who}-model", "status": status, "verdicts": verdicts, "failure": "wrong author" if step else None, "step": step, "good": good, "person_step": person_step, "random": random}


def test_the_evaluators_are_compared_with_people_on_random_answers_only():
    ok, no = {"acceptable": "pass"}, {"acceptable": "fail"}
    o = measures.outcome([row("1", "analyst", no, False, True, "plan", "plan"), row("1", "judge", ok, False, True), row("2", "analyst", ok, True, True), row("2", "judge", ok, True, True),
                          row("3", "judge", no, False, False), row("4", "judge", {}, status="failed"), row("4", "analyst", ok)])
    analyst, judge = o["evaluators"]
    assert (analyst["accepted"], analyst["caught"], analyst["step_right"]) == ([1, 1], [1, 1], [1, 1]) and (judge["accepted"], judge["caught"]) == ([1, 1], [0, 1])  # answer 3 was not chosen at random
    assert judge["failed"] == 1 and judge["done"] == 3 and judge["verdicts"]["acceptable"] == {"pass": 2, "fail": 1, "unclear": 0}  # a failed evaluation is no verdict
    assert o["differ"] == [1, 2] and o["steps"] == [("plan", 1)] and o["answers"] == 4


def test_the_outcome_of_the_evaluators_is_the_readers_own(library, answers):
    for run, who in ((answers[0], "analyst"), (answers[0], "judge"), (answers[2], "judge")):
        db.rows("INSERT INTO evaluations (run_id, evaluator, version, model, status, verdicts, step) VALUES (%s,%s,'1','m','done','{\"acceptable\": \"fail\"}','plan')", (run, who))
    db.rows("INSERT INTO reviews (run_id, good, step, chosen) VALUES (%s, false, 'plan', 'random')", (answers[0],))
    card = measures.scorecard("score-ann")
    o, intent = card["evaluators"], next(g for g in card["goals"] if g["name"] == "Intent accuracy")
    assert o["answers"] == 1 and o["evaluators"][0]["step_right"] == [1, 1] and o["evaluators"][1]["caught"] == [1, 1]  # Ben's answer is not counted for Ann
    assert (intent["value"], intent["n"]) == (0, 1)
