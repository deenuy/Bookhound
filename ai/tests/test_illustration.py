"""An example with the reader's own numbers: which numbers are theirs, that code does every sum, and that it never passes for a page. Everything here is invented."""
import json

import pytest
from pydantic import ValidationError
from test_blocks import EVIDENCE, say
from test_coach import drawing, spoken

from bookhound.agent import blocks, coach, illustration, kinds

GIVEN = [("words", 2000.0), ("documents", 60.0)]
CHUNKS = {"part": "chunk", "amount": "g1", "size": 250, "way": "so_many_in_one_part", "other": "g2", "belongs": "each_has_the_amount", "simple": "Chunks do not overlap."}


@pytest.mark.parametrize("question, numbers, left", [
    ("What is a chunk? If I have 60 documents of 2,000 words, help me see it.", [("documents", 60), ("words", 2000)], "What is a chunk?"),
    ("How does sharding work with 12 million rows and 4 shards?", [("rows", 12e6), ("shards", 4)], "How does sharding work with 12 million rows and 4 shards?"),
    ("Suppose 40 rivers. Why do deltas grow?", [("rivers", 40)], "Why do deltas grow?"),
    ("Why do deltas grow, for example with 40 rivers?", [("rivers", 40)], "Why do deltas grow?"),
    ("Why is 60 the constant of fusion?", [], None), ("What does 8 bits mean?", [], None), ("Explain fusion in 3 sentences with an example", [], None), ("How does fusion work in 2 minutes?", [], None)])
def test_the_numbers_of_the_reader_are_taken_out_and_the_rest_is_searched(question, numbers, left):
    assert illustration.own_numbers(question) == numbers and (left is None or illustration.without_example(question) == left)


def sums(f, given, each=""):
    x, wrong = illustration.work_out(CHUNKS | f, given, each)
    return [f"{s.text}: {s.sum}" for s in x.sums] if x else wrong


def test_code_finds_the_sums_and_does_them():
    x, wrong = illustration.work_out(CHUNKS, GIVEN)
    assert not wrong and [(s.text, s.sum) for s in x.sums] == [("Chunks in one document", "2,000 ÷ 250 = 8"), ("Chunks in all", "8 × 60 = 480")]
    assert x.yours == ["2,000 words", "60 documents"] and x.assumed == ["250 words in one chunk", "chunks do not overlap"] and x.label == illustration.LABEL
    assert sums({"size": 300}, [("words", 2000.0), ("documents", 9.0)]) == ["Chunks in one document: 2,000 ÷ 300 = 6.67, so 7", "Chunks in all: 7 × 9 = 63"]  # a part of a chunk is a chunk
    assert sums({"part": "page", "size": 100, "belongs": "they_share_the_amount"}, [("rows", 12000.0), ("shards", 4.0)]) == ["Rows in one shard: 12,000 ÷ 4 = 3,000", "Pages in one shard: 3,000 ÷ 100 = 30"]
    assert sums({"part": "shard", "size": 3000, "belongs": "they_share_the_amount"}, [("rows", 12000.0), ("shards", 4.0)]) == ["Rows in one shard: 12,000 ÷ 4 = 3,000"]  # no smaller part is needed
    assert sums({"part": "bytes", "size": 4, "way": "so_many_parts_in_each", "other": "", "belongs": "not_at_all"}, [("numbers", 768.0)]) == ["Bytes in all: 768 × 4 = 3,072"]


def test_the_words_of_the_reader_decide_what_belongs_to_what():
    for q in ("I have 60 documents of 2,000 words.", "Take 60 documents with 2,000 words each.", "If I have a document of 2000 words and 60 documents, what is a chunk?"):
        given = illustration.own_numbers(q)
        each = illustration.in_each(q, given)
        assert given[int(each[1:]) - 1][0] == "words" and sums({"amount": "g1", "other": "g2", "belongs": "they_share_the_amount"}, given, each) == ["Chunks in one document: 2,000 ÷ 250 = 8", "Chunks in all: 8 × 60 = 480"]
    assert illustration.in_each("I have 12,000 rows and 4 shards", [("rows", 12000.0), ("shards", 4.0)]) == ""


