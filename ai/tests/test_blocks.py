"""Answers in typed blocks: which kind a question is, what the model may fill in, what code drops, and what happens when the form can not be used."""
import json

import pytest
from pydantic import ValidationError

from bookhound import db, measures
from bookhound.agent import NOT_FOUND, ask, blocks, kinds
from bookhound.agent.authors import Catalogue, resolve
from bookhound.config import settings
from bookhound.retrieval.search import Scope

from test_authors import BOOKS
from test_models import REPLIES, SEEN, live, plan  # noqa: F401

EVIDENCE = [{"document_id": 7, "title": "Rivers of Data", "page": 3, "text": "A delta is the land that a river builds where it meets the sea.\nIt grows with every flood, and it is seldom still."},
            {"document_id": 8, "title": "Quiet Machines", "page": 12, "text": "Rohan Velde writes that a machine which is quiet is well oiled."}]


def say(text, *cites):
    return {"text": text, "cites": list(cites)}


def of(thing, text, *cites):
    return {"of": thing, **say(text, *cites)}


def form(**fields):
    return json.dumps({**fields, "missing": fields.get("missing", [])})


@pytest.mark.parametrize("question, kind", [
    ("How do rivers move sand?", "topical"),
    ("What is a delta?", "definition"),
    ("What is reciprocal rank fusion (RRF)?", "definition"),
    ("Define vocabulary mismatch", "definition"),
    ("What does saturation mean?", "definition"),
    ("What is the best way to cross a delta?", "topical"),
    ("What is a delta, and how do I cross it?", "topical"),
    ("Compare how Penhallow and Rohan Velde explain change", "comparison"),
    ("What is the difference between a delta and an estuary?", "comparison"),
    ("How does a delta differ from an estuary?", "comparison"),
    ("Bi-encoder vs cross-encoder in search", "comparison"),
    ("Which books in my library cover rivers?", "navigational"),
    ("List all papers about permissions", "navigational"),
    ("Do I have any books on knots?", "navigational"),
    ("What else has Orla Penhallow written?", "navigational"),
    ("What does Orla Penhallow say about deltas?", "author_scoped"),
    ("Summarise the book Rivers of Data", "summarize_doc"),
    ("Summarize chapter 4 of Rivers of Data", "summarize_doc"),
    ("Give me an overview of river law", "topical"),  # a subject and not a work
    ("According to Rivers of Data, how do deltas form?", "known_item"),
    ("Hello!", "chit_chat"),
    ("Thank you very much", "chit_chat"),
    ("Hello world programs: why are they short?", "topical"),
])
def test_the_kind_of_a_question(question, kind):
    n = resolve(question, BOOKS)
    assert kinds.of(question, n.question if n else question, n) == kind


def test_an_open_document_and_a_conversation_change_the_kind():
    assert kinds.of("What is this about?", "What is this about?", None, document=True) == "summarize_doc"
    assert kinds.of("Why does it move?", "Why does it move?", None, document=True) == "known_item"
    assert kinds.of("And for papers?", "And for papers?", None, earlier=["Which books cover rivers?"]) == "navigational"
    assert kinds.of("Why?", "What is a delta?", None, earlier=["Which books cover rivers?"]) == "definition"  # as the planner made it stand alone


@pytest.mark.parametrize("question, things", [
    ("What is the difference between a leader and a follower in replication?", ["Leader", "Follower"]),
    ("Compare how Penhallow and Rohan Velde explain change", ["Orla Penhallow", "Rohan Velde"]),
    ("Compare bi-encoders with cross-encoders", ["Bi-encoders", "Cross-encoders"]),
    ("BM25 vs vector search for product codes", ["BM25", "Vector search"]),
    ("How does a delta differ from an estuary?", ["Delta", "Estuary"]),
    ("Compare the chapters", []),
    ("Compare the main ways to cross a delta", []),
    ("Compare a delta to an estuary", ["Delta", "Estuary"]),
])
def test_the_things_a_question_compares(question, things):
    assert kinds.compared(question, resolve(question, BOOKS)) == things


