"""Who a question asks about, what is searched then, and what is said when the evidence is thin. All names are invented."""
import json

import pytest

from bookhound import db
from bookhound.agent import NOT_FOUND, ask, authors, nodes
from bookhound.agent.authors import Catalogue, resolve
from bookhound.retrieval.search import Scope
from bookhound.tools import ToolCall

from test_models import REPLIES, SEEN, live, plan  # noqa: F401

BOOKS = Catalogue([
    {"id": 1, "title": "Rivers of Data: A Field Guide", "authors": ["Orla Penhallow", "Tam Quist"]},
    {"id": 2, "title": "Rivers of Data, Early Draft", "authors": ["Orla Penhallow"]},
    {"id": 3, "title": "Quiet Machines", "authors": ["Rohan Velde"]},
    {"id": 4, "title": "Loud Markets", "authors": ["Rohat Velde"]},
    {"id": 5, "title": "Clean Knots", "authors": ["Ivo T. Marrable"]},
    {"id": 6, "title": "Lantern in Practice", "authors": ["Bea Corrigan", "Lantern"], "publisher": "Harbour House"},
    {"id": 8, "title": "River Law", "authors": ["Sol Orla"]},
    {"id": 7, "title": "Letters", "authors": ["Mira Lantern", "Zoë Ångmar (Tern University)"]},
])


@pytest.mark.parametrize("question, people", [
    ("According to Orla Penhallow, how do rivers form?", ["Orla Penhallow"]),
    ("according to orla penhallow what is a delta?", ["Orla Penhallow"]),
    ("What does Orla Penhallow say about deltas?", ["Orla Penhallow"]),
    ("How are deltas explained by Orla Penhallow?", ["Orla Penhallow"]),
    ("What is Orla Penhallow's advice on deltas?", ["Orla Penhallow"]),
    ("Orla Penhallow argues that rivers move. Why?", ["Orla Penhallow"]),
    ("What do Orla Penhallow and Rohan Velde say about change?", ["Orla Penhallow", "Rohan Velde"]),
    ("According to Zoe Angmar, what is a tern?", ["Zoë Ångmar (Tern University)"]),  # accents are not a slip
    ("According to Rohan Velde, what is a machine?", ["Rohan Velde"]),  # the same name wins over the one that looks like it
])
def test_a_name_as_the_catalogue_writes_it(question, people):
    n = resolve(question, BOOKS)
    assert (n.status, n.people, n.why) == ("known", people, "")


@pytest.mark.parametrize("question, person", [
    ("According to Orla Penhalow, what is a delta?", "Orla Penhallow"),
    ("According to Orla Pehnallow, what is a delta?", "Orla Penhallow"),
    ("What does Ivo Marrable say about knots?", "Ivo T. Marrable"),
    ("What does Penhallow say about deltas?", "Orla Penhallow"),
    ("what does penhallow say about deltas", "Orla Penhallow"),
    ("What does Penhallow's book say about deltas?", "Orla Penhallow"),
])
def test_one_clear_reading_is_used_and_told(question, person):
    n = resolve(question, BOOKS)
    assert (n.status, n.people) == ("known", [person]) and n.why.startswith("I read “") and person in n.why and person in n.question


def test_a_name_that_two_patterns_find_is_read_once():
    n = resolve("What does Penhallow's book say about deltas?", BOOKS)
    assert n.why == "I read “Penhallow” as Orla Penhallow." and n.question == "What does Orla Penhallow's book say about deltas?"


def test_several_people_are_asked_about_and_never_joined():
    for question in ("According to Roham Velde, what is a machine?", "What does Velde say about change?"):
        n = resolve(question, BOOKS)
        assert n.status == "ask" and [c["name"] for c in n.choices] == ["Rohan Velde", "Rohat Velde", "Search both authors"]
        assert [b["title"] for b in n.choices[0]["books"]] == ["Quiet Machines"]
        assert resolve(n.choices[0]["question"], BOOKS).documents == [3]  # a choice is a question that needs no more asking
        assert resolve(n.choices[2]["question"], BOOKS).documents == [3, 4]


def test_a_title_or_the_conversation_settles_who_is_meant():
    assert resolve("What does Velde say about loud markets?", BOOKS).status == "ask"  # a subject, not a title
    n = resolve("What does Velde say about change in Loud Markets?", BOOKS)
    assert n.people == ["Rohat Velde"] and "named one of their books" in n.why
    earlier = ["And why is that?", "What does Rohan Velde say about change?", "What does Rohat Velde say about change?"]
    n = resolve("What does Velde say about noise?", BOOKS, earlier)
    assert n.people == ["Rohan Velde"] and "earlier in this conversation" in n.why  # the newest one counts
    assert resolve("What does he say about noise?", BOOKS, earlier).people == ["Rohan Velde"]


