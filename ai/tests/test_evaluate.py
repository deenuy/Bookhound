"""The second pipeline: what each evaluator may see, what happens when a model fails or a question comes, and how scores reach Langfuse."""
import json
import uuid
from types import SimpleNamespace
from unittest.mock import create_autospec

import pytest
from langfuse.api.scores.client import ScoresClient
from langfuse.api.scores.types import CreateScoreBatchResponse, CreateScoreBatchResults
from psycopg.types.json import Jsonb
from test_models import NO_GRAMMAR, REPLIES, SEEN, live  # noqa: F401 (live is a fixture)

from bookhound import db, evaluate, measures, outbox, tracing
from bookhound.agent import nodes
from bookhound.config import settings

FINE = {"acceptable": "pass", "right_author": "pass", "why": "ANALYST-OPINION"}
analysis = lambda **o: json.dumps(FINE | {"step": "none", "failure": "none"} | o)  # noqa: E731
judgement = lambda **o: json.dumps(FINE | {"supported": "pass", "every_part": "pass", "refusal_justified": "pass", "why": "JUDGE-OPINION"} | o)  # noqa: E731


@pytest.fixture
def on(live, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings(), "judge_model", "another-model")
    monkeypatch.setattr(evaluate, "make_room", lambda: False)
    db.rows("DELETE FROM agent_runs")
    yield
    db.rows("DELETE FROM agent_runs")


def an_id(share: bool) -> str:
    return next(r["id"] for _ in range(500) if (r := db.one("SELECT x::text AS id, in_random_share(x) AS share FROM gen_random_uuid() x"))["share"] == share)


def answer(text="Fusion uses ranks [1].", user="judged", feedback=None, doc=None, share=True, **checks):
    d = doc or db.one("SELECT d.id, d.title FROM documents d JOIN collections c ON c.name=d.collection WHERE c.ai_enabled AND c.members='{}' AND EXISTS (SELECT 1 FROM chunks WHERE document_id=d.id) LIMIT 1")
    c = db.one("SELECT page_no, text FROM chunks WHERE document_id=%s LIMIT 1", (d["id"],)) or {"page_no": 1, "text": "x"}
    rid = an_id(share)
    db.rows("INSERT INTO agent_runs (id, user_id, question, answer, sources, steps, checks, feedback) VALUES (%s,%s,'Why ranks?',%s,%s,%s,%s,%s)",
            (rid, user, text, Jsonb([{"n": 1, "document_id": d["id"], "title": d["title"], "page": c["page_no"], "text": c["text"][:1200]}]), Jsonb([{"name": "plan", "text": "THE-PLAN"}]),
             Jsonb({"answered": True, "claims": 1, "supported": 1, "unsupported": [], "complete": True} | checks), feedback))
    return rid


def rows(run):
    return {r["evaluator"]: r for r in db.rows("SELECT * FROM evaluations WHERE run_id=%s", (run,))}


def test_each_evaluator_sees_only_what_it_may(on):
    run = answer(unsupported=[{"text": "x", "reason": "SECRET-CHECK"}], feedback=-1, share=False)
    REPLIES.update(Analysis=[analysis()], Judgement=[judgement()])
    assert evaluate.next_one() and not evaluate.next_one()  # once for each version
    asked = {b["response_format"]["json_schema"]["name"]: (b["model"], json.dumps(b["messages"])) for b in SEEN if "response_format" in b}
    assert "THE-PLAN" in asked["Analysis"][1] and "THE-PLAN" not in asked["Judgement"][1] and asked["Judgement"][0] == "another-model" != asked["Analysis"][0]
    assert all(x not in text for _, text in asked.values() for x in ("SECRET-CHECK", "OPINION", "thumb"))
    r = rows(run)
    assert {k: v["status"] for k, v in r.items()} == {"code": "done", "analyst": "done", "judge": "done"} and r["code"]["chosen"] == "thumb"
    assert set(r["judge"]["verdicts"]) == {"acceptable", "right_author", "supported", "every_part"}


def test_a_refusal_is_asked_other_questions(on):
    run = answer(nodes.NOT_FOUND, answered=False, claims=0)
    REPLIES.update(Analysis=[analysis(acceptable="fail", step="act", failure="missing_evidence")], Judgement=[judgement(refusal_justified="fail", acceptable="fail")])
    assert evaluate.next_one()
    r = rows(run)
    assert set(r["judge"]["verdicts"]) == {"acceptable", "right_author", "refusal_justified"} and (r["analyst"]["step"], r["analyst"]["failure"]) == ("act", "missing_evidence")


