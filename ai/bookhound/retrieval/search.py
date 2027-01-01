"""Hybrid retrieval: Postgres full text and pgvector, fused by rank, then optionally reranked.

Permissions and AI opt-out live in the SQL of every query, never in a filter applied to the results.
"""
import re
import time
from dataclasses import dataclass, field
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .. import db, record, tracing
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
    documents: tuple[int, ...] = ()  # only these, for example the books of one author

    def where(self) -> tuple[str, dict]:
        sql = ["d.collection IN (SELECT name FROM collections WHERE (members='{}' OR %(user)s = ANY(members))" + (" AND ai_enabled)" if self.for_ai else ")")]
        for value, clause in ((self.document_id, "d.id = %(document_id)s"), (self.doc_type, "d.doc_type = %(doc_type)s"),
                              (self.topic, "%(topic)s = ANY(d.topics)"), (self.year_from, "d.year >= %(year_from)s"), (self.documents, "d.id = ANY(%(documents)s)"),
                              (self.notebook_id, "d.id IN (SELECT n.document_id FROM notebook_documents n JOIN notebooks b ON b.id=n.notebook_id WHERE b.id = %(notebook_id)s AND b.user_id = %(user)s)")):
            if value:
                sql.append(clause)
        return " AND ".join(sql), {"user": self.user, "document_id": self.document_id, "doc_type": self.doc_type,
                                   "topic": self.topic, "year_from": self.year_from, "notebook_id": self.notebook_id, "documents": list(self.documents)}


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


# C++, C#, F#, Notepad++. The index drops the signs, which leaves the letter C, so these names are also compared with the text itself.
SIGNED = re.compile(r"(?<![\w+#])[A-Za-z][A-Za-z0-9]*(?:\+\+\d*|#)(?![\w+#])")


def signed(q: str) -> list[str]:
    """The names in a query that end in a sign, each once and in small letters."""
    return list(dict.fromkeys(m.lower() for m in SIGNED.findall(q)))


@dataclass
class Words:
    """What a query asks of the words in a text, as SQL. `test` decides, and `tsquery` ranks."""
    test: str
    tsquery: str
    params: dict
    names: tuple[str, ...] = ()  # for any word: one test for each name that ends in a sign


def matching(q: str, fts: str = "c.fts", text: str = "c.section || ' ' || c.text", any_word: bool = False) -> Words:
    """The one place that turns typed words into a condition. A query without a name such as C++ is left to Postgres."""
    names = signed(q)
    if not names:
        tq = "websearch_to_tsquery('english', %(q)s)"
        return Words(f"{fts} @@ {tq}", tq, {"q": _or_query(q) if any_word else normalise(q)})
    params, tests, queries = {}, [], []

    def value(v: str) -> str:
        params[f"w{len(params)}"] = v
        return f"%(w{len(params) - 1})s"

    def spelled(name: str) -> str:
        return f"({text}) ~* {value('(^|[^[:alnum:]])' + re.escape(name) + ('' if name.endswith('++') else '($|[^[:alnum:]+#])'))}"

    def one(rest: str, wanted: list[str], unwanted: list[str]) -> None:
        # Postgres reads C/C++ as one word, c/c, so that form is looked for as well.
        parts = [f"websearch_to_tsquery('english', {value(rest)})"] if re.search(r"\w", rest) else []
        for base in (re.match(r"\w+", n)[0] for n in wanted):
            parts.append(f"(plainto_tsquery('english', {value(base)}) || plainto_tsquery('english', {value('c/' + base)}))")
        if parts:
            queries.append(f"({' && '.join(parts)})")
            tests.append(" AND ".join([f"{fts} @@ {queries[-1]}", *(spelled(n) for n in wanted), *(f"NOT {spelled(n)}" for n in unwanted)]))

    if any_word:
        one(_or_query(SIGNED.sub(" ", q)), [], [])
        for name in names:
            one("", [name], [])
    else:
        for part in [q] if '"' in q else re.split(r"\s+OR\s+", q):
            unwanted = signed(" ".join(re.findall(r"(?:^|\s)-(\S+)", part)))
            part = re.sub(r"(^|\s)-(\S+)", lambda m: m[1] if SIGNED.search(m[2]) else m[0], part)
            wanted = signed(part)
            # Inside quotation marks the letter stays, because it holds its place in the phrase.
            rest = "".join(x if i % 2 else SIGNED.sub(" ", x) for i, x in enumerate(re.split(r'("[^"]*")', part)))
            one(normalise(rest), wanted, unwanted)
    if not queries:
        return Words("false", "''::tsquery", {})
    return Words("(" + " OR ".join(f"({t})" for t in tests) + ")", "(" + " || ".join(queries) + ")", params, tuple(f"({spelled(n)})" for n in names) if any_word else ())