def test_what_a_list_of_books_should_be_about():
    assert kinds.subject("Which books in my library cover differential privacy?", None) == "differential privacy"
    assert kinds.subject("Which books did Orla Penhallow write?", resolve("Which books are by Orla Penhallow?", BOOKS)) == ""


def test_every_kind_has_a_form_that_can_only_hold_its_own_blocks():
    makes = {"summary": "summary", "definition": "definition", "table": "compare_table", "steps": "steps", "details": "markdown", "quotes": "passage_quote", "books": "book_list",
             "headline": "summary", "script": "script", "beats": "script", "design": "script", "diagram": "diagram", "analogy": "aid", "mnemonic": "aid", "points": "markdown",
             "so_what": "brief", "reasons": "brief", "gains": "brief", "say": "brief", "options": "compare_table", "means": "brief", "risks": "brief", "pick": "brief", "needs": "brief"}
    for name, k in kinds.KINDS.items():
        assert {makes[f] for f in k.fields} <= set(k.allowed) and set(k.required) <= set(k.allowed)
        if k.fields:
            assert set(blocks.form(name).model_json_schema()["properties"]) >= set(k.fields)
            assert all(f"`{f}`" in blocks.told(name) for f in k.fields)


def _most(kind, size, field):
    return blocks.form(kind, size=size).model_json_schema()["properties"].get(field, {}).get("maxItems")


def test_the_length_that_was_chosen_sets_the_limits_of_the_form():
    assert blocks.form("topical").model_json_schema() == blocks.form("topical", size="balanced").model_json_schema()
    assert blocks.told("topical") == blocks.told("topical", size="balanced")
    for field in ("summary", "details", "steps"):
        assert _most("topical", "short", field) <= _most("topical", "", field) <= _most("topical", "thorough", field)
    assert _most("topical", "short", "details") < _most("topical", "", "details") < _most("topical", "thorough", "details")
    for size in ("", "short", "thorough", 1, 2, 4, 40):  # what is told and what is allowed are the same fields, and every kind can still be answered
        for name, k in kinds.KINDS.items():
            if k.fields:
                has = set(blocks.form(name, size=size).model_json_schema()["properties"]) - {"missing"}
                assert has and all((f"`{f}`" in blocks.told(name, size=size)) == (f in has) for f in k.fields)
                assert {"summary": "summary", "table": "table", "definition": "definition", "books": "books", "headline": "headline", "so_what": "so_what"}[k.fields[0]] in has


@pytest.mark.parametrize("n", [1, 2, 3, 5, 8])
def test_a_number_of_sentences_is_the_most_there_can_be(n):
    assert sum(_most("topical", n, f) or 0 for f in ("summary", "details", "steps", "quotes")) == n
    with pytest.raises(ValidationError):
        blocks.form("topical", size=n).model_validate({"summary": [say("One thing.", 1)] * (n + 1), "details": [], "missing": []})


def test_a_table_gets_fewer_rows_when_short_is_chosen():
    things = ["Delta", "Estuary"]
    row = {"aspect": "Origin", "cells": [of("Delta", "Built by a river", 1), of("Estuary", "Shaped by the tide", 1)]}
    given = {"summary": [say("They differ.", 1)], "table": {"rows": [row] * 4}, "missing": []}
    for columns in ([], things):
        assert blocks.form("comparison", columns).model_validate(given)
        with pytest.raises(ValidationError):
            blocks.form("comparison", columns, "short").model_validate(given)
    assert "two or three rows" in blocks.told("comparison", things, "short")


def test_a_block_of_an_unknown_type_is_refused_and_a_known_one_survives_storage():
    with pytest.raises(ValidationError):
        blocks.AnswerBlocks(blocks=[{"type": "pie_chart", "text": "x"}])
    with pytest.raises(ValidationError):
        blocks.AnswerBlocks(blocks=[{"type": "definition", "term": "x"}])
    made = blocks.Maker(EVIDENCE).make("definition", {"definition": {"term": "Delta", **say("Land that a river builds.", 1)}})
    assert blocks.read(json.loads(json.dumps(blocks.dump(made)))) == made


