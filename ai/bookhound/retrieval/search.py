"""Hybrid retrieval: Postgres full text and pgvector, fused by rank, then optionally reranked.

Permissions and AI opt-out live in the SQL of every query, never in a filter applied to the results.
"""
import re
from dataclasses import dataclass, field
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .. import db, tracing
from ..config import settings
from ..llm import models

RRF_K = 60
CANDIDATES = 60
RERANK_DEPTH = 30


@dataclass
class Scope:
    """Who is asking and what they may see. `for_ai` also excludes collections that opted out of AI."""
    user: str
    for_ai: bool = False
    document_id: int | None = None
    doc_type: str | None = None
    topic: str | None = None
    year_from: int | None = None
    notebook_id: int | None = None

    def where(self) -> tuple[str, dict]:
        sql = ["d.collection IN (SELECT name FROM collections WHERE (members='{}' OR %(user)s = ANY(members))" + (" AND ai_enabled)" if self.for_ai else ")")]
        for value, clause in ((self.document_id, "d.id = %(document_id)s"), (self.doc_type, "d.doc_type = %(doc_type)s"),
                              (self.topic, "%(topic)s = ANY(d.topics)"), (self.year_from, "d.year >= %(year_from)s"),
                              (self.notebook_id, "d.id IN (SELECT n.document_id FROM notebook_documents n JOIN notebooks b ON b.id=n.notebook_id WHERE b.id = %(notebook_id)s AND b.user_id = %(user)s)")):
            if value:
                sql.append(clause)
        return " AND ".join(sql), {"user": self.user, "document_id": self.document_id, "doc_type": self.doc_type,
                                   "topic": self.topic, "year_from": self.year_from, "notebook_id": self.notebook_id}


@dataclass
class Passage:
    id: int
    document_id: int
    title: str
    doc_type: str
    page: int
    section: str
    text: str
    score: float = 0.0
    why: dict = field(default_factory=dict)  # keyword_rank, meaning_rank, words


PASSAGE_COLUMNS = "c.id, c.document_id, d.title, d.doc_type, c.page_no AS page, c.section, c.text"


def normalise(q: str) -> str:
    """The same treatment of dashes before digits as the index, so CV-2026-00417 and CV 2026 00417 are one query. A leading minus is left alone."""
    return re.sub(r"(?<=[A-Za-z0-9])-(?=[0-9])", " ", q)


def _or_query(q: str) -> str:
    return " OR ".join(re.findall(r"[^\W_]+", q))


def is_exact(q: str) -> bool:
    """Quotes, OR and a leading minus are instructions. Someone who types them wants exactly that and nothing similar."""
    return bool(re.search(r'"[^"]+"|\bOR\b|(?:^|\s)-\w', q))


def _keyword(q: str, scope: Scope, k: int) -> list[dict]:
    """All words first. If that finds too little, any word, ranked by how many match."""
    where, params = scope.where()
    sql = f"""SELECT {PASSAGE_COLUMNS} FROM chunks c JOIN documents d ON d.id=c.document_id, websearch_to_tsquery('english', %(q)s) tq
              WHERE c.fts @@ tq AND {where} ORDER BY ts_rank_cd(c.fts, tq, 1) DESC, c.id LIMIT %(k)s"""
    hits = db.rows(sql, params | {"q": normalise(q), "k": k})
    if len(hits) < 10 and not is_exact(q):
        seen = {h["id"] for h in hits}
        hits += [h for h in db.rows(sql, params | {"q": _or_query(q), "k": k}) if h["id"] not in seen]
    return hits[:k]


def _meaning(q: str, scope: Scope, k: int) -> list[dict]:
    where, params = scope.where()
    vec = models.embed([q], query=True)[0]
    with db.pool().connection() as c, c.transaction():
        c.execute(f"SET LOCAL hnsw.ef_search = {min(max(100, k), 1000)}")
        # Keep scanning past rows the filters remove, instead of returning a short list.
        c.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        hits = c.execute(f"""SELECT {PASSAGE_COLUMNS}, 1 - (c.embedding <=> %(v)s::halfvec) AS similarity FROM chunks c JOIN documents d ON d.id=c.document_id
              WHERE c.embedding IS NOT NULL AND {where} ORDER BY c.embedding <=> %(v)s::halfvec LIMIT %(k)s""", params | {"v": vec, "k": k}).fetchall()
    return [h for h in hits if h.pop("similarity") >= settings().min_similarity]


