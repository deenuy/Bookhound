"""Search quality over time: the same books and the same questions in every run, measured the way readers search.

`bookhound eval progress` makes the test set once, from the indexes at the back of the books, and keeps it in DATA_DIR/evals/progress.json.
Every later run reads that file and never remakes it. A set that changes is a new line on the chart, not a continuation of the old one.
Each run is one row in eval_runs with the suite name "progress". The row holds codes and numbers only: no title, no term and no passage,
so the questions are shown by number. docs/EVALS-GUIDE.md has the method and its limits.
"""
import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
from psycopg.types.json import Jsonb

from .. import db, log, provenance, tracing
from ..config import settings
from ..llm import models
from ..retrieval.search import CANDIDATES, RRF_K, Scope, search_passages
from . import index, measures

USER = "eval"       # the same identity as the other evals, so the books are those every test sees
FORMAT = 1
BOOKS = 40          # the most books in a set
TERMS = 15          # the most index terms taken from one book
MIN_PAGES = 50      # a book with fewer pages that hold embedded passages is left out
MIN_TERMS = 5       # and so is a book with fewer usable terms
DEPTH = 30          # passages read per question. Duplicates of a page are removed, then the first ten pages count
HALVES = ("development", "held_out")
METHODS = ("keyword", "meaning", "hybrid")
ROOT = Path(__file__).resolve().parents[3]


def set_path() -> Path:
    return settings().data_dir.expanduser() / "evals" / "progress.json"