def test_citations_that_no_passage_has_are_dropped_and_counted():
    m = blocks.Maker(EVIDENCE)
    made = m.make("topical", {"summary": [say("A delta is land [2].", 1, 9), say("It is seldom still.", 0)]})
    assert [[c.n for c in s.citations] for s in made[0].sentences] == [[1, 2], []] and made[0].sentences[0].text == "A delta is land."
    assert m.invalid == 2 and made[0].sentences[0].citations[0].document_id == 7 and made[0].sentences[0].citations[0].page == 3


def test_a_quotation_has_the_words_of_the_passage_or_is_dropped():
    m = blocks.Maker(EVIDENCE)
    q = m.quote({"passage": 2, "text": "a river builds where it meets the sea. It grows with every flood"})  # the wrong number, the right words, and a line break in the page
    assert (q.text, q.page, q.title, q.citations[0].n) == ("a river builds where it meets the sea. It grows with every flood", 3, "Rivers of Data", 1)
    assert m.quote({"passage": 1, "text": "A delta is the land that nobody ever builds anywhere"}) is None and m.invalid == 1


def test_a_table_has_a_cell_for_everything_that_is_compared():
    f = {"summary": [say("They differ.", 1)], "table": {"rows": [{"aspect": "Origin", "cells": [of("Delta", "Built by a river", 1), of("Estuary", "not mentioned")]}, {"aspect": "Colour", "cells": [of("Delta", ""), of("Estuary", "n/a")]}]}}
    made = blocks.Maker(EVIDENCE).make("comparison", f, ["Delta", "Estuary"])
    t = made[1]
    assert t.columns == ["", "Delta", "Estuary"] and [[c.text for c in r] for r in t.rows] == [["Origin", "Built by a river", "Not covered"]]  # a row that says nothing is left out
    assert [s.text for s in blocks.statements(t)] == ["Delta, Origin: Built by a river"]
    assert kinds.problems("comparison", blocks.dump(made), ["Delta", "Estuary"]) == []
    assert kinds.problems("comparison", blocks.dump(made[:1])) == ["compare_table is missing"]
    assert kinds.problems("comparison", blocks.dump(made), ["Delta", "Lagoon"]) == ["the table says nothing about Lagoon"]
    assert kinds.problems("definition", blocks.dump(made)) == ["definition is missing", "compare_table does not belong here"]


def test_the_words_of_the_reader_name_the_things_before_those_of_the_planner():
    longer = "How does the write speed of B-trees compare to LSM-trees?"
    assert kinds.compared(longer, None, "B-trees vs LSM-trees for write speed") == ["B-trees", "LSM-trees"]
    assert kinds.compared("What is the difference between a delta and an estuary?", None, "And versus an estuary?") == ["Delta", "Estuary"]  # a follow-up does not name both
    assert kinds.compared("What is the difference between a delta and an estuary?", None, "How do they differ?") == ["Delta", "Estuary"]


@pytest.mark.parametrize("things, cells, uneven", [
    (["Delta", "Estuary"], [of("Delta", "River", 1), of("Estuary", "Sea", 1)], False),
    (["Delta", "Estuary"], [of("Estuary", "Sea", 1), of("Delta", "River", 1)], False),               # in the other order
    (["Delta", "Estuary"], [of("deltas", "River", 1), of("ESTUARY", "Sea", 1)], False),
    ([], [of("Delta", "River", 1), of("Estuary", "Sea", 1)], False),                                 # the model names them
    (["Delta", "Estuary"], [of("Delta", "River", 1), of("Lake", "Sea", 1)], True),
    (["Delta", "Estuary"], [of("Delta", "River", 1), of("Delta", "Sea", 1)], True),
    ([], [of("Delta", "River", 1)], True),                                                           # nothing to compare it with
])
def test_an_entry_stands_under_the_thing_it_names(things, cells, uneven):
    m = blocks.Maker(EVIDENCE)
    t = m.make("comparison", {"summary": [say("They differ.", 1)], "table": {"rows": [{"aspect": "Origin", "cells": cells}]}}, things)[1]
    assert m.uneven == uneven
    if not uneven:
        assert t.columns == ["", "Delta", "Estuary"] and [c.text for c in t.rows[0]] == ["Origin", "River", "Sea"]


