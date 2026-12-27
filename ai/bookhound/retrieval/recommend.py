"""What to read next, in the usual stages: gather candidates, score them, diversify.

There is one reader here, so collaborative filtering has nothing to learn from: no other users to be similar to.
Candidates come from content, from reading sessions, from the reader's own questions and from their clicks. Every suggestion carries
its reason. The event log records impressions as well as opens, so a learned ranker can replace the weights later.
"""
from typing import TypedDict

import numpy as np
from langgraph.graph import END, START, StateGraph

from .. import db, tracing
from .search import DOCUMENT_COLUMNS, Scope
from .trending import trending

Candidate = tuple[dict, float, str]  # the document, a feature between 0 and 1, and the reason shown

# Hand-set and visible. Replace with a learned ranker once there are a few thousand impressions.
WEIGHTS = {"similar": 1.0, "session": 0.8, "answer": 0.9, "trending": 0.7, "explore": 0.35}
STRENGTH = {"open": 1.0, "read": 1.5, "highlight": 3.0, "cited": 0.5}
RELEVANCE = 0.7  # versus novelty, in the diversity step


def recent_interests(user: str, before=None, limit: int = 6) -> list[dict]:
    """Documents the reader engaged with, weighted by action and halved every 14 days."""
    return db.rows("""SELECT e.document_id AS id, d.title, sum((%(s)s::jsonb->>e.kind)::real *
               power(0.5, extract(epoch FROM coalesce(%(b)s::timestamptz, now()) - e.created_at) / 86400 / 14)) AS weight
        FROM events e JOIN documents d ON d.id=e.document_id
        WHERE e.user_id=%(u)s AND e.kind <> 'impression' AND (%(b)s::timestamptz IS NULL OR e.created_at < %(b)s)
        GROUP BY 1, 2 ORDER BY weight DESC LIMIT %(l)s""", {"s": db_json(STRENGTH), "b": before, "u": user, "l": limit})


def db_json(x):
    from psycopg.types.json import Jsonb
    return Jsonb(x)


def similar_documents(doc_id: int, scope: Scope, k: int = 8) -> list[dict]:
    where, params = scope.where()
    return db.rows(f"""SELECT {DOCUMENT_COLUMNS}, 1 - (d.front_embedding <=> s.front_embedding) AS similarity
        FROM documents d, documents s WHERE s.id=%(src)s AND d.id<>s.id AND s.front_embedding IS NOT NULL AND d.front_embedding IS NOT NULL AND {where}
        ORDER BY d.front_embedding <=> s.front_embedding LIMIT %(k)s""", params | {"src": doc_id, "k": k})


class Reading(TypedDict, total=False):
    user: str
    scope: Scope
    before: object
    k: int
    recent: list[dict]
    similar: list[Candidate]
    session: list[Candidate]
    answer: list[Candidate]
    trending: list[Candidate]
    explore: list[Candidate]
    pool: list[dict]
    picked: list[dict]


CUTOFF = "AND (%(b)s::timestamptz IS NULL OR e.created_at < %(b)s)"  # lets evals replay the past


def _params(s: Reading) -> tuple[str, dict]:
    where, params = s["scope"].where()
    return where, params | {"u": s["user"], "b": s["before"]}


def interests(s: Reading) -> dict:
    return {"recent": recent_interests(s["user"], s["before"])}


def by_content(s: Reading) -> dict:
    """Neighbours of each recent document, not of their average. The mean of two interests is neither of them."""
    top = max((i["weight"] for i in s["recent"]), default=1) or 1
    return {"similar": [(d, max(d.pop("similarity"), 0) * (i["weight"] / top) ** 0.5, f"Similar to {i['title']}")
                        for i in s["recent"] for d in similar_documents(i["id"], s["scope"], 12)]}


def by_session(s: Reading) -> dict:
    where, p = _params(s)
    found = db.rows(f"""WITH mine AS (SELECT e.document_id, date_trunc('day', e.created_at) AS day FROM events e
                           WHERE e.user_id=%(u)s AND e.kind IN ('open','read','highlight') {CUTOFF} GROUP BY 1, 2),
                         pairs AS (SELECT b.document_id AS id, count(*) AS n FROM mine a JOIN mine b ON a.day=b.day AND a.document_id<>b.document_id
                           WHERE a.document_id = ANY(%(ids)s) GROUP BY 1)
                         SELECT {DOCUMENT_COLUMNS}, pairs.n FROM pairs JOIN documents d ON d.id=pairs.id WHERE {where} ORDER BY n DESC LIMIT 20""",
                    p | {"ids": [i["id"] for i in s["recent"][:3]]})
    return {"session": [(r, 1 - 1 / (1 + r.pop("n")), "You read these on the same day") for r in found]}