def set_hash(data: dict) -> str:
    """The identity of a set: its books and its questions, with their halves. Anything changed by hand gives another one."""
    return hashlib.sha256(json.dumps({k: v for k, v in data.items() if k != "hash"}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def assemble(found: list[tuple[str, list[tuple[str, dict[str, int]]]]]) -> dict:
    """The set from books, each a content hash and its terms with the right pages. The halves are chosen by hash, so the same set always splits the same way."""
    books, questions = [], []
    for n, (sha, terms) in enumerate(found, 1):
        books.append({"n": n, "sha256": sha})
        questions += [{"book": n, "term": term, "pages": pages, "sha256": sha} for term, pages in terms]
    order = sorted(range(len(questions)), key=lambda i: hashlib.sha256(f"{questions[i]['sha256']}\0{questions[i]['term']}".encode()).digest())
    half = {i: "held_out" if rank % 2 else "development" for rank, i in enumerate(order)}
    rows = [{"n": i + 1, "book": q["book"], "term": q["term"], "pages": q["pages"], "half": half[i]} for i, q in enumerate(questions)]
    data = {"format": FORMAT, "rule": {"books": BOOKS, "terms": TERMS, "unit": "page", "grades": {"named by the index": 1, "inside a range": 2}}, "books": books, "questions": rows}
    return data | {"hash": set_hash(data)}


def read_books(scope: Scope) -> list[tuple[str, list[tuple[str, dict[str, int]]]]]:
    """Books of the library with an index that can be read, in the order of their content hash. Only pages that hold passages can be right."""
    where, params = scope.where()
    found = db.rows(f"""SELECT d.id, d.sha256, d.outline FROM documents d WHERE d.stage = 'ready' AND {where}
                        AND EXISTS (SELECT 1 FROM jsonb_array_elements(d.outline) o WHERE o->>'title' ~* %(index)s) ORDER BY d.sha256""", params | {"index": index.INDEX})
    out = []
    for d in found:
        if len(out) == BOOKS:
            break
        pages = {r["page_no"]: r["text"] for r in db.rows("SELECT page_no, text FROM pages WHERE document_id=%s", (d["id"],))}
        if not (truth := index.from_index(d["outline"], pages, TERMS)):
            continue
        here = {str(r["page_no"]) for r in db.rows("SELECT page_no FROM chunks WHERE document_id=%s AND page_no BETWEEN %s AND %s AND embedding IS NOT NULL",
                                                   (d["id"], truth.first, truth.last))}
        terms = [(term, kept) for term, pages_ in truth.questions if (kept := {p: g for p, g in pages_.items() if p in here})]
        if len(here) >= MIN_PAGES and len(terms) >= MIN_TERMS:
            out.append((d["sha256"], terms))
    return out


def read_set(path: Path) -> dict:
    data = json.loads(path.read_text())
    if data.get("format") != FORMAT or data.get("hash") != set_hash(data):
        raise RuntimeError(f"{path} was changed by hand, or is from another format. Move it away to start a new test set, which is a new line on the chart.")
    return data


def load_or_make(scope: Scope) -> dict:
    """Reads the set that exists. It is made only when there is no file, and is never made again over one."""
    path = set_path()
    if path.exists():
        return read_set(path)
    made = assemble(read_books(scope))
    if not made["questions"]:
        raise RuntimeError("No book in the library has an index that can be read, so there is no test set yet.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as f:  # "x" never overwrites a file that appeared meanwhile
        json.dump(made, f, ensure_ascii=False, indent=1)
    return made


def passages_of(ids: list[int]) -> tuple[str, int]:
    """A fingerprint of the text of these books, in their content order. It changes when the text changes, and not when the layout does."""
    rows = db.rows("""SELECT d.sha256, md5(string_agg(c.text, chr(31) ORDER BY c.seq)) AS h, count(*)::int AS n FROM chunks c JOIN documents d ON d.id = c.document_id
                      WHERE c.document_id = ANY(%s) GROUP BY d.sha256 ORDER BY d.sha256""", (ids,))
    return hashlib.sha256("\n".join(f"{r['sha256']}:{r['h']}" for r in rows).encode()).hexdigest()[:16], sum(r["n"] for r in rows)


def commit() -> str:
    """The commit that runs, when the code is a git checkout. Empty when it is not known."""
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=2).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _values(rows: list[dict], half: str | None, method: str) -> tuple[dict[int, np.ndarray], list[str]]:
    """For each measure, the values of the questions of one half, and the book each one belongs to."""
    sel = [c for c in rows if half is None or c["half"] == half]
    return {i: np.array([c["v"][method][i] for c in sel]) for i in range(len(measures.MEASURES))}, [str(c["book"]) for c in sel]


def _block(rows: list[dict], half: str) -> dict:
    out = {}
    for method in METHODS:
        values, groups = _values(rows, half, method)
        out[method] = {name: measures.summarise(values[i], groups) for i, name in enumerate(measures.MEASURES)}
    return out


def _paired(now: list[dict], old: list[dict]) -> dict:
    """The change from an earlier run, question by question, for each half and method."""
    before = {c["n"]: c for c in old}
    if any(c["n"] not in before for c in now):
        return {"note": "The questions differ, so nothing is compared."}
    out = {}
    for half in HALVES:
        out[half] = {}
        same = [before[c["n"]] for c in now if c["half"] == half]
        for method in METHODS:
            new_values, groups = _values(now, half, method)
            old_values, _ = _values(same, None, method)
            out[half][method] = {name: measures.change(new_values[i], old_values[i], groups) for i, name in enumerate(measures.MEASURES)}
    return out


def run() -> dict:
    """One run of the test set. Returns the stored row without its questions."""
    scope = Scope(USER, for_ai=True)  # a collection that opted out of AI is not searched, so its books are missing
    data = load_or_make(scope)
    where, params = scope.where()
    present = {r["sha256"]: r["id"] for r in db.rows(f"SELECT d.id, d.sha256 FROM documents d WHERE d.stage = 'ready' AND {where}", params)}
    here = [b for b in data["books"] if b["sha256"] in present]
    missing = [b["n"] for b in data["books"] if b["sha256"] not in present]
    if not here:
        raise RuntimeError("None of the books of the test set is in the library, so nothing can be measured.")
    doc_of = {b["n"]: present[b["sha256"]] for b in here}
    book_of = {v: k for k, v in doc_of.items()}
    questions = [q for q in data["questions"] if q["book"] in doc_of]
    s = settings()
    passages, chunks = passages_of(list(doc_of.values()))
    scope_run = Scope(USER, for_ai=True, documents=tuple(doc_of.values()))

    cases = []
    with tracing.silent():  # the queries are words of the books, so no trace of them is kept
        for q in questions:
            grades = {f"{q['book']}:{p}": g for p, g in q["pages"].items()}
            v = {}
            for method in METHODS:
                hits = search_passages(q["term"], scope_run, k=DEPTH, mode=method)
                ranked = [f"{book_of[h.document_id]}:{h.page}" for h in hits]
                v[method] = [round(measures.scores(ranked, grades)[m], 4) for m in measures.MEASURES]
            cases.append({"n": q["n"], "book": q["book"], "half": q["half"], "v": v})

    metrics = {half: _block(cases, half) for half in HALVES}
    prior = db.rows("""SELECT id, cases FROM eval_runs WHERE suite = 'progress' AND config->'set'->>'hash' = %s AND (config->'run'->>'comparable')::boolean
                       ORDER BY id""", (data["hash"],)) if not missing else []
    comparable_with = {"first": prior[0]["id"] if prior else None, "previous": prior[-1]["id"] if prior else None}
    if prior:
        metrics["paired"] = {"first": _paired(cases, prior[0]["cases"]), "previous": _paired(cases, prior[-1]["cases"])}
    config = {
        "app": log.VERSION, "commit": commit(), "embedding": s.embed_name, "library": provenance.library(),
        "set": {"hash": data["hash"], "books": len(data["books"]), "questions": len(data["questions"]), "rule": data["rule"]},
        "run": {"books_present": len(here), "missing": len(missing), "missing_books": missing, "questions_run": len(questions), "comparable": not missing, "comparable_with": comparable_with},
        "search": {"k": measures.K, "depth": DEPTH, "per_document": 3, "candidates": CANDIDATES, "rrf_k": RRF_K, "min_similarity": s.min_similarity, "rerank_model": s.rerank_model},
        "passages": {"books": len(here), "chunks": chunks, "hash": passages},
        "halves": {half: sum(q["half"] == half for q in questions) for half in HALVES},
        "method": {"unit": "page", "resampled": "books", "draws": measures.DRAWS, "seed": measures.SEED, "enough_books": measures.ENOUGH_BOOKS, "offline": models.is_offline()},
    }
    row = db.one("INSERT INTO eval_runs (suite, config, metrics, failures, cases) VALUES ('progress', %s, %s, '[]', %s) RETURNING id",
                 (Jsonb(config), Jsonb(metrics), Jsonb(cases)))
    with tracing.trace("eval: progress", "evaluator", output={"run": row["id"], "held out, hybrid, ndcg@10": metrics["held_out"]["hybrid"]["ndcg@10"]["mean"]}):
        tracing.score("progress: held out, hybrid, ndcg@10", metrics["held_out"]["hybrid"]["ndcg@10"]["mean"])
    tracing.flush()
    return {"id": row["id"], "config": config, "metrics": metrics}
