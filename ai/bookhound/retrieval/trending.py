"""The click stream as a source of suggestions: what the reader keeps looking at, and what else is on those subjects.

The arithmetic is in SQL, in trending() in db/schema.sql, so the Activity page and this module can not disagree.
"""
from .. import db
from .search import DOCUMENT_COLUMNS, Scope

HALF_FULL = 3.0   # a score of 3, about three recent days with a click, gives half of the full value. Three clicks are not yet a habit
ON_SUBJECT = 0.5  # sharing a subject says less than having been looked at


def trending(user: str, scope: Scope, before=None) -> list[tuple[dict, float, str]]:
    """(document, value between 0 and 1, reason). Empty for a new reader, so the other sources decide until there are clicks."""
    where, params = scope.where()
    rising = db.rows(f"""SELECT {DOCUMENT_COLUMNS}, t.score FROM trending(%(reader)s, coalesce(%(b)s::timestamptz, now())) t
                         JOIN documents d ON d.id=t.document_id WHERE {where} ORDER BY t.score DESC, d.id LIMIT 20""", params | {"reader": user, "b": before})
    out = [(d, s / (s + HALF_FULL), "You keep coming back to this") for d in rising if (s := d.pop("score")) > 0]
    subjects: dict[str, float] = {}
    for d, value, _ in out:
        for t in d["topics"]:
            subjects[t] = max(subjects.get(t, 0), value)
    if subjects:
        for d in db.rows(f"""SELECT {DOCUMENT_COLUMNS} FROM documents d WHERE {where} AND d.stage <> 'failed' AND d.topics && %(topics)s::text[] AND d.id <> ALL(%(seen)s::bigint[])
                             ORDER BY d.id DESC LIMIT 40""", params | {"topics": list(subjects), "seen": [d["id"] for d, _, _ in out]}):
            topic = max((t for t in d["topics"] if t in subjects), key=subjects.get)
            out.append((d, subjects[topic] * ON_SUBJECT, f"More on {topic.lower()}, which you keep coming back to"))
    return out