def by_answers(s: Reading) -> dict:
    where, p = _params(s)
    found = db.rows(f"""SELECT {DOCUMENT_COLUMNS}, count(*) AS n FROM events e JOIN documents d ON d.id=e.document_id
                         WHERE e.user_id=%(u)s AND e.kind='cited' {CUTOFF} AND {where}
                         GROUP BY d.id ORDER BY n DESC LIMIT 20""", p)
    return {"answer": [(r, 1 - 1 / (1 + r.pop("n")), "Cited in an answer you asked for") for r in found]}


def by_clicks(s: Reading) -> dict:
    """What the click stream shows the reader keeps coming back to, and more on those subjects."""
    return {"trending": trending(s["user"], s["scope"], s["before"])}


def by_novelty(s: Reading) -> dict:
    """Something from the topics read least. Without it the list narrows to one subject."""
    where, p = _params(s)
    found = db.rows(f"""SELECT {DOCUMENT_COLUMNS} FROM documents d WHERE {where} AND d.stage <> 'failed' AND NOT d.topics && (
                           SELECT coalesce(array_agg(DISTINCT t), '{{}}') FROM events e JOIN documents x ON x.id=e.document_id, unnest(x.topics) t
                           WHERE e.user_id=%(u)s AND e.kind<>'impression' {CUTOFF})
                         ORDER BY md5(d.id::text || current_date::text) LIMIT 6""", p)
    return {"explore": [(r, 1.0, "Outside your recent reading") for r in found]}


def rank(s: Reading) -> dict:
    """Union of the candidates. Each generator contributes a feature between 0 and 1 and possibly the reason shown."""
    opened = {r["document_id"] for r in db.rows("""SELECT DISTINCT document_id FROM events WHERE user_id=%s AND kind IN ('open','read','highlight')
              AND (%s::timestamptz IS NULL OR created_at < %s)""", (s["user"], s["before"], s["before"]))}
    found: dict[int, dict] = {}
    for name in WEIGHTS:
        for d, value, reason in s[name]:
            if value <= 0 or d["id"] in opened:  # nothing in common is not a reason to suggest it
                continue
            c = found.setdefault(d["id"], {"doc": d, "features": {}, "reasons": {}})
            if value > c["features"].get(name, 0):
                c["features"][name], c["reasons"][name] = value, reason
    pool = []
    for c in found.values():
        parts = {n: WEIGHTS[n] * v for n, v in c["features"].items()}
        pool.append(c["doc"] | {"score": round(sum(parts.values()), 4), "reason": c["reasons"][max(parts, key=parts.get)], "features": c["features"]})
    return {"pool": sorted(pool, key=lambda d: -d["score"])[:60]}


def pick(s: Reading) -> dict:
    return {"picked": diversify(s["pool"], s["k"])}


GENERATORS = (by_content, by_session, by_answers, by_clicks, by_novelty)


def build():
    """interests -> five generators at the same time -> rank -> pick"""
    g = StateGraph(Reading)
    for node in (interests, *GENERATORS, rank, pick):
        g.add_node(node.__name__, tracing.step(node, "retriever" if node in GENERATORS else "span"))
    g.add_edge(START, "interests")
    for node in GENERATORS:
        g.add_edge("interests", node.__name__)
    g.add_edge([node.__name__ for node in GENERATORS], "rank")
    g.add_edge("rank", "pick")
    g.add_edge("pick", END)
    return g.compile()


GRAPH = build()


def recommend(user: str, k: int = 8, before=None) -> list[dict]:
    with tracing.trace("recommend", "chain", user=user, metadata={"k": k}) as t:
        picked = GRAPH.invoke({"user": user, "scope": Scope(user), "before": before, "k": k})["picked"]
        t.update(output=[{"document": d["id"], "score": d["score"], "features": d["features"]} for d in picked])
    return picked


def diversify(pool: list[dict], k: int) -> list[dict]:
    """Maximal marginal relevance over the document vectors."""
    vecs = {r["id"]: r["v"].to_numpy() for r in db.rows("SELECT id, front_embedding AS v FROM documents WHERE id=ANY(%s) AND front_embedding IS NOT NULL", ([d["id"] for d in pool],))}
    zero, picked = np.zeros(1024), []
    top = (pool[0]["score"] if pool else 0) or 1  # a tiny score rounds to zero
    while pool and len(picked) < k:
        def value(d):
            twin = max((float(vecs.get(d["id"], zero) @ vecs.get(p["id"], zero)) for p in picked), default=0)
            return RELEVANCE * d["score"] / top - (1 - RELEVANCE) * twin
        best = max(pool, key=value)
        pool.remove(best)
        picked.append(best)
    return picked