def test_half_a_name_with_a_slip_is_only_a_suggestion():
    n = resolve("According to Penhalow, what is a delta?", BOOKS)
    assert n.status == "ask" and not n.close and [c["name"] for c in n.choices] == ["Orla Penhallow"]


def test_a_person_without_a_book_is_reported():
    n = resolve("According to Penelope Quillfeather, what is a delta?", BOOKS)
    assert (n.status, n.asked, n.documents) == ("unknown", "Penelope Quillfeather", [])
    assert resolve("What do Orla Fennimore and Kit Sandoval say about change?", BOOKS).people == ["Orla Fennimore", "Kit Sandoval"]  # not the author called Sol Orla
    n = resolve("What do Rohan Velde and Kit Sandoval say about change?", BOOKS)
    assert (n.status, n.documents, n.why) == ("known", [3], "I found no book by “Kit Sandoval”.")


@pytest.mark.parametrize("question", [
    "What is a delta?", "What does Lantern recommend for updates?", "According to the book, what is a delta?", "According to Quiet Machines, what is a delta?",
    "What does this chapter say about deltas?", "How did Orla Penhallow influence geography?", "Does Harbour say anything?", "According to Rivers Are All You Need, what is a delta?", "What does Ohm's law say?", "",
])
def test_questions_that_name_nobody_as_a_source(question):
    assert resolve(question, BOOKS) is None


def test_search_words_lose_the_name_and_keep_the_topic():
    n = resolve("According to Orla Penhalow, what is a delta?", BOOKS)
    assert authors.topic('author:Penhalow Orla OR title:"Penhallow" AND subject:"river delta"', n) == "river delta"
    assert authors.topic("Orla Penhallow's view of river-mouth deltas in C++", n) == "view of river-mouth deltas in C++"


def test_a_search_without_words_is_refused():
    with pytest.raises(ValueError, match="needs search words"):
        ToolCall(tool="search_passages", why="x", query="  ")
    assert ToolCall(tool="read_pages", why="x", query="", document_id=1)
    assert "query" in ToolCall.model_json_schema()["required"]  # the schema is what a model has to fill in


GOOD = json.dumps({"verdicts": [{"claim": 0, "supported": True, "reason": ""}]})


@pytest.fixture
def named(live):  # noqa: F811
    """One of the sample books gets an invented author, and is given back after."""
    d = db.one("SELECT c.document_id AS id, d.authors FROM chunks c JOIN documents d ON d.id=c.document_id WHERE c.text ILIKE '%%reciprocal rank fusion%%' ORDER BY c.id LIMIT 1")
    db.rows("UPDATE documents SET authors='{Orla Penhallow,Tam Quist}' WHERE id=%s", (d["id"],))
    yield d["id"]
    db.rows("UPDATE documents SET authors=%s WHERE id=%s", (d["authors"], d["id"]))


def test_only_the_books_of_the_author_are_searched(named):
    REPLIES.update(Plan=[plan("Orla Penhalow reciprocal rank fusion", simple=True).replace('"q"', '"How does fusion work?"')], write=["Fusion uses ranks because raw scores differ [1]."], Verdicts=[GOOD])
    r = ask("According to Orla Penhalow, how does reciprocal rank fusion work?", Scope("me"))
    assert {s["document_id"] for s in r["sources"]} == {named} and r["answer"].startswith("I read “Orla Penhalow” as Orla Penhallow.")
    assert r["checks"]["claims"] == 1 and next(s for s in r["steps"] if s["name"] == "act")["query"] == "reciprocal rank fusion"
    assert ", by Orla Penhallow, Tam Quist, page" in SEEN[-2]["messages"][-1]["content"]  # the writer is told whose words these are


def test_parts_are_answered_alone_when_the_whole_is_refused(named):
    REPLIES.update(Plan=[plan("rank fusion", "the price of tea")], Reflection=[json.dumps({"missing": ["the price of tea"], "calls": []})],
                   write=["The passages do not contain information about tea.", "Fusion uses ranks because raw scores differ [1].", "NOT_FOUND"], Verdicts=[GOOD])
    r = ask("According to Orla Penhallow, how does fusion work, and what does tea cost?", Scope("me"))
    assert r["answer"] == "Fusion uses ranks because raw scores differ [1].\n\nThe passages I read do not cover this part: the price of tea."
    assert r["checks"]["answered"] and r["checks"]["claims"] == 1  # the line about the gap is not a claim