def test_one_evaluator_that_fails_does_not_stop_the_other_and_is_tried_again(on):
    run = answer()
    REPLIES.update(Analysis=[analysis()], Judgement=["no json", "no json"])
    assert evaluate.next_one()
    r = rows(run)
    assert (r["analyst"]["status"], r["judge"]["status"], r["code"]["status"]) == ("done", "failed", "running") and r["judge"]["verdicts"] == {}
    assert not db.rows("SELECT 1 FROM score_outbox WHERE run_id=%s", (run,)) and not evaluate.next_one()  # it waits a while first
    for replies in (["no", "no"], ["no", "no"]):
        db.rows("UPDATE evaluations SET lease_until=NULL WHERE run_id=%s", (run,))
        REPLIES.update(Judgement=replies)
        assert evaluate.next_one()
    r = rows(run)
    assert r["code"]["status"] == "done" and r["judge"]["status"] == "failed" and not evaluate.next_one()  # after three tries it stays a failure, and the analyst was asked once
    sent = {s["name"] for s in db.rows("SELECT name FROM score_outbox WHERE run_id=%s", (run,))}
    assert "intent_correct" in sent and "correctness" not in sent  # nothing is made up for the judge


def test_a_question_comes_first_and_costs_no_try(on, monkeypatch):
    run = answer()
    REPLIES.update(Analysis=[analysis()], Judgement=[judgement()])
    busy = iter([False, False, True])  # a question arrives between the two evaluators
    monkeypatch.setattr(evaluate, "make_room", lambda: next(busy, False))
    unloaded = []
    monkeypatch.setattr("bookhound.llm.models.unload", unloaded.append)
    assert not evaluate.next_one()
    r = rows(run)
    assert r["code"]["status"] == "running" and r["code"]["tries"] == 0 and unloaded == ["another-model"]
    assert evaluate.next_one() and rows(run)["code"]["status"] == "done" and len([b for b in SEEN if "response_format" in b]) == 2  # neither was asked twice


def test_a_worker_that_died_leaves_the_answer_to_the_next_one(on):
    run = answer()
    assert evaluate.claim() == run and evaluate.claim() is None
    db.rows("UPDATE evaluations SET lease_until = now() - interval '1 second' WHERE run_id=%s", (run,))
    assert evaluate.claim() == run and rows(run)["code"]["tries"] == 2
    db.rows("UPDATE evaluations SET lease_until = now() - interval '1 second', tries = 3 WHERE run_id=%s", (run,))
    assert evaluate.claim() is None and rows(run)["code"]["status"] == "failed"


def test_what_is_never_judged(on):
    db.rows("INSERT INTO agent_runs (id, user_id, question, answer, checks) VALUES (gen_random_uuid(), 'a', 'q', 'which one?', '{\"asked_back\": true, \"answered\": false}'), (gen_random_uuid(), 'eval', 'q', 'a', '{}'), (gen_random_uuid(), 'a', 'q', NULL, '{}')")
    assert evaluate.claim() is None
    closed = db.one("SELECT d.id, d.title FROM documents d JOIN collections c ON c.name=d.collection WHERE NOT c.ai_enabled LIMIT 1")
    run = answer(doc=closed)
    assert evaluate.next_one() and rows(run)["code"]["status"] == "skipped" and not [b for b in SEEN if "response_format" in b]  # no model saw the text


def test_a_thumb_down_goes_first_then_a_refusal(on):
    plain, refused, thumb = answer(), answer(nodes.NOT_FOUND, answered=False), answer(feedback=-1)
    assert [evaluate.claim() for _ in range(3)] == [thumb, refused, plain]


def test_off_means_nothing_happens(on, monkeypatch):
    answer()
    monkeypatch.setattr(settings(), "judge_model", "")
    assert not evaluate.next_one() and not db.rows("SELECT 1 FROM evaluations") and measures.evaluators("judged") is None


