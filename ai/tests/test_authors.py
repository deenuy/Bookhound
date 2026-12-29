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
    "What is a delta?", "What does Lantern recommend for updates?", "According to the book, what is a delta?",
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
    alone = [b["messages"][-1]["content"].split("\n")[0] for b in SEEN if "(one part of:" in json.dumps(b)]
    assert alone == ["Question: rank fusion (one part of: q)", "Question: the price of tea (one part of: q)"]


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


TITLES = Catalogue([{"id": 1, "title": "Rivers of Data: A Field Guide", "authors": ["Orla Penhallow", "Tam Quist"]}, {"id": 2, "title": "Rivers of Data MEAP V14", "authors": ["Orla Penhallow"]},
                    {"id": 3, "title": "Rivers of Data MEAP V15", "authors": ["Orla Penhallow"]}, {"id": 4, "title": "The Paper Moon Gardener", "authors": ["B. Stone"]}, {"id": 5, "title": "Kubernetes", "authors": ["A. Sample"]},
                    {"id": 6, "title": "Machine Learning", "authors": ["Rohan Velde"]}])


@pytest.mark.parametrize("question, documents", [
    ("According to Rivers of Data, how should I prune an apple tree?", [1, 2, 3]),  # all editions
    ("According to Rivers of Data MEAP V15, what is a delta?", [3]),
    ("What does Rivers of Data: A Field Guide say about deltas?", [1]),
    ("Use only The Paper Moon Gardener to explain the formula.", [4]),
    ("What is a delta in the book “Rivers of Data MEAP V14”?", [2]),
    ("Who grows quinces, according to Rivers of Data MEAP V14?", [2]),
    ("Summarise the paper Rivers of Data", [1, 2, 3]),
    ("summarize the book rivers of data", [1, 2, 3]),  # after "the book" the capitals do not matter
    ("Summarise Rivers of Data MEAP V15", [3]),
    ("Summarise The Paper Moon Gardener", [4]),  # "the paper" is a part of this title
    ("Summarize chapter 4 of Machine Learning", [6]),
    ("What is the book Machine Learning about?", [6]),
    ("What is “Machine Learning” about?", [6]),
    ("Give me an overview of Rivers of Data in five points", [1, 2, 3]),
])
def test_a_book_that_is_named_as_the_source_limits_the_search(question, documents):
    n = resolve(question, TITLES)
    assert (n.status, n.people, n.documents) == ("known", [], documents) and n.whose.startswith("called “")


@pytest.mark.parametrize("question", ["What is regularisation in Machine Learning?", "What does Kubernetes recommend for updates?", "How do rivers of data form?", "Explain machine learning with only simple words.",
                                      "Summarise Machine Learning", "Give me an overview of rivers of data", "Summarise what my books say about Kubernetes", "What is machine learning about?", "Summarise the paper on machine learning",
                                      "Compare Rivers of Data with other books"])
def test_a_title_that_is_also_a_subject_limits_nothing(question):
    assert resolve(question, TITLES) is None


def test_the_title_is_searched_for_when_nothing_else_is_asked():
    n = resolve("Summarise the paper Rivers of Data", TITLES)
    call = lambda q: nodes.ToolCall(tool="search_library", why="w", query=q)  # noqa: E731
    assert [c.query for c in nodes._inside([call("Rivers of Data"), call("Rivers of Data flood warnings")], n, n.question, ["The summary of the paper", "How deltas form"])] \
        == [n.titles[0], "flood warnings", "How deltas form"]


def test_an_author_and_a_book_together_are_both_kept():
    n = resolve("What does Orla Penhallow say in the book Rivers of Data MEAP V15?", TITLES)
    assert (n.people, n.documents) == (["Orla Penhallow"], [3])


