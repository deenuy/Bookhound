"""Search quality over time: the scores by hand, the ranges, a test set that is made once and never remade, sets that are never joined, and what a stored run holds."""
import json
import math
import re

import numpy as np
import pytest

from bookhound import db, tracing
from bookhound.progress import index, measures, run
from bookhound.retrieval.search import Scope


def test_a_right_page_in_first_place_scores_one():
    got = measures.scores(["a", "b", "c"], {"a": 2, "c": 1})
    # gains 3, 0, 1 against the best possible order 3, 1
    assert got["ndcg@10"] == pytest.approx((3 + 1 / 2) / (3 + 1 / math.log2(3)))
    assert got["recall@10"] == 1 and got["mrr@10"] == 1


def test_a_right_page_in_second_place():
    got = measures.scores(["x", "a"], {"a": 1})
    assert got["ndcg@10"] == pytest.approx(1 / math.log2(3))
    assert got["mrr@10"] == 0.5 and got["recall@10"] == 1


def test_a_page_counts_once():
    assert measures.scores(["a", "a", "b"], {"b": 1}) == measures.scores(["a", "b"], {"b": 1})
    assert measures.scores(["a", "a", "b"], {"b": 1})["mrr@10"] == 0.5


def test_only_the_first_ten_pages_count():
    assert measures.scores([f"p{i}" for i in range(12)] + ["target"], {"target": 1}) == {"ndcg@10": 0.0, "recall@10": 0.0, "mrr@10": 0.0}


def test_a_page_in_a_range_is_worth_more_than_a_page_named_alone():
    got = measures.scores(["b", "a"], {"a": 2, "b": 1})
    # gains 1 then 3, against the best possible order 3 then 1
    assert got["ndcg@10"] == pytest.approx((1 + 3 / math.log2(3)) / (3 + 1 / math.log2(3)))


def test_the_range_of_a_mean_comes_from_books_and_repeats():
    x, books = np.array([0.2, 0.4, 0.6, 0.8]), ["1", "2", "3", "4"]
    got = measures.summarise(x, books)
    assert got["mean"] == 0.5 and got["low"] < 0.5 < got["high"]
    assert measures.summarise(x, books) == got, "the same draws every time"


def test_one_book_has_no_range():
    assert measures.summarise(np.array([0.3, 0.5]), ["1", "1"]) == {"mean": 0.4, "low": None, "high": None}
    assert measures.summarise(np.array([]), []) == {"mean": None, "low": None, "high": None}


def test_a_change_is_better_only_when_its_whole_range_is_above_zero():
    books = [str(i) for i in range(12)]
    old = np.full(12, 0.5)
    assert measures.change(old + 0.1, old, books) == {"difference": 0.1, "low": 0.1, "high": 0.1, "verdict": "better"}
    assert measures.change(old - 0.1, old, books)["verdict"] == "worse"
    assert measures.change(old, old, books)["verdict"] == "no clear difference"
    mixed = old + np.where(np.arange(12) % 2, 0.1, -0.1)
    assert measures.change(mixed, old, books)["verdict"] == "no clear difference"


def test_fewer_than_ten_books_get_no_verdict():
    assert measures.change(np.full(9, 0.6), np.full(9, 0.5), [str(i) for i in range(9)])["verdict"] == "too few books to judge"


def test_a_test_set_is_made_once_and_never_remade(tmp_path, monkeypatch):
    found = [("a" * 64, [(f"term {i}", {"5": 1}) for i in range(8)])]
    calls = []
    monkeypatch.setattr(run, "read_books", lambda scope: calls.append(1) or found)
    monkeypatch.setattr(run, "set_path", lambda: tmp_path / "progress.json")
    first = run.load_or_make(Scope("eval"))
    found[0] = ("b" * 64, [("another", {"9": 1})])  # the library changed under it
    second = run.load_or_make(Scope("eval"))
    assert second == first and len(calls) == 1


