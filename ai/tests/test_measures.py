"""The scores of an answer and the scorecard: what happened is measured, and what nobody measured stays empty."""
import random
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from psycopg.types.json import Jsonb

from bookhound import db, evals, measures, provenance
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
    assert (by[measures.BACKED]["value"], by[measures.BACKED]["part"], by[measures.BACKED]["n"]) == (.9, 18, 20) and by["Unsupported answer rate"]["value"] == .5
    assert (by[measures.USABLE]["value"], by[measures.USABLE]["n"]) == (.5, 2) and (by[measures.LATER]["value"], by[measures.LATER]["n"]) == (1, 1)
    assert 1000 < by["P95 agent answer latency"]["value"] <= 3000 and by["P95 agent answer latency"]["state"] == "baseline"
    assert by[measures.USABLE]["state"] == "few"  # two cases are shown and not judged
    assert by[measures.USABLE]["range"][0] < .5 < by[measures.USABLE]["range"][1] and "within" not in by["P95 search latency"] and card["versions"] == 0
    assert by[measures.BACKED]["state"] == by["Unsupported answer rate"]["state"] == "unproven"  # a model says so, and nobody has shown that it can be believed


def test_a_target_is_met_or_missed_only_when_the_whole_range_is_on_one_side():
    from bookhound.stats import against, interval
    say = lambda hits, n, goal, more=True, trusted=True: measures._state({"value": hits / n, "n": n, "range": interval(hits, n)}, goal, more, trusted)  # noqa: E731
    assert say(200, 200, .98) == "met" and say(138, 167, .95) == "missed" and say(198, 200, .97) == "open"  # 99% stands above 97%, and its range does not
    assert say(0, 200, .05, False) == "met" and say(40, 200, .05, False) == "missed" and say(29, 29, .5) == "few"
    assert say(109, 109, 1) == "clean" and say(108, 109, 1) == "missed"  # that something never fails can not be shown by counting
    assert say(200, 200, .98, trusted=False) == "unproven" and against([.9, .95], .95, True) == "open"
    slow = {"value": 5400, "n": 53, "range": None}
    assert measures._state(slow | {"within": interval(40, 53)}, 3000, False, True) == "missed" and measures._state(slow | {"value": 2900, "within": interval(51, 53)}, 3000, False, True) == "open"


def test_statements_of_one_answer_are_not_counted_as_if_they_were_independent():
    from bookhound.stats import interval, of_groups
    talks = [(10, 10)] * 18 + [(0, 10)] * 2  # 180 of 200, and all that is wrong is in two answers
    low, high = of_groups(talks)
    assert low < interval(180, 200)[0] and high > interval(180, 200)[1] and low <= .9 <= high
    assert of_groups([(8, 8)] * 5) == interval(5, 5) and of_groups([(0, 3)] * 5) == interval(0, 5) and of_groups([]) is None and of_groups([(0, 0)]) is None


def test_what_nobody_measured_is_empty_and_says_what_it_needs(library):
    card = measures.scorecard("score-nobody")
    by = {g["name"]: g for g in card["goals"]}
    for name in ("Intent accuracy", "Evidence coverage", measures.BACKED, "P95 search latency"):
        assert by[name]["value"] is None and by[name]["state"] == "missing" and by[name]["needs"]
    assert card["evaluators"] is None  # they are off, which is not the same as having found nothing


def test_names_and_titles_from_the_catalogue_are_found(library):
    r = evals.lookups(50)
    assert r["config"]["names"] and r["config"]["titles"] and r["metrics"]["author search mrr@5"] == 1 and r["metrics"]["title in top 5"] == 1
    # "Sample Author" holds a word that is no name in a question. Every other name is found.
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
    assert intent["value"] is None  # a plan that failed says nothing about what was asked for. Only the reader does


