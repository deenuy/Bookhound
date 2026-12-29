"""Scores on their way to Langfuse. They are written to Postgres first, in the same transaction as what they say, and sent afterwards.

So a vote or an evaluation never waits for Langfuse, and none is lost while Langfuse is away. The id and the time of a score are fixed, so sending
it twice changes nothing, and a newer value replaces the older one, also on another day. Only codes and numbers are sent, never a question, an answer or a reason.
"""
import os
import uuid

from langfuse.api.scores.types import CreateScoreRequest

from . import db, errors, log, tracing

TRIES = 10  # after these it still tries, once a day, and the scorecard says how many wait
_log = log.get()


def put(run: str, scores: dict[str, bool | float | str]) -> None:
    for name, value in scores.items():
        kind = "CATEGORICAL" if isinstance(value, str) else "BOOLEAN" if isinstance(value, bool) else "NUMERIC"
        db.rows("""INSERT INTO score_outbox (run_id, name, value, kind) VALUES (%s,%s,%s,%s)
                   ON CONFLICT (run_id, name) DO UPDATE SET value=excluded.value, kind=excluded.kind, tries=0, next_try=now()""",
                (run, name, value if kind == "CATEGORICAL" else str(float(value)), kind))


def send(limit: int = 50) -> int:
    """Sends what is due and returns how many arrived. When one fails the rest waits too, because they go to the same place."""
    due = db.rows("""SELECT o.run_id::text AS run, o.name, o.value, o.kind, o.tries, r.created_at AS at FROM score_outbox o JOIN agent_runs r ON r.id=o.run_id
                     WHERE o.next_try <= now() ORDER BY o.next_try LIMIT %s""", (limit,))
    if not due:
        return 0
    lf = tracing.client()
    if lf is None:  # tracing is off, so there is no trace that these could be about
        db.rows("DELETE FROM score_outbox")
        return 0
    for sent, s in enumerate(due):
        trace = uuid.UUID(s["run"]).hex
        try:
            r = lf.api.scores.create(request=[CreateScoreRequest(
                id=f"{trace}-{s['name']}", trace_id=trace, name=s["name"], value=s["value"] if s["kind"] == "CATEGORICAL" else float(s["value"]), data_type=s["kind"],
                timestamp=s["at"], environment=os.environ.get("LANGFUSE_TRACING_ENVIRONMENT") or "default")])
            if getattr(r, "rejected", 0):
                raise ValueError(f"Langfuse refused the score: {r.errors[0].message if r.errors else 'no reason given'}")
        except Exception as e:
            # 10 seconds, then twice as long each time, up to a day.
            db.rows("UPDATE score_outbox SET tries = tries + 1, next_try = now() + least(interval '10 seconds' * power(2, least(tries, 14)), interval '1 day') WHERE run_id=%s AND name=%s", (s["run"], s["name"]))
            db.rows("UPDATE score_outbox SET next_try = greatest(next_try, now() + interval '10 seconds')")
            _log.warning("scores.not_sent", exc=e, code=errors.classify(e).code, attempt=s["tries"] + 1)
            return sent
        # Only the value that was sent: a newer one that came meanwhile stays, and goes next.
        db.rows("DELETE FROM score_outbox WHERE run_id=%s AND name=%s AND value=%s", (s["run"], s["name"], s["value"]))
    return len(due)


def stuck() -> int:
    return db.one("SELECT count(*)::int AS n FROM score_outbox WHERE tries >= %s", (TRIES,))["n"]