def test_a_set_file_changed_by_hand_is_refused(tmp_path):
    path = tmp_path / "progress.json"
    data = run.assemble([("a" * 64, [("alpha", {"3": 1}), ("beta", {"4": 2})])])
    path.write_text(json.dumps(data).replace("beta", "gamma"))
    with pytest.raises(RuntimeError, match="changed by hand"):
        run.read_set(path)


def test_two_sets_have_two_identities():
    one = run.assemble([("a" * 64, [("alpha", {"3": 1}), ("beta", {"4": 2})])])
    two = run.assemble([("a" * 64, [("alpha", {"3": 1})])])
    assert one["hash"] != two["hash"] and run.assemble([("a" * 64, [("alpha", {"3": 1}), ("beta", {"4": 2})])])["hash"] == one["hash"]


def test_the_halves_are_even_and_split_the_same_way_each_time():
    found = [(f"{i:064d}", [(f"term {j}", {str(j + 10): 1}) for j in range(15)]) for i in range(4)]
    one, two = run.assemble(found), run.assemble(found)
    halves = [q["half"] for q in one["questions"]]
    assert halves.count("held_out") == halves.count("development") == 30
    assert one == two and [q["n"] for q in one["questions"]] == list(range(1, 61))


def test_the_index_of_a_book_becomes_questions():
    outline, pages = index_book()
    truth = index.from_index(outline, pages)
    assert truth.offset == 4 and truth.sure == 1.0, "the shift between printed and real pages is found from the text"
    assert (truth.first, truth.last) == (5, 64), "neither the contents nor the index itself can be found"
    assert len(truth.questions) == 15 and truth.questions == index.from_index(outline, pages).questions, "the same choice every time"
    assert not any("problems" in q for q, _ in truth.questions), "an entry below another one has no meaning by itself"
    terms = sorted(p.rsplit(" ", 1)[0] for p in pages[65].splitlines() if p.endswith(tuple("0123456789")) and "problems" not in p)
    assert all(g == {str(terms.index(q) + 5): 1} for q, g in truth.questions)


def test_an_index_that_can_not_be_trusted_gives_nothing():
    outline, pages = index_book()
    assert index.from_index([], pages) is None
    assert index.from_index(outline, {p: ("other words" if p < 65 else t) for p, t in pages.items()}) is None


def test_page_numbers_of_an_index():
    assert index._pages("7, 12\u201314, 215-20") == {7: 1, 12: 2, 13: 2, 14: 2, 215: 2, 216: 2, 217: 2, 218: 2, 219: 2, 220: 2}
    assert index._lines("beam search 12,\n40\nINDEX 481\nB\nlong entry that\ngoes on 7") == ["beam search 12, 40", "long entry that goes on 7"]


def test_the_trace_of_a_search_can_be_silenced_and_is_back_afterwards():
    with tracing.silent():
        assert tracing._silent.get() is True
    assert tracing._silent.get() is False


def index_book(shift: int = 4) -> tuple[list[dict], dict[int, str]]:
    """A made-up book of 60 pages whose printed numbers are `shift` behind, with every term also mentioned on many other pages."""
    terms = [f"{a}{b} method" for a in ("alpha", "beta", "gamma", "delta", "epsilon") for b in ("ium", "ora", "ent", "ish", "une", "ack", "oid", "ule", "ern", "ost")]
    words = [t.split()[0] for t in sorted(terms)]
    pages = {p: "preface" for p in range(1, shift + 1)}
    for p in range(1, 61):
        pages[p + shift] = " ".join(w for i, w in enumerate(words) if (p + i) % 6 == 0 or p == i + 1) + " method"
    lines = "\n".join(f"{t} {i + 1}" for i, t in enumerate(sorted(terms)))
    pages[61 + shift] = "index\nA\n" + lines.replace("alphaium method 5", "alphaium method 5\nproblems with 30")
    return [{"title": "Index", "page": 61 + shift, "level": 0}], pages