def _keyword(q: str, scope: Scope, k: int) -> list[dict]:
    """All words first. If that finds too little, any word, and then a rare word counts for more than a common one."""
    where, params = scope.where()
    w = matching(q)
    hits = db.rows(f"""SELECT {PASSAGE_COLUMNS} FROM chunks c JOIN documents d ON d.id=c.document_id
              WHERE {w.test} AND {where} ORDER BY ts_rank_cd(c.fts, {w.tsquery}, 1) DESC, c.id LIMIT %(k)s""", params | w.params | {"k": k})
    if len(hits) < 10 and not is_exact(q):
        seen = {h["id"] for h in hits}
        hits += [h for h in _any_word(q, scope, k) if h["id"] not in seen]
    return hits[:k]


def _any_word(q: str, scope: Scope, k: int) -> list[dict]:
    """Passages with any of the words, scored as in BM25: how often a word is in the passage, times how rare the word is.

    Postgres has no such weight. Without it, a page that repeats "new" beats the only page on minReadySeconds. Rarity is counted among the passages
    found, which are the ones this reader may see, so a hidden document changes nothing. A word that no passage has tells nothing and is left out.
    Names such as C++ still come before all else. `share` is how much of the rarity in the query a passage holds, from 0 to 1, and `fuse` counts the passage by it."""
    where, params = scope.where()
    w = matching(q, any_word=True)
    words = db.one("SELECT tsvector_to_array(to_tsvector('english', %s)) AS l", (" ".join(re.findall(r"[^\W_]+", SIGNED.sub(" ", q))),))["l"]
    values = {f"t{i}": x for i, x in enumerate(words)}
    terms = {t: f"ts_rank(c.fts, quote_literal(%({t})s)::tsquery, 1)" for t in values} | {f"n{i}": f"{name}::int" for i, name in enumerate(w.names)}
    if not terms:
        return []  # nothing but words that are never indexed
    names = " + ".join(f"found.n{i}" for i in range(len(w.names))) or "0"
    often = ", ".join(f"{test} AS {t}" for t, test in terms.items())
    rare = ", ".join(f"CASE WHEN max({t}) > 0 THEN ln(1 + (count(*) FILTER (WHERE {t} = 0) + 0.5) / (count(*) FILTER (WHERE {t} > 0) + 0.5)) ELSE 0 END AS {t}" for t in terms)
    score = " + ".join(f"found.{t} * rare.{t}" for t in terms)
    share = f"coalesce(({' + '.join(f'(found.{t} > 0)::int * rare.{t}' for t in terms)}) / nullif({' + '.join(f'rare.{t}' for t in terms)}, 0), 1)"
    return db.rows(f"""WITH found AS MATERIALIZED (SELECT c.id, {often} FROM chunks c JOIN documents d ON d.id=c.document_id WHERE {w.test} AND {where}),
              rare AS (SELECT {rare} FROM found),
              best AS (SELECT found.id, {names} AS names, {score} AS score, ({share})::float AS share FROM found, rare ORDER BY names DESC, score DESC, found.id LIMIT %(k)s)
              SELECT {PASSAGE_COLUMNS}, best.share FROM best JOIN chunks c ON c.id=best.id JOIN documents d ON d.id=c.document_id ORDER BY names DESC, score DESC, c.id""",
                   params | w.params | values | {"k": k})