def test_an_initial_fits_everyone_whose_name_starts_so():
    n = resolve("What does R. Velde say about change?", BOOKS)
    assert (n.status, n.people) == ("ask", ["Rohan Velde", "Rohat Velde"])
    n = resolve("What does O. Penhallow say about deltas?", BOOKS)
    assert (n.status, n.people, n.why) == ("known", ["Orla Penhallow"], "I read “O. Penhallow” as Orla Penhallow.")


def test_an_author_and_a_book_by_somebody_else_are_told_apart():
    n = resolve("According to Orla Penhallow, what does The Paper Moon Gardener say?", TITLES)
    assert n.documents == [1, 2, 3] and n.why == "“The Paper Moon Gardener” is not by Orla Penhallow, so I searched the books by Orla Penhallow."
    assert nodes.OWN.match(n.why)  # a line that code adds is not checked against a passage


def test_an_initial_is_a_name():
    assert resolve("What does A. Sample say about pods?", TITLES).people == ["A. Sample"] and resolve("What does a sample say about pods?", TITLES) is None


@pytest.mark.parametrize("question", ["Which titles are his?", "Who are her co-authors on that one?", "What else has she written?", "Show me their other books", "What is the author's advice?"])
def test_his_and_hers_are_the_author_of_this_conversation_only(question):
    assert resolve(question, BOOKS, ["What does Rohan Velde say about change?"]).people == ["Rohan Velde"]
    assert resolve(question, BOOKS) is None
    assert resolve(question, BOOKS, ["Show books by Rohat Velde", "What does Rohan Velde say about change?"]).people == ["Rohat Velde"]  # the newest choice


@pytest.mark.parametrize("text, wrong", [
    ("Penelope Quillfeather recommends pruning in winter [1].", True), ("Penelope Quillfeather does not recommend pruning [1].", True),
    ("The passage does not attribute this method to Penelope Quillfeather [1].", False), ("No book by Penelope Quillfeather is in the passages [1].", False),
])
def test_saying_that_somebody_is_not_a_source_credits_nobody(text, wrong):
    named = authors.Named("Penelope Quillfeather", "unknown", ["Penelope Quillfeather"])
    assert bool(nodes._credited_wrongly({"text": text, "refs": [1]}, {"named": named, "evidence": [{"title": "Quiet Machines", "authors": ["Rohan Velde"], "text": "Prune in winter."}]})) is wrong


@pytest.mark.parametrize("text, kept", [
    ("Rivers move [1].\n\nThese statements are not supported by their citations. Fix or remove them:\n- Rivers sing. (has no citation)", "Rivers move [1]."),
    ("Rivers move [1].\n\nThe draft contains unsupported statements. All are backed.\n\nThey bend [2].", "Rivers move [1].\n\nThey bend [2]."),
    ("These statements are not supported by their citations. Fix or remove them:\n- x", ""),
    ("The draft of air dries the clay [1]. A first draft is short [2].", "The draft of air dries the clay [1]. A first draft is short [2]."),
])
def test_what_the_writer_was_told_is_never_in_the_answer(text, kept):
    assert nodes._without_echo(text) == kept


@pytest.mark.parametrize("text, gap", [
    ("There is no information about the best recipe for sourdough bread in the provided passages.", True), ("However, the passages do not mention a price.", True),
    ("The passages do not mention a price, but it is ten dollars.", False), ("Rivers do not sing.", False), ("The book does not use a queue.", False), ("The passages describe three rivers.", False),
])
def test_only_a_plain_gap_needs_no_citation(text, gap):
    assert bool(nodes.GAP.match(text)) is gap


def test_the_checker_is_told_who_wrote_a_passage(library, monkeypatch):
    seen = []
    monkeypatch.setattr(nodes.models, "ask_json", lambda name, schema, system, user, **k: seen.append(user) or schema(verdicts=[]))
    nodes._check_with_llm([{"title": "River Law", "authors": ["Sol Orla"], "text": "Rivers move."}], [(0, {"text": "Sol Orla says that rivers move.", "refs": [1]})])
    assert "[1] River Law, by Sol Orla\nRivers move." in seen[0]

