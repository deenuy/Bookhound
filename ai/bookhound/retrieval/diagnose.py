"""Answers "why can't I find my document?" by walking one document through every stage search depends on.

Most complaints about search are not about ranking. Naming the first stage that failed sends each report to the
work that fixes it, and the counts by cause turn a pile of complaints into an ordered roadmap.

When the document did reach the index, `retrieval_trace` shows the numbers behind its position: which query terms it
contains and how rare they are, how close its best passage is in the embedding space, what rank fusion made of the
two, and where it would have been with either retriever alone. That last comparison is what locates the fault.
"""
import math
import re

from .. import db
from ..config import settings
from ..llm import models
from . import search
from .search import Scope, search_passages

PAGE = 12     # results on the first page
DEPTH = 200   # how far down to look

# cause: (what to tell the person, what fixes it)
CAUSES = {
    "not in the library": ("There is no document by that name that you can open.", "Check the name, or whether the file is in a folder Bookhound reads. If it exists but belongs to someone else, ask its owner for access."),
    "not processed": ("The document is known but has not finished processing.", "It becomes searchable when processing completes. Check the pipeline if it stays here."),
    "processing failed": ("The document was added, but its text could not be read.", "Fix the extraction error and process it again. Ranking changes will not help."),
    "no text": ("The document has no readable text.", "It is probably a scan or a picture. Turn on OCR for it."),
    "different words, AI off": ("The document does not use your words, and its collection does not allow matching by meaning.", "Search for words that appear in it, or let AI process this collection."),
    "different words": ("The document does not use your words, and its best passage is not close enough in meaning.", "A recall problem in both retrievers. Compare another embedding model, add context to passages, or expand the query with synonyms."),
    "buried by fusion": ("One retriever alone puts this document on the first page. Combining the two pushed it off.", "Fusion is at fault, not retrieval. Weight the retrievers by query type, or do not fuse for this kind of query."),
    "not a candidate": ("The document contains your words, but neither retriever ranked it high enough to be considered.", "A recall problem. A reranker can not help, because it never sees the document. Look at passage size, term weighting and candidate depth."),
    "ranked too low": ("Search considered the document but placed it below the first page.", "A precision problem. The document is within reach of a reranker. Add the query to the judgment list, then test reranking and features such as date or status."),
    "shown": ("The document is on the first page of results.", "It was found. If you did not notice it, the title or snippet may not make it recognisable."),
}


def _locate(name: str) -> dict | None:
    """Best match by title or file name, ignoring permissions. The caller decides what may be revealed."""
    like = "%" + re.sub(r"([%_\\])", r"\\\1", name.strip()) + "%"
    return db.one("""SELECT d.*, c.ai_enabled FROM documents d JOIN collections c ON c.name=d.collection
                     WHERE d.title ILIKE %(l)s OR d.path ILIKE %(l)s OR to_tsvector('english', d.title) @@ websearch_to_tsquery('english', %(n)s)
                     ORDER BY (d.title ILIKE %(l)s) DESC, length(d.title) LIMIT 1""", {"l": like, "n": name})


def diagnose(q: str, looking_for: str, user: str, record: bool = True) -> dict:
    steps, rank = [], None
    def step(name, ok, detail):
        steps.append({"name": name, "ok": ok, "detail": detail})
        return ok
    where, params = Scope(user).where()
    doc = _locate(looking_for)
    visible = doc and db.one(f"SELECT 1 AS x FROM documents d WHERE d.id=%(id)s AND {where}", params | {"id": doc["id"]})
    cause = _walk(q, user, doc if visible else None, step)
    reached = visible and cause not in ("not processed", "processing failed", "no text")
    trace = retrieval_trace(q, doc["id"], user) if reached else None
    if trace:
        rank = trace["positions"]["hybrid"]
    # A hidden document must look exactly like a missing one to the person asking. Only the stored cause differs.
    stored = "no permission" if doc and not visible else cause
    if record:
        db.rows("INSERT INTO search_reports (user_id, query, looking_for, document_id, cause, rank, fixed_at) VALUES (%s,%s,%s,%s,%s,%s, CASE WHEN %s='shown' THEN now() END)",
                (user, q, looking_for, doc["id"] if doc else None, stored, rank, cause))
    verdict, fix = CAUSES[cause]
    return {"cause": cause, "verdict": verdict, "fix": fix, "steps": steps, "trace": trace, "document_id": doc["id"] if visible else None}