def _meaning(q: str, scope: Scope, k: int) -> list[dict]:
    where, params = scope.where()
    vec, start = models.embed([q], query=True)[0], time.perf_counter()
    with db.pool().connection() as c, c.transaction():
        c.execute(f"SET LOCAL hnsw.ef_search = {min(max(100, k), 1000)}")
        # Keep scanning past rows the filters remove, instead of returning a short list.
        c.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        hits = c.execute(f"""SELECT {PASSAGE_COLUMNS}, 1 - (c.embedding <=> %(v)s::halfvec) AS similarity FROM chunks c JOIN documents d ON d.id=c.document_id
              WHERE c.embedding IS NOT NULL AND {where} ORDER BY c.embedding <=> %(v)s::halfvec LIMIT %(k)s""", params | {"v": vec, "k": k}).fetchall()
    record.near(hits, int((time.perf_counter() - start) * 1000))
    return [h for h in hits if h.pop("similarity") >= settings().min_similarity]


def fuse(lists: dict[str, list[dict]]) -> list[tuple[float, dict, dict]]:
    """Reciprocal rank fusion. Ranks are comparable across retrievers, raw scores are not.
    A passage with only some of the words counts by its `share`. First by words is strong evidence when it has the rare ones, and none when it has "new"."""
    score, item, ranks = {}, {}, {}
    for name, hits in lists.items():
        for r, h in enumerate(hits, 1):
            score[h["id"]] = score.get(h["id"], 0) + h.get("share", 1) / (RRF_K + r)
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
    return {"found": [Passage(**{c: v for c, v in h.items() if c != "share"}, score=score, why=dict(r)) for score, h, r in fuse(lists)]}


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
    with tracing.trace("search", "retriever", user=scope.user, input=q, metadata={"k": k}) as t, record.search(q, scope, mode, k) as r:
        found = r.hits = GRAPH.invoke({"q": q, "scope": scope, "mode": mode, "k": k, "per_document": per_document, "depth": depth})["found"]
        t.update(output=[{"document": p.document_id, "page": p.page, "score": round(p.score, 4)} for p in found])
    return found


def _explain(q: str, passages: list[Passage]) -> None:
    """Which query words appear in the passage, using the same stemming as the index."""
    if not passages:
        return
    words = list(dict.fromkeys(w for w in re.findall(r"[^\W_]+", SIGNED.sub(" ", q)) if len(w) > 1))
    hits = db.rows("""SELECT c.id, array_agg(w) AS words FROM chunks c, unnest(%s::text[]) w
                      WHERE c.id = ANY(%s) AND numnode(plainto_tsquery('english', w)) > 0 AND c.fts @@ plainto_tsquery('english', w) GROUP BY c.id""",
                   (words, [p.id for p in passages]))
    found = {h["id"]: h["words"] for h in hits}
    names = signed(q)
    for p in passages:
        here = signed(f"{p.section} {p.text}") if names else []
        p.why["words"] = [n for n in names if n in here] + found.get(p.id, [])


DOCUMENT_COLUMNS = "d.id, d.title, d.doc_type, d.authors, d.year, d.topics, d.summary, d.page_count, d.collection"


def _plain(x: str) -> str:
    """SQL for a title without capitals and punctuation, so Self-Made Knots and self made knots are the same."""
    return f"trim(regexp_replace(lower({x}), '[^[:alnum:]+#]+', ' ', 'g'))"


def search_library(q: str, scope: Scope, k: int = 8) -> list[dict]:
    with record.search(q, scope, "hybrid", k, "documents") as r:
        r.hits = _documents(q, scope, k)
    return r.hits