def test_a_thing_that_a_row_leaves_out_is_not_covered():
    m = blocks.Maker(EVIDENCE)
    t = m.make("comparison", {"summary": [say("They differ.", 1)], "table": {"rows": [{"aspect": "Origin", "cells": [of("Estuary", "Sea", 1)]}]}}, ["Delta", "Estuary"])[1]
    assert [c.text for c in t.rows[0]] == ["Origin", "Not covered", "Sea"] and not m.uneven


def test_an_entry_that_begins_with_another_thing_is_in_the_wrong_column():
    t = blocks.CompareTable(columns=["", "BM25", "TF-IDF"], rows=[[blocks.Said(text=x) for x in r] for r in (
        ["Counts", "TF-IDF adds up the counts.", "It levels off."], ["Length", "BM25 has a setting for it.", "Less than BM25 does."])])
    assert blocks.misplaced(t) == {"BM25, Counts: TF-IDF adds up the counts.": "TF-IDF"}


def test_an_entry_that_is_not_backed_goes_and_the_rest_stays():
    row = lambda a, *cells: {"aspect": a, "cells": list(cells)}  # noqa: E731
    made = blocks.Maker(EVIDENCE).make("comparison", {"summary": [say("They differ.", 1)], "table": {"rows": [row("Origin", of("Delta", "River", 1), of("Estuary", "Sea", 1)), row("Age", of("Delta", "Old", 1), of("Estuary", "Older", 2))]}}, ["Delta", "Estuary"])
    left = blocks.withdraw(made, {"Estuary, Origin: Sea", "Delta, Age: Old", "Estuary, Age: Older"})
    assert [[c.text for c in r] for r in left[1].rows] == [["Origin", "River", "Not covered"]] and left[0] == made[0]
    assert [b.type for b in blocks.withdraw(made, {s.text for s in blocks.statements(made[1])})] == ["summary"]
    assert blocks.withdraw(made, {"They differ."}) == made  # a sentence is told and not taken


def test_the_text_of_an_answer_says_the_same_as_its_blocks():
    made = blocks.Maker(EVIDENCE).make("comparison", {"summary": [say("They differ.", 1)], "table": {"rows": [{"aspect": "Use | care", "cells": [of("Delta", "Wet.", 1), of("Desert", "Dry", 2)]}]}}, ["Delta", "Desert"])
    assert blocks.as_text(made) == "They differ [1].\n\n|  | Delta | Desert |\n| --- | --- | --- |\n| Use \\| care | Wet [1]. | Dry [2] |"
    assert blocks.refs(made) == {1, 2}


def test_half_a_form_is_shown_as_far_as_it_goes():
    m, whole = blocks.Maker(EVIDENCE), form(summary=[say("A delta is land.", 1), say("It grows.", 1)], steps=[], details=[], quotes=[])
    seen = [blocks.as_text(m.make("topical", blocks.half(whole[:n]))) for n in range(len(whole))]
    assert seen[10] == "" and "A delta is la" in seen and seen[-1] == "A delta is land [1]. It grows [1]."


# --- through the graph, with a server that answers what it is told

@pytest.fixture
def filled(live, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings(), "answer_mode", "blocks")

    def run(question, *forms, name="Answer", scope=None, verdicts=None, **more):
        REPLIES.update({"Plan": [plan(more.pop("query", question), simple=True).replace('"q"', json.dumps(question))], name: list(forms),
                        "Verdicts": [json.dumps({"verdicts": [{"claim": i, "supported": True, "reason": ""} for i in range(20)]})] * 3 if verdicts is None else verdicts, **more})
        events = []
        r = ask(question, scope or Scope("me"), emit=events.append)
        return r, events
    return run