def _position(q: str, user: str, doc_id: int, mode: str) -> int | None:
    """Where the document first appears, one entry per passage shown, exactly as the person sees the list."""
    hits = search_passages(q, Scope(user), k=DEPTH, mode=mode)
    return next((i for i, p in enumerate(hits, 1) if p.document_id == doc_id), None)


def retrieval_trace(q: str, doc_id: int, user: str) -> dict:
    """The evidence for one query and one document, retriever by retriever. Compares against every passage, so it is slower than a search."""
    where, params = Scope(user).where()
    p = params | {"q": q, "doc": doc_id}
    total = db.one(f"SELECT count(*) AS n FROM chunks c JOIN documents d ON d.id=c.document_id WHERE {where}", params)["n"]
    names = search.signed(q)
    words = names + list(dict.fromkeys(w.lower() for w in re.findall(r"[\w]+", search.normalise(search.SIGNED.sub(" ", q)))))
    terms = []
    for w in words:
        lexemes = [w] if w in names else db.one("SELECT tsvector_to_array(to_tsvector('english', %s)) AS l", (w,))["l"]
        if not lexemes:
            terms.append({"word": w, "lexemes": [], "passages": None, "idf": None, "in_document": None})  # a stop word, never searched
            continue
        found = search.matching(w) if w in names else search.Words("c.fts @@ plainto_tsquery('english', %(w)s)", "", {"w": w})
        r = db.one(f"""SELECT count(*) AS n, coalesce(bool_or(c.document_id=%(doc)s), false) AS here FROM chunks c JOIN documents d ON d.id=c.document_id
                       WHERE {where} AND {found.test}""", params | {"doc": doc_id} | found.params)
        terms.append({"word": w, "lexemes": lexemes, "passages": r["n"], "idf": round(math.log(1 + (total - r["n"] + 0.5) / (r["n"] + 0.5)), 2), "in_document": r["here"]})
    strict = db.one(f"SELECT count(*) AS n, coalesce(bool_or(c.document_id=%(doc)s), false) AS here FROM chunks c JOIN documents d ON d.id=c.document_id WHERE {where} AND {(every := search.matching(q)).test}", params | {"doc": doc_id} | every.params)
    keyword = search._keyword(q, Scope(user), search.CANDIDATES)
    k_rank, share = next(((i, h.get("share", 1.0)) for i, h in enumerate(keyword, 1) if h["document_id"] == doc_id), (None, 1.0))
    lexical = {"terms": terms, "all_words": strict["n"], "document_has_all": strict["here"], "any_word_used": strict["n"] < 10 and not search.is_exact(q), "rank": k_rank, "candidates": len(keyword)}

    semantic = None
    if db.one("SELECT 1 AS x FROM chunks WHERE document_id=%s AND embedding IS NOT NULL LIMIT 1", (doc_id,)):
        vec = models.embed([q], query=True)[0]
        with db.pool().connection() as c, c.transaction():
            c.execute("SET LOCAL enable_indexscan = off")  # exact distances, so the index is not a suspect
            rows = c.execute(f"""SELECT c.document_id, d.title, c.page_no AS page, 1 - (c.embedding <=> %(v)s::halfvec) AS cosine FROM chunks c JOIN documents d ON d.id=c.document_id
                                 WHERE c.embedding IS NOT NULL AND {where} ORDER BY c.embedding <=> %(v)s::halfvec""", p | {"v": vec}).fetchall()
        at = next(i for i, r in enumerate(rows) if r["document_id"] == doc_id)
        mean = sum(r["cosine"] for r in rows) / len(rows)
        spread = math.sqrt(sum((r["cosine"] - mean) ** 2 for r in rows) / len(rows)) or 1
        semantic = {"model": settings().embed_name, "cosine": round(rows[at]["cosine"], 3), "page": rows[at]["page"], "rank": at + 1, "best_cosine": round(rows[0]["cosine"], 3), "best_title": rows[0]["title"],
                    "z": round((rows[at]["cosine"] - mean) / spread, 2), "floor": settings().min_similarity, "candidate": at < search.CANDIDATES and rows[at]["cosine"] >= settings().min_similarity}

    positions = {m: _position(q, user, doc_id, m) for m in ("keyword", "meaning", "hybrid")}
    s_rank = semantic["rank"] if semantic and semantic["candidate"] else None
    part = lambda r, counts=1.0: round(counts / (search.RRF_K + r), 5) if r else 0.0
    fused = search_passages(q, Scope(user), k=PAGE)
    exact = search.is_exact(q)
    fusion = {"k": search.RRF_K, "keyword_share": round(share, 2), "from_keyword": part(k_rank, share), "from_meaning": 0.0 if exact else part(s_rank), "exact_syntax": exact,
              "score": round(part(k_rank, share) + (0.0 if exact else part(s_rank)), 5), "page_needs": round(fused[-1].score, 5) if len(fused) == PAGE and not settings().rerank_model else None}
    return {"passages": total, "lexical": lexical, "semantic": semantic, "fusion": fusion, "positions": positions, "page": PAGE,
            "in_reach_of_reranker": bool(positions["hybrid"] and positions["hybrid"] <= search.RERANK_DEPTH)}