def test_what_was_taken_out_of_an_answer_still_counts(library, answers):
    db.rows("""UPDATE agent_runs SET checks = checks || '{"withdrawn": [{"text": "x"}, {"text": "y", "of": "diagram"}]}' WHERE id=%s""", (answers[0],))
    backed = next(g for g in measures.scorecard("score-ann")["goals"] if g["name"] == measures.BACKED)
    assert (backed["part"], backed["n"]) == (18, 22)


def test_names_are_the_same_when_a_person_writes_less_of_them():
    same = measures.same_names
    assert same("Gardener", ["Ann Gardener"]) and same("gardener; Baker", ["Tom Baker", "Ann Gardener"]) and same("", [])
    assert not same("Gardener", []) and not same("", ["Ann Gardener"]) and not same("Baker", ["Ann Gardener"])
    assert not same("Gardener", ["Ann Gardener", "Tom Baker"]) and not same("Ann; Gardener", ["Ann Gardener"])  # two people are not one


def test_understanding_is_counted_from_the_readers_labels_only(library, answers):
    assert measures.understanding("score-ann") == {"intent": {"labelled": 0, "right": 0, "kinds": []}, "named": {"labelled": 0, "right": 0, "found": 0, "said": 0, "meant": 0}}
    said = lambda run, kind, named, **more: db.rows("UPDATE agent_runs SET checks = checks || %s WHERE id=%s", (Jsonb({"labels": {"answer_kind": kind, "named": named, "intent": "library", "outcome": "answered"}} | more), run))  # noqa: E731
    meant = lambda run, kind, named: db.rows("INSERT INTO reviews (run_id, good, kind, named) VALUES (%s, true, %s, %s)", (run, kind, named))  # noqa: E731
    said(answers[0], "comparison", "known", authors=["Ann Gardener"]), said(answers[1], "comparison", "none"), said(answers[2], "topical", "none")
    meant(answers[0], "comparison", "Gardener"), meant(answers[1], "definition", "Tom Baker"), meant(answers[2], "topical", "")
    u = measures.understanding("score-ann")
    assert u["intent"] == {"labelled": 2, "right": 1, "kinds": [{"kind": "comparison", "right": 1, "said": 2, "meant": 1}, {"kind": "definition", "right": 0, "said": 0, "meant": 1}]}
    assert u["named"] == {"labelled": 2, "right": 1, "found": 1, "said": 1, "meant": 2}  # Ben's label is not Ann's
    goal = next(g for g in measures.scorecard("score-ann")["goals"] if g["name"] == "Intent accuracy")
    assert (goal["value"], goal["n"], goal["state"]) == (.5, 2, "few")


def test_the_two_lengths_of_a_spoken_answer_are_one_kind(library, answers):
    db.rows("""UPDATE agent_runs SET checks = checks || '{"labels": {"answer_kind": "spoken_long"}}' WHERE id=%s""", (answers[0],))
    db.rows("INSERT INTO reviews (run_id, good, kind) VALUES (%s, true, 'spoken')", (answers[0],))
    assert measures.understanding("score-ann")["intent"]["right"] == 1


def test_every_kind_that_a_person_can_choose_is_one_that_the_code_knows():
    api, web = ((Path(__file__).parents[2] / p).read_text() for p in ("api/src/reviews.ts", "web/app/quality/model.ts"))
    from bookhound.agent import kinds
    known = {k.removesuffix("_long") for k in kinds.KINDS} - {"marks"}
    listed = set(re.findall(r'"(\w+)"', api.split("export const KINDS = [")[1].split("]")[0]))
    assert listed == known and all(re.search(rf"\b{k}: \"", web) for k in known)


def test_times_to_leave_out_are_read_and_a_wrong_one_leaves_nothing_out(monkeypatch):
    read = lambda text: (monkeypatch.setattr(measures, "settings", lambda: SimpleNamespace(quality_leave_out=text)), measures.left_out())[1]  # noqa: E731
    assert read("") == ([], []) and read("yesterday") == ([], []) and read("2026-01-31T08:00Z") == ([], [])
    starts, ends = read("2026-01-31T08:00Z/2026-01-31T08:30Z, nonsense/x, 2026-02-01T10:00+01:00/2026-02-01T11:00+01:00")
    assert len(starts) == 2 and (ends[0] - starts[0]).seconds == 1800 and (starts[1].astimezone(UTC).hour, ends[1].astimezone(UTC).hour) == (9, 10)