def test_a_topical_question(filled):
    r, events = filled("Why does fusion use ranks?", form(summary=[say("Fusion adds reciprocal ranks.", 1)], steps=[], details=[say("Raw scores can not be added.", 1)], quotes=[]))
    assert [b["type"] for b in r["answer_blocks"]] == ["summary", "markdown"] and r["checks"]["claims"] == 2
    assert r["answer"] == "Fusion adds reciprocal ranks [1].\n\n- Raw scores can not be added. [1]"
    assert r["checks"]["measured"]["format_compliance"] is True and r["checks"]["labels"]["answer_kind"] == "topical"
    kept = db.one("SELECT answer, answer_blocks FROM agent_runs WHERE id=%s", (r["id"],))
    assert kept["answer"] == r["answer"] and kept["answer_blocks"] == r["answer_blocks"]
    assert [s["n"] for s in r["sources"] if s["cited"]] == [1]
    kinds_seen = [e["type"] for e in events]
    assert kinds_seen.index("step") < kinds_seen.index("blocks") < kinds_seen.index("done")
    assert "".join(e["text"] for e in events if e["type"] == "token") == r["answer"]  # an older page knows only this
    sent = next(b for b in SEEN if b.get("response_format", {}).get("json_schema", {}).get("name") == "Answer")
    assert sent["max_tokens"] and "properties" not in sent["messages"][0]["content"]  # the server holds the model to the schema, so it is not read as text too


def test_a_definition(filled):
    r, _ = filled("What is vocabulary mismatch?", form(definition={"term": "Vocabulary mismatch", **say("The gap between the asker's words and the author's words.", 1)}, details=[], quotes=[]))
    assert [b["type"] for b in r["answer_blocks"]] == ["definition"] and r["checks"]["measured"]["format_compliance"]


def test_a_comparison_gives_the_model_the_columns(filled):
    row = {"aspect": "Speed", "cells": [of("Bi-encoder", "Fast", 1), of("Cross-encoder", "Slow", 1)]}
    r, _ = filled("What is the difference between a bi-encoder and a cross-encoder?", form(summary=[say("One is faster.", 1)], table={"rows": [row]}))
    assert r["answer_blocks"][1]["columns"] == ["", "Bi-encoder", "Cross-encoder"] and r["checks"]["claims"] == 3
    sent = next(b for b in SEEN if b.get("response_format", {}).get("json_schema", {}).get("name") == "Answer")
    assert "Bi-encoder | Cross-encoder" in sent["messages"][0]["content"]


def _verdicts(*bad):
    return json.dumps({"verdicts": [{"claim": i, "supported": i not in bad, "reason": "it says something else" if i in bad else ""} for i in range(20)]})


def test_a_table_entry_without_a_passage_is_not_shown(filled):
    f = form(summary=[say("One is faster.", 1)], table={"rows": [{"aspect": "Speed", "cells": [of("Bi-encoder", "Fast", 1), of("Cross-encoder", "Slow", 1)]}]})
    r, events = filled("What is the difference between a bi-encoder and a cross-encoder?", f, f, verdicts=[_verdicts(2), _verdicts(2)])
    c = r["checks"]
    assert [x["text"] for x in r["answer_blocks"][1]["rows"][0]] == ["Speed", "Fast", "Not covered"]
    assert r["answer"].endswith("| Speed | Fast [1] | Not covered |") and "Slow" not in r["answer"]
    assert (c["claims"], c["supported"], c["unsupported"]) == (2, 2, []) and [w["text"] for w in c["withdrawn"]] == ["Cross-encoder, Speed: Slow"]
    assert c["measured"]["cells_withdrawn"] == 1 and c["measured"]["format_compliance"] and events[-1]["answer_blocks"] == r["answer_blocks"]
    assert db.one("SELECT answer FROM agent_runs WHERE id=%s", (r["id"],))["answer"] == r["answer"]