def _walk(q: str, user: str, doc: dict | None, step) -> str:
    if not step("In the library", bool(doc), doc["title"] if doc else "Not found, or not open to you"):
        return "not in the library"
    if doc["stage"] == "failed":
        step("Processed", False, (doc["error"] or "Failed")[:200])
        return "processing failed"
    if not step("Processed", doc["stage"] == "ready", "Yes" if doc["stage"] == "ready" else f"Waiting, currently {doc['stage']}"):
        return "not processed"
    n = db.one("SELECT count(*) AS n FROM chunks WHERE document_id=%s", (doc["id"],))["n"]
    if not step("Has readable text", n > 0, f"{n} passage{'s' if n > 1 else ''}" if n else "No passages"):
        return "no text"
    step("AI allowed", None if doc["ai_enabled"] else False, "Yes, matching by meaning is on" if doc["ai_enabled"] else "No, only exact words can match")
    names = search.signed(q)
    words = list(dict.fromkeys(w for w in re.findall(r"[^\W_]+", search.SIGNED.sub(" ", q)) if len(w) > 1))
    hits = {r["w"] for r in db.rows("""SELECT w FROM unnest(%s::text[]) w WHERE numnode(plainto_tsquery('english', w)) > 0
              AND EXISTS (SELECT 1 FROM chunks c WHERE c.document_id=%s AND c.fts @@ plainto_tsquery('english', w))""", (words, doc["id"]))}
    for w in names:
        found = search.matching(w)
        if db.one(f"SELECT 1 AS x FROM chunks c WHERE c.document_id=%(doc)s AND {found.test} LIMIT 1", found.params | {"doc": doc["id"]}):
            hits.add(w)
    content = names + [r["w"] for r in db.rows("SELECT w FROM unnest(%s::text[]) w WHERE numnode(plainto_tsquery('english', w)) > 0", (words,))]
    missing = [w for w in content if w not in hits]
    step("Uses your words", not missing or None if hits else False, f"Has {', '.join(w for w in content if w in hits) or 'none of them'}" + (f". Does not have {', '.join(missing)}" if missing and hits else ""))
    at = {m: _position(q, user, doc["id"], m) for m in ("hybrid", "keyword", "meaning")}
    rank = at["hybrid"]
    step("On the first page", bool(rank and rank <= PAGE), f"Position {rank}" if rank else f"Not in the first {DEPTH} results")
    if rank and rank <= PAGE:
        return "shown"
    if any(r and r <= PAGE for r in (at["keyword"], at["meaning"])):
        return "buried by fusion"
    if rank:
        return "ranked too low"
    if not hits:
        return "different words" if doc["ai_enabled"] else "different words, AI off"
    return "not a candidate"