def test_test_searches_are_left_out_of_the_search_time_and_stay_where_they_are(library, monkeypatch):
    add = lambda at, ms: db.rows("INSERT INTO searches (id, user_id, query, mode, results, latency_ms, created_at) VALUES (%s, 'score-cat', 'q', 'hybrid', 1, %s, %s)", (uuid.uuid4(), ms, at))  # noqa: E731
    now = datetime.now(UTC)
    try:
        add(now - timedelta(hours=1), 100), add(now - timedelta(hours=5), 9000)
        monkeypatch.setattr(measures, "left_out", lambda: ([now - timedelta(hours=6)], [now - timedelta(hours=4)]))
        speed = next(g for g in measures.scorecard("score-cat")["goals"] if g["name"] == "P95 search latency")
        assert (speed["value"], speed["n"]) == (100, 1) and db.one("SELECT count(*)::int AS n FROM searches WHERE user_id='score-cat'")["n"] == 2
    finally:
        db.rows("DELETE FROM searches WHERE user_id='score-cat'")


def labels(topics=(), ms=1000, **over):
    return measures.labels(state(scope=Scope("me"), **over), [list(x) for x in topics], ms)


def test_labels_say_only_what_code_can_tell():
    refused, wrong = {"answered": False, "unsupported": []}, {"answered": True, "unsupported": [{"reason": "has no citation"}, {"reason": "the cited passage is not by X and does not name them"}]}
    assert labels([["search", "ai"], ["search"], ["law"]])["topic"] == "search" and labels([["search"], ["law"]])["topic"] == "unclear" and labels()["topic"] == "unclear"
    assert labels(checks=refused) | {"topic": ""} == {"topic": "", "named": "none", "intent": "library", "outcome": "refused", "failure": "none", "outlier": "none"}  # to refuse can be right
    assert labels(checks=wrong)["failure"] == "wrong_author" and labels(checks={"answered": True, "complete": False})["failure"] == "not_finished" and labels()["failure"] == "unsupported"
    assert labels(ms=measures.SLOW + 1)["outlier"] == "slow" and labels(rounds=3)["outlier"] == "all_rounds" and labels(gaps=["x"])["outcome"] == "partly"


def test_a_label_says_whether_a_name_was_found():
    named = lambda status: labels(named=SimpleNamespace(status=status, titles=[], documents=[]))["named"]  # noqa: E731
    assert [named(s) for s in ("known", "ask", "unknown")] == ["known", "asked_back", "not_found"] and labels()["named"] == "none"


def test_an_answer_keeps_what_made_it_and_where_each_passage_came_from(library):
    r = ask("Why does fusion use ranks?", Scope("made"))
    row = db.one("SELECT made_with, sources, checks FROM agent_runs WHERE id=%s", (r["id"],))
    m, s = row["made_with"], row["sources"][0]
    assert f'version = "{m["app"]}"' in (Path(__file__).parents[1] / "pyproject.toml").read_text()  # of the code, not of what is installed
    assert m["library"] == provenance.library() and set(m["prompts"]) == {"plan", "reflect", "write", "write_blocks", "verify"} and m["search"]["rrf"] == 60 and m["chat"] == "offline"
    assert s["file"] == db.one("SELECT sha256 FROM documents WHERE id=%s", (s["document_id"],))["sha256"] and len(s["hash"]) == 16 and s["ranks"]
    assert row["checks"]["labels"] == r["checks"]["labels"] and "file" not in r["sources"][0]  # the reader's page does not need it
    k = measures.kinds("made")
    assert (k["answers"], k["labelled"], k["counts"]["outcome"]) == (1, 1, [("answered", 1)]) and measures.kinds("made-nobody")["labelled"] == 0