def fuse(lists: dict[str, list[dict]]) -> list[tuple[float, dict, dict]]:
    """Reciprocal rank fusion. Ranks are comparable across retrievers, raw scores are not."""
    score, item, ranks = {}, {}, {}
    for name, hits in lists.items():
        for r, h in enumerate(hits, 1):
            score[h["id"]] = score.get(h["id"], 0) + 1 / (RRF_K + r)
            item[h["id"]] = h
            ranks.setdefault(h["id"], {})[name] = r
    return sorted(((s, item[i], ranks[i]) for i, s in score.items()), key=lambda x: -x[0])


class Search(TypedDict, total=False):
    q: str
    scope: Scope
    mode: str
    k: int
    per_document: int
    depth: int
    keyword_rank: list[dict]
    meaning_rank: list[dict]
    found: list[Passage]


def by_words(s: Search) -> dict:
    return {"keyword_rank": _keyword(s["q"], s["scope"], s["depth"])}


def by_meaning(s: Search) -> dict:
    return {"meaning_rank": _meaning(s["q"], s["scope"], s["depth"])}


def combine(s: Search) -> dict:
    lists = {name: s[name] for name in ("keyword_rank", "meaning_rank") if name in s}
    return {"found": [Passage(**h, score=score, why=dict(r)) for score, h, r in fuse(lists)]}


def rerank(s: Search) -> dict:
    out = s["found"]
    if scores := models.rerank(s["q"], [f"{p.title}. {p.section}\n{p.text}" for p in out[:RERANK_DEPTH]]):
        for p, score in zip(out, scores):
            p.score = score
        out[:RERANK_DEPTH] = sorted(out[:RERANK_DEPTH], key=lambda p: -p.score)
    return {"found": out}


def explain(s: Search) -> dict:
    out = s["found"]
    if not s["scope"].document_id:  # one long book must not fill the page
        count, kept = {}, []
        for p in out:
            count[p.document_id] = count.get(p.document_id, 0) + 1
            if count[p.document_id] <= s["per_document"]:
                kept.append(p)
        out = kept
    out = out[:s["k"]]
    _explain(s["q"], out)
    return {"found": out}


def retrievers(s: Search) -> list[str]:
    return {"keyword": ["by_words"], "meaning": ["by_meaning"]}.get(s["mode"], ["by_words", "by_meaning"])


def after_combine(s: Search) -> str:
    return "rerank" if s["mode"] == "hybrid" and settings().rerank_model else "explain"


def build():
    """Both retrievers run at the same time.

        by_words   \\
                     combine -> (rerank) -> explain
        by_meaning /
    """
    g = StateGraph(Search)
    for node in (by_words, by_meaning, combine, rerank, explain):
        g.add_node(node.__name__, tracing.step(node, "retriever" if node in (by_words, by_meaning) else "span"))
    g.add_conditional_edges(START, retrievers, ["by_words", "by_meaning"])
    g.add_edge("by_words", "combine")
    g.add_edge("by_meaning", "combine")
    g.add_conditional_edges("combine", after_combine, ["rerank", "explain"])
    g.add_edge("rerank", "explain")
    g.add_edge("explain", END)
    return g.compile()


GRAPH = build()


def search_passages(q: str, scope: Scope, k: int = 10, mode: str = "hybrid", per_document: int = 3, depth: int = CANDIDATES) -> list[Passage]:
    """mode is hybrid, keyword or meaning. The last two exist for the ablation in evals and the switch in the UI."""
    if mode == "hybrid" and is_exact(q):
        mode = "keyword"
    with tracing.trace("search", "retriever", user=scope.user, input=q, metadata={"k": k}) as t:
        found = GRAPH.invoke({"q": q, "scope": scope, "mode": mode, "k": k, "per_document": per_document, "depth": depth})["found"]
        t.update(output=[{"document": p.document_id, "page": p.page, "score": round(p.score, 4)} for p in found])
    return found


