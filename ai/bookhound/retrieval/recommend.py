"""What to read next, in the usual stages: gather candidates, score them, diversify.

There is one reader here, so collaborative filtering has nothing to learn from: no other users to be similar to.
Candidates come from content, from reading sessions and from the reader's own questions. Every suggestion carries
its reason. The event log records impressions as well as opens, so a learned ranker can replace the weights later.
"""
import numpy as np

from .. import db
from .search import DOCUMENT_COLUMNS, Scope

# Hand-set and visible. Replace with a learned ranker once there are a few thousand impressions.
WEIGHTS = {"similar": 1.0, "session": 0.8, "answer": 0.9, "explore": 0.35}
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


def _candidates(user: str, scope: Scope, before=None) -> dict[int, dict]:
    """Union of the generators. Each contributes a feature between 0 and 1 and possibly the reason shown."""
    found: dict[int, dict] = {}
    def add(d, name, value, reason):
        if value <= 0:  # nothing in common is not a reason to suggest it
            return
        c = found.setdefault(d["id"], {"doc": d, "features": {}, "reasons": {}})
        if value > c["features"].get(name, 0):
            c["features"][name], c["reasons"][name] = value, reason
    interests = recent_interests(user, before)
    top = max((i["weight"] for i in interests), default=1) or 1
    # Neighbours of each recent document, not of their average. The mean of two interests is neither of them.
    for i in interests:
        for d in similar_documents(i["id"], scope, 12):
            add(d, "similar", max(d.pop("similarity"), 0) * (i["weight"] / top) ** 0.5, f"Similar to {i['title']}")
    where, params = scope.where()
    p = params | {"u": user, "b": before}
    cutoff = "AND (%(b)s::timestamptz IS NULL OR created_at < %(b)s)"
    for r in db.rows(f"""WITH mine AS (SELECT document_id, date_trunc('day', created_at) AS day FROM events
                           WHERE user_id=%(u)s AND kind IN ('open','read','highlight') {cutoff} GROUP BY 1, 2),
                         pairs AS (SELECT b.document_id AS id, count(*) AS n FROM mine a JOIN mine b ON a.day=b.day AND a.document_id<>b.document_id
                           WHERE a.document_id = ANY(%(ids)s) GROUP BY 1)
                         SELECT {DOCUMENT_COLUMNS}, pairs.n FROM pairs JOIN documents d ON d.id=pairs.id WHERE {where} ORDER BY n DESC LIMIT 20""",
                     p | {"ids": [i["id"] for i in interests[:3]]}):
        add(r, "session", 1 - 1 / (1 + r.pop("n")), "You read these on the same day")
    for r in db.rows(f"""SELECT {DOCUMENT_COLUMNS}, count(*) AS n FROM events e JOIN documents d ON d.id=e.document_id
                         WHERE e.user_id=%(u)s AND e.kind='cited' AND (%(b)s::timestamptz IS NULL OR e.created_at < %(b)s) AND {where}
                         GROUP BY d.id ORDER BY n DESC LIMIT 20""", p):
        add(r, "answer", 1 - 1 / (1 + r.pop("n")), "Cited in an answer you asked for")
    # Exploration: something from the topics read least. Without it the list narrows to one subject.
    for r in db.rows(f"""SELECT {DOCUMENT_COLUMNS} FROM documents d WHERE {where} AND d.stage <> 'failed' AND NOT d.topics && (
                           SELECT coalesce(array_agg(DISTINCT t), '{{}}') FROM events e JOIN documents x ON x.id=e.document_id, unnest(x.topics) t
                           WHERE e.user_id=%(u)s AND e.kind<>'impression' {cutoff.replace('created_at', 'e.created_at')})
                         ORDER BY md5(d.id::text || current_date::text) LIMIT 6""", p):
        add(r, "explore", 1.0, "Outside your recent reading")
    return found


def recommend(user: str, k: int = 8, before=None) -> list[dict]:
    scope = Scope(user)
    found = _candidates(user, scope, before)
    opened = {r["document_id"] for r in db.rows("""SELECT DISTINCT document_id FROM events WHERE user_id=%s AND kind IN ('open','read','highlight')
              AND (%s::timestamptz IS NULL OR created_at < %s)""", (user, before, before))}
    pool = []
    for i, c in found.items():
        if i in opened:
            continue
        parts = {n: WEIGHTS[n] * v for n, v in c["features"].items()}
        main = max(parts, key=parts.get)
        pool.append(c["doc"] | {"score": round(sum(parts.values()), 4), "reason": c["reasons"][main], "features": c["features"]})
    pool.sort(key=lambda d: -d["score"])
    return diversify(pool[:60], k)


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