def _documents(q: str, scope: Scope, k: int) -> list[dict]:
    """Finds documents by name, author or subject. This is what someone wants when they type half a title.
    `match` says how: by "name", which is the title or an author, by its "summary", or by "subject", which is likeness alone."""
    where, params = scope.where()
    params |= {"typed": q, "like": "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"}
    title, about = matching(q, "to_tsvector('english', d.title)", "d.title"), matching(q, "d.fts", "d.title || ' ' || coalesce(d.summary, '')")
    # 0 is the whole title, 1 is the title before its colon.
    place = f"""CASE WHEN {_plain('%(typed)s')} = '' THEN 2 WHEN {_plain('d.title')} = {_plain('%(typed)s')} THEN 0
                     WHEN {_plain("split_part(d.title, ':', 1)")} = {_plain('%(typed)s')} THEN 1 ELSE 2 END"""
    named = f"({place} < 2 OR d.title ILIKE %(like)s OR array_to_string(d.authors, ' ') ILIKE %(like)s OR {title.test})"
    lists = {"name": db.rows(f"""SELECT {DOCUMENT_COLUMNS}, {place} AS place FROM documents d WHERE {where} AND {named}
                 ORDER BY place, (d.title ILIKE %(like)s) DESC, ts_rank_cd(d.fts, {title.tsquery}) DESC, d.id LIMIT 30""", params | title.params),
             "summary": db.rows(f"""SELECT {DOCUMENT_COLUMNS}, 2 AS place FROM documents d WHERE {where} AND {about.test} AND NOT {named}
                 ORDER BY ts_rank_cd(d.fts, {about.tsquery}) DESC, d.id LIMIT 30""", params | about.params)}
    vec = models.embed([q], query=True)[0]
    lists["subject"] = db.rows(f"""SELECT {DOCUMENT_COLUMNS}, 2 AS place FROM documents d WHERE {where} AND d.front_embedding IS NOT NULL
        ORDER BY d.front_embedding <=> %(v)s::halfvec LIMIT 30""", params | {"v": vec})
    # A name match is a stronger intent signal than a summary or likeness, so it comes first, and the exact title before the others.
    place_of = {h["id"]: h["place"] for h in lists["name"]}
    fused = sorted(fuse(lists), key=lambda x: ("name" not in x[2], place_of.get(x[1]["id"], 2)))
    how = lambda r: next(m for m in ("name", "summary", "subject") if m in r)
    return [{c: v for c, v in h.items() if c != "place"} | {"match": how(r)} for _, h, r in fused][:k]


def describe_matches(q: str, document_ids: list[int], scope: Scope) -> dict[int, dict]:
    """The documents behind a list of passages, and how much more each one holds: passages with every word, and the chapters they are in.
    Only words can be counted. Every passage is somewhat close in meaning to every question, so a count of those would say nothing."""
    where, params = scope.where()
    words = matching(q)
    found = db.rows(f"""SELECT {DOCUMENT_COLUMNS}, d.stage, m.passages, m.chapters FROM documents d LEFT JOIN LATERAL (
          SELECT count(*)::int AS passages, count(DISTINCT nullif(split_part(c.section, ' > ', 1), ''))::int AS chapters
          FROM chunks c WHERE c.document_id=d.id AND {words.test}) m ON true
        WHERE d.id = ANY(%(ids)s) AND {where}""", params | words.params | {"ids": document_ids})
    return {d["id"]: d for d in found}


def read_pages(document_id: int, start: int, end: int, scope: Scope) -> list[dict]:
    where, params = scope.where()
    return db.rows(f"""SELECT p.document_id, d.title, d.doc_type, p.page_no AS page, p.text FROM pages p JOIN documents d ON d.id=p.document_id
        WHERE p.document_id=%(doc)s AND p.page_no BETWEEN %(a)s AND %(b)s AND {where} ORDER BY p.page_no""",
                   params | {"doc": document_id, "a": start, "b": min(end, start + 4)})