def _explain(q: str, passages: list[Passage]) -> None:
    """Which query words appear in the passage, using the same stemming as the index."""
    if not passages:
        return
    words = list(dict.fromkeys(w for w in re.findall(r"[^\W_]+", q) if len(w) > 1))
    hits = db.rows("""SELECT c.id, array_agg(w) AS words FROM chunks c, unnest(%s::text[]) w
                      WHERE c.id = ANY(%s) AND numnode(plainto_tsquery('english', w)) > 0 AND c.fts @@ plainto_tsquery('english', w) GROUP BY c.id""",
                   (words, [p.id for p in passages]))
    found = {h["id"]: h["words"] for h in hits}
    for p in passages:
        p.why["words"] = found.get(p.id, [])


DOCUMENT_COLUMNS = "d.id, d.title, d.doc_type, d.authors, d.year, d.topics, d.summary, d.page_count, d.collection"


def search_library(q: str, scope: Scope, k: int = 8) -> list[dict]:
    """Finds documents by name, author or subject. This is what someone wants when they type half a title."""
    where, params = scope.where()
    lists = {"name": db.rows(f"""SELECT {DOCUMENT_COLUMNS} FROM documents d, websearch_to_tsquery('english', %(q)s) tq
        WHERE {where} AND (d.fts @@ tq OR d.title ILIKE %(like)s OR array_to_string(d.authors, ' ') ILIKE %(like)s)
        ORDER BY (d.title ILIKE %(like)s) DESC, ts_rank_cd(d.fts, tq) DESC, d.id LIMIT 30""", params | {"q": q, "like": "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"})}
    vec = models.embed([q], query=True)[0]
    lists["subject"] = db.rows(f"""SELECT {DOCUMENT_COLUMNS} FROM documents d WHERE {where} AND d.front_embedding IS NOT NULL
        ORDER BY d.front_embedding <=> %(v)s::halfvec LIMIT 30""", params | {"v": vec})
    # A name match is a stronger intent signal than subject similarity, so it comes first.
    fused = fuse(lists)
    return [h | {"match": "name" if "name" in r else "subject"} for _, h, r in sorted(fused, key=lambda x: "name" not in x[2])][:k]


def describe_matches(q: str, document_ids: list[int], scope: Scope) -> dict[int, dict]:
    """The documents behind a list of passages, and how much more each one holds: passages with every word, and the chapters they are in.
    Only words can be counted. Every passage is somewhat close in meaning to every question, so a count of those would say nothing."""
    where, params = scope.where()
    found = db.rows(f"""SELECT {DOCUMENT_COLUMNS}, d.stage, m.passages, m.chapters FROM documents d LEFT JOIN LATERAL (
          SELECT count(*)::int AS passages, count(DISTINCT nullif(split_part(c.section, ' > ', 1), ''))::int AS chapters
          FROM chunks c, websearch_to_tsquery('english', %(q)s) tq WHERE c.document_id=d.id AND c.fts @@ tq) m ON true
        WHERE d.id = ANY(%(ids)s) AND {where}""", params | {"q": normalise(q), "ids": document_ids})
    return {d["id"]: d for d in found}


def read_pages(document_id: int, start: int, end: int, scope: Scope) -> list[dict]:
    where, params = scope.where()
    return db.rows(f"""SELECT p.document_id, d.title, d.doc_type, p.page_no AS page, p.text FROM pages p JOIN documents d ON d.id=p.document_id
        WHERE p.document_id=%(doc)s AND p.page_no BETWEEN %(a)s AND %(b)s AND {where} ORDER BY p.page_no""",
                   params | {"doc": document_id, "a": start, "b": min(end, start + 4)})
