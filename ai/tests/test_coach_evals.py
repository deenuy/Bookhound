"""What code holds against an answer of the coach and against the marks of a reply. No model and no database. Everything here is invented."""
import json

from test_blocks import EVIDENCE, say
from test_coach import FLOW, LINES, LONG, spoken

from bookhound import evals
from bookhound.agent import blocks, illustration, kinds

SET = [{"name": "suggest", "interview": [{"about": "why", "question": "Why?"}]}]


def faults(question, *lines, after="", steps=SET, extra=(), **more):
    made = blocks.Maker(EVIDENCE).make("spoken", json.loads(spoken(*(lines or [*LINES, "A small gap and a large gap look the same to it.", "That is the price of not using scores."]), **more)))
    return evals._spoken_faults({"answer_blocks": blocks.dump([*made, *extra]), "checks": {"unsupported": []}}, steps, False, question, after)


def test_a_good_answer_has_no_faults():
    assert faults("How does rank fusion work?", diagram=FLOW) == [] and faults("What is rank fusion?") == []


def test_each_fault_is_named():
    assert faults("How does rank fusion work?") == ["no picture of how it works"] and "a sentence too long for one breath" in faults("What is rank fusion?", LONG, *LINES)
    assert "a set phrase" in faults("What is rank fusion?", "Under the hood, it adds ranks.", *LINES) and "no question to practise" in faults("What is rank fusion?", steps=[])
    assert faults("Why does rank fusion help?") == ["the headline gives no reason"] and faults("Why does rank fusion help?", headline=say("Fusion helps because ranks compare.", 1)) == []


def test_a_headline_on_the_turn_before_is_a_fault():
    before = "What does a reranker do?"
    assert faults("What is rank fusion?", after=before) == [] and "the headline is about the question before" in faults("What is rank fusion?", after=before, headline=say("A reranker reads what fusion gives it.", 1))
    assert "the headline is about something else" in faults("What is rank fusion?", headline=say("Rivers carry sand.", 1))


def test_the_example_of_the_reader_has_to_be_there():
    q = "What is rank fusion? Suppose I have 60 documents of 2,000 words."
    given = illustration.own_numbers(q)
    x, _ = illustration.work_out(illustration.usual(given, "search"), given)
    assert "the reader's own example is missing" in faults(q) and faults(q, extra=[x]) == []


def marked(**more):
    b = blocks.Marks(question="Why ranks?", points=[blocks.Point(text="Ranks compare.", about="why", said="yes")], marks=[blocks.Mark(name="data", score=4, reason="Read.")], **more)
    return {"answer_blocks": blocks.dump([b])}


def test_a_true_reply_has_to_be_marked_as_one():
    against = {"mistakes": [blocks.Mistake(text="Scores differ.", said="Scores are the same.")]}
    assert evals._marked_faults({}, marked()) == [] and evals._marked_faults({}, marked(**against)) == ["a true reply was called wrong"]
    assert evals._marked_faults({"wrong": True}, marked()) == ["a false sentence was not found"] and evals._marked_faults({"wrong": True}, marked(**against)) == []
    assert evals._marked_faults({}, {"answer_blocks": []}) == ["no marks"]
    unseen = marked()
    unseen["answer_blocks"][0]["marks"][0]["score"] = 0
    assert evals._marked_faults({"exercise": {}}, unseen) == [] and evals._marked_faults({"exercise": {"rows": []}}, unseen) == ["the reader used the table and it was not seen"]


def test_every_row_of_the_set_can_be_scored():
    rows = [json.loads(x) for x in (evals.SAMPLES / "coach.jsonl").read_text("utf8").splitlines() if x]
    assert all(("reply" in r) or ({"long", "answerable"} <= r.keys()) for r in rows) and any("after" in r for r in rows) and any(illustration.own_numbers(r["question"]) for r in rows)
    assert kinds.of("Compare keyword search and vector search", "Compare keyword search and vector search", None) == "comparison"