def test_a_second_try_that_backs_everything_loses_no_entry(filled):
    f = form(summary=[say("One is faster.", 1)], table={"rows": [{"aspect": "Speed", "cells": [of("Bi-encoder", "Fast", 1), of("Cross-encoder", "Slow", 1)]}]})
    r, _ = filled("What is the difference between a bi-encoder and a cross-encoder?", f, f, verdicts=[_verdicts(2), _verdicts()])
    assert r["checks"]["claims"] == 3 and "withdrawn" not in r["checks"] and r["checks"]["measured"]["cells_withdrawn"] == 0


def test_a_table_with_two_entries_for_one_thing_is_asked_for_again(filled):
    table = lambda second: {"rows": [{"aspect": "Speed", "cells": [of("Bi-encoder", "Fast", 1), of(second, "Slow", 1)]}]}  # noqa: E731
    r, _ = filled("Compare the encoders", *(form(summary=[say("One is faster.", 1)], table=table(x)) for x in ("Bi-encoder", "Cross-encoder")))
    assert r["answer_blocks"][1]["columns"] == ["", "Bi-encoder", "Cross-encoder"]
    assert any("has to be the name of that thing" in b["messages"][-1]["content"] for b in SEEN if "messages" in b)


def test_a_list_of_books_comes_from_the_catalogue(filled):
    r, _ = filled("Which books in my library cover search?", json.dumps({"books": [1, 1, 99]}), name="Books", query="search")
    summary, books = r["answer_blocks"]
    assert summary["own"] and books["type"] == "book_list" and len(books["items"]) == 1 and r["checks"]["claims"] == 0 and r["checks"]["answered"]
    b = books["items"][0]
    assert db.one("SELECT title FROM documents WHERE id=%s", (b["document_id"],))["title"] == b["title"]
    r, _ = filled("Which books in my library cover basket weaving?", json.dumps({"books": []}), name="Books", query="search")
    assert [b["type"] for b in r["answer_blocks"]] == ["abstain"]


def test_a_list_of_books_never_names_one_that_the_reader_may_not_see(filled):
    seen = filled("Which documents mention a stairway?", json.dumps({"books": list(range(1, 13))}), name="Books", query="stairway")[0]["answer_blocks"]
    hidden = {d["id"] for d in db.rows("SELECT id FROM documents WHERE collection='Client matters'")}
    assert hidden and not hidden & {i["document_id"] for b in seen if b["type"] == "book_list" for i in b["items"]}


def test_what_the_library_does_not_hold(filled):
    r, _ = filled("How do I prune an apple tree?", form(summary=[say("NOT_FOUND", 1)], steps=[], details=[], quotes=[]), query="search ranking")
    b, = r["answer_blocks"]
    assert b["type"] == "abstain" and b["reason"] == NOT_FOUND and "none of them covers it" in b["library_boundary"]
    assert not r["checks"]["answered"] and r["answer"].startswith(NOT_FOUND) and r["checks"]["measured"]["format_compliance"]


@pytest.mark.parametrize("first", ["The provided passages do not contain information on apple trees.", "NOT_FOUND"])
def test_an_answer_that_opens_with_what_is_missing_is_a_refusal(filled, first, monkeypatch):
    from bookhound.agent import nodes
    monkeypatch.setattr(nodes, "SHOW_EVERY", 0)
    r, events = filled("How do I prune an apple tree?", form(summary=[say(first, 1), say("Fusion uses ranks.", 1)], steps=[], details=[], quotes=[]), query="search ranking")
    assert [b["type"] for b in r["answer_blocks"]] == ["abstain"] and not [e for e in events if e.get("draft")]  # and the reader never saw the sentence


def test_a_sentence_about_what_is_missing_is_left_out(filled):
    r, _ = filled("Why does fusion use ranks?", form(summary=[say("Fusion adds reciprocal ranks.", 1)], steps=[], details=[say("The passages do not mention the price.", 1), say("NOT_FOUND", 1)], quotes=[]))
    assert r["answer"] == "Fusion adds reciprocal ranks [1]." and r["checks"]["claims"] == 1