def test_a_refusal_says_what_was_searched(named):
    REPLIES.update(Plan=[plan("reciprocal rank fusion", simple=True)] * 2 + [plan("zebra", simple=True)], write=["NOT_FOUND"] * 2, Reflection=[json.dumps({"missing": [], "calls": []})])
    a = ask("According to Orla Penhallow, what does reciprocal tea fusion cost?", Scope("me"))["answer"]
    assert a.startswith(NOT_FOUND) and "from 1 book by Orla Penhallow" in a
    a = ask("According to Penelope Quillfeather, what does reciprocal rank fusion cost?", Scope("me"))["answer"]
    assert a.startswith(NOT_FOUND) and "I found no book by “Penelope Quillfeather”" in a
    a = ask("According to Orla Penhallow, what is a zebra?", Scope("me"))["answer"]
    assert a == f"{NOT_FOUND} The search found no passage in the books by Orla Penhallow."


def test_words_are_not_credited_to_someone_else(named):
    wrong = "Penelope Quillfeather explains that fusion uses ranks [1]."
    REPLIES.update(Plan=[plan("reciprocal rank fusion", simple=True)], write=[wrong, "Fusion uses ranks because raw scores differ [1]."], Verdicts=[GOOD])
    r = ask("According to Penelope Quillfeather, how does rank fusion work?", Scope("me"))
    assert "Quillfeather explains" not in r["answer"] and "I found no book by “Penelope Quillfeather”" in r["answer"] and r["checks"]["supported"] == 1


def test_the_reader_is_asked_and_the_choice_holds_for_the_conversation(live):  # noqa: F811
    ids = [d["id"] for d in db.rows("SELECT id FROM documents WHERE collection<>'Client matters' ORDER BY id LIMIT 2")]
    was = {d["id"]: d["authors"] for d in db.rows("SELECT id, authors FROM documents WHERE id=ANY(%s)", (ids,))}
    for i, name in zip(ids, ("Rohan Velde", "Rohat Velde")):
        db.rows("UPDATE documents SET authors=%s WHERE id=%s", ([name], i))
    try:
        first = ask("What does Velde say about search?", Scope("me"))
        assert not SEEN and first["checks"]["asked_back"] and not first["checks"]["answered"]  # no model was needed
        choices = first["steps"][-1]["choices"]
        assert [c["name"] for c in choices] == ["Rohan Velde", "Rohat Velde", "Search both authors"]
        REPLIES.update(Plan=[plan("search", simple=True)] * 2, write=["NOT_FOUND"] * 2)
        ask(choices[1]["question"], Scope("me"), thread_id=first["id"])
        later = ask("What does Velde say about search again?", Scope("me"), thread_id=first["id"])
        assert "Rohat Velde, as earlier in this conversation" in later["steps"][0]["text"]
        assert ask("What does Velde say about search?", Scope("me"))["checks"].get("asked_back")  # another conversation starts anew
    finally:
        for i, a in was.items():
            db.rows("UPDATE documents SET authors=%s WHERE id=%s", (a, i))


def test_an_author_in_a_closed_collection_is_never_offered(library):
    d = db.one("SELECT id, authors FROM documents WHERE collection='Client matters' LIMIT 1")
    db.rows("UPDATE documents SET authors='{Sable Underhill}' WHERE id=%s", (d["id"],))
    try:
        assert ("sable", "underhill") not in authors.catalogue(Scope("me")).names
        assert ("sable", "underhill") in authors.catalogue(Scope("lawyer")).names
        assert ("sable", "underhill") not in authors.catalogue(Scope("lawyer", for_ai=True)).names
    finally:
        db.rows("UPDATE documents SET authors=%s WHERE id=%s", (d["authors"], d["id"]))


def test_a_second_try_looks_another_way(library):
    from bookhound.agent.state import Reflection
    again = ToolCall(tool="search_passages", why="again", query="rank fusion method")
    s = {"tried": ["rank fusion method"], "question": "q", "named": None}
    assert [(c.tool, c.query) for c in nodes._another_way(Reflection(missing=["fusion"], calls=[again]), s)] == [("search_library", "fusion")]
    s["named"] = resolve("According to Orla Penhallow, what is a delta?", BOOKS)
    assert nodes._another_way(Reflection(missing=["fusion"], calls=[again]), s) == []


@pytest.mark.parametrize("text, refuses", [
    ("NOT_FOUND", True), ("The provided passages do not contain information about tea.", True), ("The passages do not mention tea.", True), ("Based on the text, the passages do not say.", True),
    ("BM25 does not use the order of words [1].", False), ("A document that does not hold the word gets no score [1].", False), ("Fusion uses ranks [1]. The passages do not cover tea.", False),
])
def test_what_counts_as_a_refusal(text, refuses):
    assert nodes._refuses(text) is refuses
