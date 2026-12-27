"""What each remedy does to the target's position in the cases from legal_cases.py. Run after they are processed."""
import re

import numpy as np

from legal_cases import CASES, documents

from bookhound import db
from bookhound.llm import models
from bookhound.retrieval import search
from bookhound.retrieval.search import Scope

ME, DEPTH = Scope("eval"), 200


def first(ids: list[int], target: int) -> int | None:
    return ids.index(target) + 1 if target in ids else None


def target(name: str) -> int:
    return db.one("SELECT id FROM documents WHERE title=%s", (name,))["id"]


def fused(q: str, tid: int, w: float = 1.0, k: int = 60) -> int | None:
    """Weighted reciprocal rank fusion, w on the keyword list."""
    score: dict[int, float] = {}
    for weight, hits in ((w, search._keyword(q, ME, 60)), (1.0, search._meaning(q, ME, 60))):
        for r, h in enumerate(hits, 1):
            score[h["document_id"]] = max(score.get(h["document_id"], 0), 0) + weight / (k + r)
    return first(sorted(score, key=lambda i: -score[i]), tid)


def convex(q: str, tid: int, a: float) -> int | None:
    """a * normalised keyword score + (1 - a) * normalised cosine, over the union of candidates."""
    vec = models.embed([q], query=True)[0]
    rows = db.rows("""SELECT c.document_id AS d, max(ts_rank_cd(c.fts, websearch_to_tsquery('english', %s), 1)) AS k, max(1 - (c.embedding <=> %s::halfvec)) AS s
                      FROM chunks c GROUP BY 1""", (search._or_query(q), vec))
    k, s = np.array([r["k"] for r in rows]), np.array([r["s"] for r in rows])
    unit = lambda x: (x - x.min()) / ((x.max() - x.min()) or 1)
    total = a * unit(k) + (1 - a) * unit(s)
    return first([rows[i]["d"] for i in np.argsort(-total, kind="stable")], tid)


def bm25(q: str, tid: int, k1: float = 1.2, b: float = 0.75) -> tuple[int | None, list[int]]:
    """Standard BM25 over the same lexemes Postgres indexed, to separate the effect of term rarity from everything else."""
    docs = {r["d"]: r["l"] for r in db.rows("SELECT document_id AS d, array_agg(x.lexeme || ' ' || coalesce(array_length(x.positions, 1), 1)) AS l FROM chunks c, unnest(c.fts) x GROUP BY 1")}
    tf = {d: {w.rsplit(" ", 1)[0]: int(w.rsplit(" ", 1)[1]) for w in ws} for d, ws in docs.items()}
    size = {d: sum(t.values()) for d, t in tf.items()}
    mean, n, score = sum(size.values()) / len(size), len(tf), dict.fromkeys(tf, 0.0)
    for w in db.one("SELECT tsvector_to_array(to_tsvector('english', %s)) AS l", (search.normalise(q),))["l"]:
        df = sum(w in t for t in tf.values())
        idf = np.log(1 + (n - df + 0.5) / (df + 0.5))
        for d, t in tf.items():
            f = t.get(w, 0)
            score[d] += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * size[d] / mean))
    order = [d for d in sorted(score, key=lambda i: -score[i]) if score[d] > 0]
    return first(order, tid), order[:60]


def bm25_fused(q: str, tid: int) -> int | None:
    lists = (bm25(q, tid)[1], list(dict.fromkeys(h["document_id"] for h in search._meaning(q, ME, 60))))
    score: dict[int, float] = {}
    for hits in lists:
        for r, d in enumerate(hits, 1):
            score[d] = score.get(d, 0) + 1 / (60 + r)
    return first(sorted(score, key=lambda i: -score[i]), tid)


if __name__ == "__main__":
    for kind, q, name in CASES:
        print(f"{kind:<11} BM25 alone", bm25(q, target(name))[0], "| ts_rank_cd over any word", convex(q, target(name), 1.0), "| BM25 fused with meaning, k=60", bm25_fused(q, target(name)))
    by = {c[0]: c for c in CASES}
    _, q, name = by["vocabulary"]
    t = target(name)
    print("vocabulary  as typed", fused(q, t), "| expanded:", fused("slip and fall OR premises OR liability OR stairway OR footing", t), "| expansion, keyword only:", first([h["document_id"] for h in search._keyword("premises OR liability OR stairway OR footing", ME, 60)], t))
    _, q, name = by["fusion"]
    t = target(name)
    print("fusion      RRF keyword weight", {w: fused(q, t, w) for w in (0.5, 1, 2, 3, 5)}, "| RRF k", {k: fused(q, t, 1, k) for k in (1, 10, 60)}, "| convex", {a: convex(q, t, a) for a in (0.0, 0.3, 0.5, 0.7, 1.0)})
    _, q, name = by["buried"]
    text = documents()["Contracts/" + name]
    qv = models.embed([q], query=True)[0]
    sents = re.split(r"(?<=[.])\s+", text)
    clause = next(i for i, x in enumerate(sents) if "unauthorised" in x)
    others = np.array([r["e"].to_numpy() for r in db.rows("SELECT embedding AS e FROM chunks c WHERE document_id<>%s", (target(name),))])
    for size in (1, 3, 7, 15, len(sents)):
        lo = max(0, clause - size // 2)
        c = float(models.embed([f"{name}\n\n\n{' '.join(sents[lo:lo + size])}"])[0] @ qv)
        words = len(" ".join(sents[lo:lo + size]).split())
        print(f"buried      passage of {size:>2} sentences, {words:>4} words: cosine {c:.3f}, semantic rank {1 + int((others @ qv > c).sum())}")
    for q in ("CV-2026-00417", "CV 2026 00417", "2026-00417", "00417"):
        r = [p.document_id for p in search.search_passages(q, ME, k=DEPTH)]
        print("identifier ", repr(q), db.one("SELECT websearch_to_tsquery('english', %s)::text AS t", (search.normalise(q) if hasattr(search, "normalise") else q,))["t"], "position", first(r, target(by["identifier"][2])))
