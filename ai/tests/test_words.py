"""Names that end in a sign, and the order of documents found by name."""
import hashlib

import pytest

from bookhound import db
from bookhound.config import Settings, settings
from bookhound.retrieval.diagnose import retrieval_trace
from bookhound.retrieval.search import Scope, describe_matches, matching, search_library, search_passages, signed

ME = Scope("me")
SHELF = "Languages"
BOOKS = {  # title: (summary, passages)
    "Sailing Knots": ("Ropes for small boats.", ["Tie the bowline first.", "A knot for every sail."]),
    "Sailing Knots for Beginners: Sailing Knots Explained": ("Sailing knots, sailing knots and more sailing knots.", ["Sailing knots are easy."]),
    "Rope Work: A Manual": ("Splices and hitches.", ["Splice the rope."]),
    "Harbour Life": ("An essay that mentions sailing knots in passing.", ["The harbour wakes early."]),
    "Systems Programming": ("Compiled languages.", ["Vitamin C is an acid, and so is plan C.", "Templates in C++ are checked late.", "Written in C/C++ for speed.", "Delegates in C# hold a method.", "Templates for letters.", "The C++17 standard adds folds."]),
    "Machine Models with C++": ("Hands-on.", ["Compile it."]),
}


@pytest.fixture(scope="module")
def shelf(library):
    db.rows("INSERT INTO collections (name, ai_enabled) VALUES (%s, false), ('Closed languages', false) ON CONFLICT DO NOTHING", (SHELF,))
    db.rows("UPDATE collections SET members='{lawyer}' WHERE name='Closed languages'")
    ids = {}
    for title, (summary, passages) in [*BOOKS.items(), ("Secret C++ Notes", ("Hidden.", ["Private C++ text."]))]:
        where = "Closed languages" if title.startswith("Secret") else SHELF
        ids[title] = db.one("""INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, summary, stage) VALUES (%s,%s,%s,'.txt',1,0,%s,%s,'ready') RETURNING id""",
                            (hashlib.sha256(title.encode()).hexdigest(), f"/nowhere/{title}.txt", where, title, summary))["id"]
        for n, text in enumerate(passages):
            db.rows("INSERT INTO chunks (document_id, page_no, seq, text, tokens) VALUES (%s,1,%s,%s,5)", (ids[title], n, text))
    yield ids
    db.rows("DELETE FROM documents WHERE id = ANY(%s)", (list(ids.values()),))
    db.rows("DELETE FROM collections WHERE name IN (%s, 'Closed languages')", (SHELF,))


def texts(q, scope=ME, **kw):
    return [p.text for p in search_passages(q, scope, mode="keyword", per_document=20, **kw)]


@pytest.mark.parametrize("q, names", [("C++", ["c++"]), ("C# and F#", ["c#", "f#"]), ("(C++), c++", ["c++"]), ("C++17", ["c++17"]), ("C/C++", ["c++"]),
                                      ("Notepad++", ["notepad++"]), ("vitamin C", []), ("issue #12", []), ("a + b", []), ("#1 bestseller", []), ("1++", [])])
def test_a_name_that_ends_in_a_sign_is_seen(q, names):
    assert signed(q) == names


def test_other_queries_are_left_to_postgres():
    assert matching("rank -fusion").tsquery == "websearch_to_tsquery('english', %(q)s)"


def test_a_sign_is_part_of_the_name(shelf):
    plus = texts("C++")
    assert len(plus) == 3 and all("C++" in t for t in plus) and not any("Vitamin" in t for t in plus)
    assert texts("c#") == ["Delegates in C# hold a method."]
    assert texts("C++17") == ["The C++17 standard adds folds."]


def test_all_words_come_before_any_word(shelf):
    found = texts("C++ templates")
    assert found[0] == "Templates in C++ are checked late." and "Templates for letters." in found and not any("Vitamin" in t for t in found)


def test_exact_syntax_works_with_a_sign(shelf):
    assert texts('"templates in C++"') == ["Templates in C++ are checked late."]
    assert texts("templates -C++") == ["Templates for letters."]
    assert set(texts("C# OR vitamin")) == {"Delegates in C# hold a method.", "Vitamin C is an acid, and so is plan C."}


def test_counts_and_reasons_know_the_sign(shelf):
    book = shelf["Systems Programming"]
    assert describe_matches("C++", [book], ME)[book]["passages"] == 3
    assert search_passages("C#", ME, mode="keyword")[0].why["words"] == ["c#"]
    lexical = retrieval_trace("C++ templates", book, "me")["lexical"]
    assert lexical["terms"][0] == lexical["terms"][0] | {"word": "c++", "passages": 3, "in_document": True} and lexical["all_words"] == 1


def test_a_name_with_a_sign_never_opens_a_closed_collection(shelf):
    for q in ("C++", "private C++", '"private C++"', "C++ OR private"):
        assert not any("Private C++" in t for t in texts(q))
        assert not [d for d in search_library(q, ME, 50) if d["title"].startswith("Secret")]
    assert "Private C++ text." in texts("private C++", Scope("lawyer"))


def test_titles_know_the_sign(shelf):
    names = [d["title"] for d in search_library("C++", ME, 50) if d["match"] != "subject"]
    assert names == ["Machine Models with C++"]


@pytest.mark.parametrize("q, title", [("Sailing Knots", "Sailing Knots"), ("sailing   knots!", "Sailing Knots"), ("rope work", "Rope Work: A Manual"),
                                      ("Sailing Knots for Beginners", "Sailing Knots for Beginners: Sailing Knots Explained")])
def test_the_exact_title_comes_first(shelf, q, title):
    top = search_library(q, ME)[0]
    assert top["title"] == title and top["match"] == "name" and "place" not in top


def test_a_mention_in_a_summary_is_not_a_name(shelf):
    found = {d["title"]: (n, d["match"]) for n, d in enumerate(search_library("sailing knots", ME, 50))}
    assert found["Harbour Life"][1] == "summary"
    assert all(found["Harbour Life"][0] > n for n, how in found.values() if how == "name")


def test_the_floor_decides_what_is_near_enough(library, monkeypatch):
    assert Settings.model_fields["min_similarity"].default == 0.5
    monkeypatch.setattr(settings(), "min_similarity", 0.0)
    assert search_passages("reciprocal rank fusion", ME, mode="meaning")
    monkeypatch.setattr(settings(), "min_similarity", 1.01)
    assert search_passages("reciprocal rank fusion", ME, mode="meaning") == []