def test_why_a_person_is_asked():
    ok, bad = {"verdicts": {"acceptable": "pass", "right_author": "pass"}}, {"verdicts": {"acceptable": "fail", "right_author": "pass"}}
    facts = {"cited": "pass", "right_author": "pass"}
    ask = lambda *a: evaluate.reason_to_ask(False, *a)  # noqa: E731
    assert ask(None, facts, ok, ok) is None and evaluate.reason_to_ask(True, -1, facts, ok, bad) == "random"  # also when there is another reason, or the sample would not be fair
    assert ask(None, facts, ok, bad) == "disagreement" and ask(-1, facts, ok, ok) == "thumb" and ask(None, facts | {"right_author": "fail"}, ok, ok) == "author"
    assert ask(None, facts, ok, None) is None and ask(None, facts, {"verdicts": {"acceptable": "unclear", "right_author": "pass"}}, None) == "unclear"


def test_only_a_share_is_read_and_what_has_a_reason(on):
    plain, down, refused, faulty = answer(share=False), answer(share=False, feedback=-1), answer(nodes.NOT_FOUND, share=False, answered=False), answer(share=False, unsupported=[{"text": "x", "reason": "y"}])
    assert {evaluate.claim() for _ in range(4)} == {down, refused, faulty, None} and not rows(plain)
    assert .15 < db.one("SELECT avg(in_random_share(gen_random_uuid())::int)::float AS x FROM generate_series(1, 5000)")["x"] < .25


def test_unclear_is_no_score_and_a_later_step_is_not_blamed():
    said = lambda step, a="fail": {"verdicts": {"acceptable": a, "right_author": "pass"}, "step": step}  # noqa: E731
    assert evaluate.scores(said("plan"), None) == {"intent_correct": False, "analyst: failed first": "plan"}
    assert evaluate.scores(said("act"), None)["tool_correct"] is False and evaluate.scores(said(None, "unclear"), None) == {}
    assert evaluate.scores(None, {"verdicts": {"acceptable": "fail", "supported": "unclear", "every_part": "pass"}}) == {"correctness": False, "completeness": True}


class Langfuse:
    """With the signature of the real client, so that a call that it would not accept fails here too."""
    def __init__(self, fail=0, refuse=()):
        self.sent, self.fail, self.refuse = [], fail, refuse
        self.api = SimpleNamespace(scores=create_autospec(ScoresClient, instance=True))
        self.api.scores.create.side_effect = self.create

    def create(self, *, request):
        if self.fail:
            self.fail -= 1
            raise ConnectionError("away")
        if request[0].name in self.refuse:
            return CreateScoreBatchResults(accepted=0, rejected=1, errors=[{"message": "no"}])
        self.sent += [r.model_dump() for r in request]
        return CreateScoreBatchResponse()


def test_scores_wait_while_langfuse_is_away_and_arrive_once(on, monkeypatch):
    run, lf = answer(), Langfuse(fail=1)
    monkeypatch.setattr(tracing, "client", lambda: lf)
    outbox.put(run, {"correctness": True, "analyst: failed first": "nothing"})
    assert outbox.send() == 0 and outbox.send() == 0 and not lf.sent  # it does not hammer a service that is away
    db.rows("UPDATE score_outbox SET next_try=now()")
    outbox.put(run, {"correctness": False})  # a changed mind before it was sent
    assert outbox.send() == 2 and outbox.send() == 0
    by = {s["name"]: s for s in lf.sent}
    assert by["correctness"]["value"] == 0 and by["correctness"]["data_type"] == "BOOLEAN" and by["correctness"]["id"] == f"{uuid.UUID(run).hex}-correctness" and by["analyst: failed first"]["value"] == "nothing"
    assert lf.sent[0]["timestamp"] == db.one("SELECT created_at AS t FROM agent_runs WHERE id=%s", (run,))["t"]  # Langfuse replaces a score only when its time is the same too


def test_a_score_that_langfuse_refuses_is_kept_and_does_not_block_the_others(on, monkeypatch):
    run, lf = answer(), Langfuse(refuse=["bad"])
    monkeypatch.setattr(tracing, "client", lambda: lf)
    outbox.put(run, {"bad": True})
    assert outbox.send() == 0
    outbox.put(run, {"good": True})
    assert outbox.send() == 1 and [s["name"] for s in db.rows("SELECT name FROM score_outbox")] == ["bad"]
    db.rows("UPDATE score_outbox SET tries=10")
    assert outbox.stuck() == 1


def test_without_langfuse_nothing_piles_up(on, monkeypatch):
    monkeypatch.setattr(tracing, "client", lambda: None)
    outbox.put(answer(), {"correctness": True})
    assert outbox.send() == 0 and not db.rows("SELECT 1 FROM score_outbox")