@pytest.fixture
def sample_set(library, tmp_path, monkeypatch):
    """Each book of the sample library, with one long word of one of its pages as the question. The set is made in a folder of the test."""
    where, params = Scope("eval", for_ai=True).where()
    rows = db.rows(f"SELECT d.sha256, c.page_no, c.text FROM chunks c JOIN documents d ON d.id = c.document_id WHERE {where} ORDER BY d.id, c.page_no, c.seq LIMIT 3000", params)
    picked = {}
    for r in rows:
        word = max(re.findall(r"[a-z]{8,}", r["text"].lower()), key=len, default=None)
        if word and r["sha256"] not in picked:
            picked[r["sha256"]] = (word, r["page_no"])
    found = [(sha, [(word, {str(page): 1})]) for sha, (word, page) in picked.items()]
    assert len(found) >= 2, "the sample library has at least two books"
    monkeypatch.setattr(run, "read_books", lambda scope: found)
    monkeypatch.setattr(run, "set_path", lambda: tmp_path / "progress.json")
    return found


def _strings(x):
    """Every text value that is stored. Keys are names of settings, so they are left out."""
    if isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)
    elif isinstance(x, str):
        yield x


def test_a_stored_run_holds_codes_and_numbers_only(library, sample_set):
    r = run.run()
    row = db.one("SELECT suite, config, metrics, failures, cases FROM eval_runs WHERE id = %s", (r["id"],))
    assert row["suite"] == "progress" and row["failures"] == []
    assert all(set(c) == {"n", "book", "half", "v"} for c in row["cases"]), "a question is shown by its number"
    texts = list(_strings([row["config"], row["metrics"], row["cases"]]))
    titles = [t["title"] for t in db.rows("SELECT d.title FROM documents d WHERE d.sha256 = ANY(%s)", ([b for b, _ in sample_set],))]
    words = [term for _, terms in sample_set for term, _ in terms]
    assert not any(s == w or (len(w) >= 8 and w in s) for s in texts for w in words), "no term of the set is stored"
    assert not any(len(t) >= 8 and t.lower() in s.lower() for t in titles for s in texts), "no title is stored"


def test_a_second_run_of_the_same_set_is_compared_with_the_first(library, sample_set):
    first = run.run()
    second = run.run()
    oldest = first["config"]["run"]["comparable_with"]["first"] or first["id"]  # another test may have measured this set before
    assert second["config"]["run"]["comparable_with"] == {"first": oldest, "previous": first["id"]}
    paired = second["metrics"]["paired"]
    assert paired["first"]["held_out"]["hybrid"]["ndcg@10"]["verdict"] in {"too few books to judge", "better", "worse", "no clear difference"}
    assert first["metrics"]["held_out"]["hybrid"]["ndcg@10"]["mean"] == second["metrics"]["held_out"]["hybrid"]["ndcg@10"]["mean"], "the same questions give the same scores"


def test_a_missing_book_is_recorded_and_not_compared(library, sample_set, tmp_path, monkeypatch):
    run.run()
    monkeypatch.setattr(run, "read_books", lambda scope: sample_set + [("f" * 64, [("nothing here", {"2": 1})])])
    monkeypatch.setattr(run, "set_path", lambda: tmp_path / "with-missing.json")
    r = run.run()
    assert r["config"]["run"]["missing"] == 1 and r["config"]["run"]["comparable"] is False
    assert "paired" not in r["metrics"] and r["config"]["run"]["comparable_with"] == {"first": None, "previous": None}


def test_a_set_with_no_book_in_the_library_is_not_measured(library, sample_set, tmp_path, monkeypatch):
    monkeypatch.setattr(run, "read_books", lambda scope: [("f" * 64, [("nothing here", {"2": 1})])])
    monkeypatch.setattr(run, "set_path", lambda: tmp_path / "gone.json")
    with pytest.raises(RuntimeError, match="None of the books"):
        run.run()