def test_a_passage_keeps_its_hash_when_only_the_layout_changes():
    assert provenance.passage("Fusion uses\nranks.") == provenance.passage("fusion  uses ranks") != provenance.passage("fusion uses scores")
    assert provenance.questions([{"question": "a"}, {"question": "b"}]) == provenance.questions([{"question": "b"}, {"question": "a"}]) != provenance.questions([{"question": "a"}])


def test_two_runs_are_compared_question_by_question_and_only_on_the_same_questions(library):
    def run(set_, **passed):
        evals._save("answers", {}, [], cases=[{"question": q, "passed": p} for q, p in passed.items()], set=set_, times=3)
    db.rows("DELETE FROM eval_runs WHERE suite='answers'")
    try:
        run("one", a=[True, True, False], b=[False, False, False], c=[True, True, True])
        assert evals.compare("answers") is None
        run("two", a=[False] * 3)
        assert evals.compare("answers") is None  # other questions
        run("one", a=[True, False, False], b=[True, True, True], c=[True, False, True])  # c failed once, which is chance
        c = evals.compare("answers")
        assert (c["worse"], c["better"], c["passed"], c["verdict"], c["changed"], c["same_library"]) == (["a"], ["b"], [2, 2], "look", [], True)
    finally:
        db.rows("DELETE FROM eval_runs WHERE suite='answers'")


def test_approved_questions_join_the_tests_by_number_and_held_out_ones_stay_closed(library, monkeypatch):
    d = db.one("SELECT d.sha256, d.title FROM documents d JOIN collections k ON k.name=d.collection WHERE k.members='{}' AND k.ai_enabled AND d.stage='ready' ORDER BY d.id LIMIT 1")
    closed = db.one("SELECT d.sha256 FROM documents d JOIN collections k ON k.name=d.collection WHERE k.members<>'{}' LIMIT 1")

    def add(key, status="approved", pages=(), answerable="yes"):
        return db.one("INSERT INTO examples (user_id, key, question, status, answerable, pages, reviewed_by) VALUES ('ex', %s, %s, %s, %s, %s, 'ex') RETURNING id, half", (key, f"SECRET {key}", status, answerable, Jsonb(list(pages))))
    try:
        page = [{"file": d["sha256"], "page": 999, "hash": None}]  # nobody can find it, so each of these fails
        made = [add(f"q{i}", pages=page) for i in range(8)]
        add("no", status="rejected", answerable=None), add("closed", pages=[{"file": closed["sha256"], "page": 1, "hash": None}])
        found, left_out = evals.approved()
        assert len(found) == 8 and left_out == 1 and {m["half"] for m in made} == {"tune", "held_out"} and found[0]["right"] == [[d["title"], 999]]
        monkeypatch.setattr(evals, "_items", lambda name: [])
        for run in (evals.retrieval(), evals.answers()):
            row = db.one("SELECT config, failures, cases FROM eval_runs ORDER BY id DESC LIMIT 1")
            tune = {f"Test question {m['id']}" for m in made if m["half"] == "tune"}
            assert {f["question"] for f in row["failures"]} == tune and len(row["cases"]) == 8 and row["config"]["left_out"] == 1 and "SECRET" not in str(row)
        assert run["metrics"]["held out questions passed"] == 0 and sum(run["metrics"]["failure causes"].values()) == 8  # counted, and not listed
    finally:
        db.rows("DELETE FROM examples WHERE user_id='ex'")
        db.rows("DELETE FROM eval_runs WHERE suite IN ('answers', 'retrieval')")


def test_the_scorecard_page_gets_everything_it_shows(library):
    from fastapi.testclient import TestClient

    from bookhound.server import app
    r = TestClient(app).get("/quality/scorecard", headers={"x-user": "nobody"})
    assert r.status_code == 200 and r.json()["compared"] == [] and r.json()["kinds"]["labelled"] == 0 and r.json()["goals"]