def test_a_greeting_searches_nothing(filled):
    r, _ = filled("Hello!", form())
    assert r["answer_blocks"][0]["type"] == "markdown" and not r["sources"] and not SEEN and r["checks"]["labels"]["answer_kind"] == "chit_chat"


def test_a_part_that_is_not_covered_is_named_and_the_other_is_answered(filled):
    r, _ = filled("What is chunk size, and what is the bread recipe?", form(summary=[say("Large chunks blur the vector.", 1)], steps=[], details=[], quotes=[], missing=["the bread recipe", "the price of gold"]), query="chunk size")
    note = r["answer_blocks"][-1]
    assert note["own"] and note["text"] == "The passages I read do not cover this part: the bread recipe." and r["answer"].endswith(note["text"])  # nobody asked about gold
    assert r["checks"]["claims"] == 1 and r["checks"]["labels"]["outcome"] == "partly"


def test_one_bad_form_is_asked_again_and_two_give_running_text(filled):
    good = form(summary=[say("Large chunks blur the vector.", 1)], steps=[], details=[], quotes=[])
    r, _ = filled("Why does chunk size matter?", '{"summary": [{"te', good, query="chunk size")
    assert r["answer_blocks"][0]["type"] == "summary" and "could not be used" in [b for b in SEEN if b.get("response_format", {}).get("json_schema", {}).get("name") == "Answer"][1]["messages"][1]["content"]
    r, events = filled("Why does chunk size matter?", "nothing like it", "{}", query="chunk size", write=["Large chunks blur the vector [1]."])
    assert [b["type"] for b in r["answer_blocks"]] == ["markdown"] and r["answer"] == "Large chunks blur the vector [1]." and r["checks"]["claims"] == 1
    assert r["checks"]["format"] == {"fallback": True, "invalid": 0} and r["checks"]["measured"]["format_compliance"] is False and events[-1]["type"] == "done"


def test_a_statement_without_support_is_repaired_once(filled):
    first = form(summary=[say("Large chunks blur the vector.", 1), say("The moon is made of cheese.", 1)], steps=[], details=[], quotes=[])
    second = form(summary=[say("Large chunks blur the vector.", 1)], steps=[], details=[], quotes=[])
    no = json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}, {"claim": 1, "supported": False, "reason": "nothing about the moon"}]})
    r, _ = filled("Why does chunk size matter?", first, second, query="chunk size", verdicts=[no, json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})])
    assert "moon" not in r["answer"] and r["checks"]["supported"] == r["checks"]["claims"] == 1
    assert "The moon is made of cheese. (nothing about the moon)" in [b for b in SEEN if b.get("response_format", {}).get("json_schema", {}).get("name") == "Answer"][1]["messages"][1]["content"]


def test_running_text_is_still_there_to_choose(filled, monkeypatch):
    monkeypatch.setattr(settings(), "answer_mode", "prose")
    r, events = filled("Why does chunk size matter?", query="chunk size", write=["Large chunks blur the vector [1]."])
    assert r["answer_blocks"] is None and r["answer"] == "Large chunks blur the vector [1]." and not [e for e in events if e["type"] == "blocks"]
    assert [s["n"] for s in r["sources"] if s["cited"]] == [1] and "format_compliance" not in r["checks"]["measured"]


def test_an_initial_does_not_end_a_statement():
    from bookhound.agent import split_claims
    assert [c["text"] for c in split_claims("The book was written by S. Vempala and R. Kannan [1]. It has twelve chapters [2].")] == ["The book was written by S. Vempala and R. Kannan.", "It has twelve chapters."]


def test_the_scorecard_counts_the_form(library):
    assert measures.SCORES["format_compliance"][0] == "write" and any(g[1] == "Format compliance" for g in measures.GOALS)
    assert Catalogue([]).names == {}