@pytest.mark.parametrize("change", [{"part": "documents"}, {"part": "250 words"}, {"part": ""}, {"size": 1}, {"size": 2000}, {"other": ""}, {"other": "g1"}, {"belongs": "not_at_all"}])
def test_a_form_that_makes_no_sense_gives_no_example_and_says_why(change):
    x, wrong = illustration.work_out(CHUNKS | change, GIVEN)
    assert x is None and wrong


def test_text_that_is_searched_needs_no_model():
    f = illustration.usual(GIVEN, "What is vector search?")
    assert illustration.work_out(f, GIVEN)[0].sums[-1].sum == "8 × 60 = 480" and illustration.usual(GIVEN, "What is a poem?") is None and illustration.usual([("rows", 9000.0)], "How does an index work?") is None
    assert [s.sum for s in illustration.work_out(illustration.usual([("words", 3000.0)], "chunks"), [("words", 3000.0)])[0].sums] == ["3,000 ÷ 250 = 12"]


def test_one_and_many():
    assert [illustration.one(x) for x in ("documents", "queries", "batches", "boxes", "class", "bytes")] == ["document", "query", "batch", "box", "class", "byte"] and [illustration.many(x) for x in ("chunk", "query", "batch", "day")] == ["chunks", "queries", "batches", "days"]


def test_the_form_has_no_place_for_a_result():
    f = illustration.form(2)
    assert f.model_validate(CHUNKS)
    for bad in ({"amount": "1000"}, {"way": "power"}, {"other": "g3"}, {"size": 0}):
        with pytest.raises(ValidationError):
            f.model_validate(CHUNKS | bad)


def test_it_stands_under_its_own_label_and_is_never_counted(monkeypatch):
    s, _ = drawing(monkeypatch, CHUNKS, picture=False)
    s |= {"counted": GIVEN, "asked": "What is a chunk?"}
    s |= coach.illustrate(s)
    made = blocks.read(s["answer_blocks"])
    assert [b.type for b in made] == ["summary", "script", "illustration", "markdown"] and s["answer"] == blocks.as_text(made) and not kinds.problems("spoken", s["answer_blocks"])
    assert f"**{illustration.LABEL}**" in s["answer"] and "2,000 words (yours)" in s["answer"] and "250 words in one chunk (assumed)" in s["answer"] and "8 × 60 = 480" in s["answer"]
    assert not any("400" in c["text"] or "chunk" in c["text"].lower() for c in coach.nodes._claims(s)) and coach.illustrate(s) == {}
    failed = drawing(monkeypatch, {"part": "x"}, picture=False)[0] | {"counted": GIVEN}
    assert "could not work out an example" in (failed | coach.illustrate(failed))["answer"]


@pytest.mark.parametrize("question, form, aim", [
    ("Why does fusion work better than one list?", "spoken", "better"), ("Why do teams test?", "spoken", "why"), ("BM25 vs vectors", "spoken_versus", "versus"), ("What exactly is a delta and an estuary?", "spoken_versus", "versus"),
    ("What is rank fusion?", "spoken", "what"), ("How does fusion work?", "spoken", "how"), ("What is chunking and why does it matter?", "spoken", "why")])
def test_the_headline_is_told_what_the_question_is_after(question, form, aim):
    kind = "comparison" if kinds.COMPARES.search(question) else "topical"
    assert coach.form_for(question, kind, False) == form and coach.asks(question, form) == aim
    said = coach._purpose(question, form, False)
    assert json.dumps(question) in said and coach.AIMS[aim] in said


def test_a_long_answer_goes_from_the_idea_to_the_formula():
    f = {k: v for k, v in json.loads(spoken()).items() if k != "script"} | {"beats": [{"title": t, "sentences": [say(f"This is the {t} of it.", 1)]} for t in ("Math", "Trade-offs", "Intuition", "Mechanism", "Anything")]}
    script = next(b for b in blocks.Maker(EVIDENCE).make("spoken_long", f) if b.type == "script")
    assert [p.title for p in script.parts] == ["Intuition", "Mechanism", "Math", "Trade-offs"]
