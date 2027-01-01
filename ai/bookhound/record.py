"""The record of each conversation with Ask Bookhound: every search, what it found, what the answer used, and how the conversation ended.

It adds to `agent_runs` and `model_calls` what nobody kept before, and copies nothing from them. Everything is written as it happens, so a crash
loses only the step that was running. Three rules hold in every function here:

1. Off means off. Without RECORD_CONVERSATIONS nothing is written.
2. A record never costs an answer. A failure here is one line in the log, and the answer goes on.
3. A row belongs to one reader. One who turned the recording of activity off has no record either. What left the computer is still noted for them,
   because that note protects them.

How a conversation ends: the reader leaves it (user_closed), nothing was asked for half an hour (timeout), an answer failed (engine_error), or the
service stopped in the middle of an answer, which is noticed when it starts again (crash). A later question opens the conversation again.
"""
import json
import re
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

from . import db, errors, log, spool, tracing
from .config import settings

QUIET_MINUTES = 30  # the same as for clicks
SWEEP_SECONDS = 60
_log = log.get()

device: ContextVar[str] = ContextVar("device", default="")
_turn: ContextVar["Turn | None"] = ContextVar("turn", default=None)
_found: ContextVar["Found | None"] = ContextVar("found", default=None)
_about: ContextVar[tuple[str, str] | None] = ContextVar("about", default=None)  # the reader and the words of an online search


def on() -> bool:
    return settings().record_conversations


@contextmanager
def _safely(what: str) -> Iterator[None]:
    try:
        yield
    except Exception as e:  # only the kind of error: the message of a database can hold the whole row
        _log.warning("record.failed", component=what, code=type(e).__name__)


def _many(sql: str, rows: list[tuple]) -> None:
    if rows:
        with db.pool().connection() as c, c.cursor() as cur:
            cur.executemany(sql, rows)


@lru_cache
def commit() -> str | None:
    """The commit this code was checked out at, or None when it was installed in another way."""
    try:
        r = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=Path(__file__).parent, capture_output=True, text=True, timeout=5)
        return r.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


# A turn

class Turn:
    """One question and its answer, while it is being made."""
    def __init__(self, run: str, user: str, conversation: str):
        self.run, self.user, self.conversation = run, user, conversation
        self.cpu, self.vector_ms = _cpu(), []


def _cpu():
    import psutil
    return psutil.cpu_times()


@contextmanager
def turn(run: str, user: str, keep: bool = True) -> Iterator[None]:
    """Around the making of one answer, after its question was stored. Trials and tests are not recorded."""
    t = None
    if on() and keep and user != "eval":
        with _safely("turn"):
            t = _open(run, user)
    token = _turn.set(t)
    try:
        yield
    except InterruptedError:
        _failed(t, "STOPPED", ends=False)
        raise
    except Exception as e:
        _failed(t, errors.classify(e).code, ends=True)
        raise
    finally:
        _turn.reset(token)


def _open(run: str, user: str) -> Turn | None:
    c = db.one("""INSERT INTO conversations AS c (id, user_id, client, device, started_at, app_version, commit_sha, llm_model, embedding_model, reranker_model, prompt_version, config_hash, library_snapshot_id)
        SELECT first.id, first.user_id, 'ask_bookhound_app', %s, first.created_at, m->>'app', %s, m->>'chat', m->>'embed', nullif(m->>'rerank', ''),
               (SELECT string_agg(p.key || '=' || p.value, ' ' ORDER BY p.key) FROM jsonb_each_text(m->'prompts') p),
               left(md5((m - 'library' - 'reader' - 'persona' - 'asked_by')::text), 12), m->>'library'
        FROM agent_runs r JOIN agent_runs first ON first.id = coalesce(r.thread_id, r.id) AND first.user_id = r.user_id, LATERAL (SELECT r.made_with AS m) x
        WHERE r.id = %s AND r.user_id = %s AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.user_id = r.user_id AND NOT a.record_activity)
        ON CONFLICT (id) DO UPDATE SET ended_at = NULL, end_reason = NULL, device = excluded.device, app_version = excluded.app_version, commit_sha = excluded.commit_sha, llm_model = excluded.llm_model,
            embedding_model = excluded.embedding_model, reranker_model = excluded.reranker_model, prompt_version = excluded.prompt_version, config_hash = excluded.config_hash, library_snapshot_id = excluded.library_snapshot_id
        RETURNING c.id""", (device.get(), commit(), run, user))
    return Turn(run, user, str(c["id"])) if c else None


def _failed(t: Turn | None, code: str, ends: bool) -> None:
    if t:
        with _safely("turn"):
            # An answer that was saved and failed only at the suggestions after it is no failed answer.
            lost = db.rows("UPDATE agent_runs SET error_code=%s WHERE id=%s AND answer IS NULL RETURNING id", (code, t.run))
            _health(t)
            if ends and lost:
                end(t.conversation, t.user, "engine_error")


def step(name: str, out: dict | None) -> None:
    """A step of the graph has ended."""
    if t := _turn.get():
        with _safely("step"):
            db.rows("UPDATE agent_runs SET path = coalesce(path, '{}') || %s::text, rewritten_query = CASE WHEN %s::text <> question THEN %s::text ELSE rewritten_query END WHERE id=%s",
                    (name, asked := (out or {}).get("question") if name == "plan" else None, asked, t.run))


def first_words(ms: int) -> None:
    if t := _turn.get():
        with _safely("first_words"):
            db.rows("UPDATE agent_runs SET first_words_ms=%s WHERE id=%s", (ms, t.run))


def answered(read: Callable[[], dict]) -> None:
    """The answer is saved. `read` gives the `claims`, each with `text`, `refs` and `ok`, the `evidence`, the numbers of the sources that are `cited`,
    and whether the check was `complete`. It is called here, so that a fault in it costs no answer either."""
    if not (t := _turn.get()):
        return
    with _safely("answered"):
        r = read()
        claims, evidence, cited = r["claims"], r["evidence"], r["cited"]
        real = lambda n: 1 <= n <= len(evidence)  # noqa: E731
        _many("INSERT INTO citations (run_id, user_id, n, document_id, chunk_id, page, statement, supported) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
              [(t.run, t.user, n, e["document_id"], e.get("id"), e["page"], c["text"], c["ok"] if r["complete"] else None)
               for c in claims for n in dict.fromkeys(c["refs"]) if real(n) for e in [evidence[n - 1]]])
        used = [i for n in cited if real(n) and (i := evidence[n - 1].get("id"))]
        db.rows("""UPDATE retrieved_chunks c SET used_in_answer = c.chunk_id = ANY(%s::bigint[]) FROM retrievals x WHERE x.id = c.retrieval_id AND x.run_id = %s AND c.chunk_id IS NOT NULL""", (used, t.run))
        _health(t)


def _health(t: Turn) -> None:
    import psutil
    now = psutil.cpu_times()
    spent = sum(now) - sum(t.cpu)
    db.rows("INSERT INTO system_health (conversation_id, run_id, cpu_pct, ram_mb, pgvector_query_ms) VALUES (%s,%s,%s,%s,%s)",
            (t.conversation, t.run, round(100 * (1 - (now.idle - t.cpu.idle) / spent), 1) if spent > 0 else None, (m := psutil.virtual_memory()).total // 2**20 - m.available // 2**20, max(t.vector_ms, default=None)))


# A search

class Found:
    def __init__(self):
        self.hits: list | None = None
        self.near: dict[int, float] = {}
        self.vector_ms: int | None = None


SEARCH_TYPES = {"meaning": "vector", "keyword": "keyword"}


@contextmanager
def search(q: str, scope, mode: str, k: int, target: str = "passages") -> Iterator[Found]:
    """Around one search. The caller puts what it found in `hits`. Outside a recorded turn nothing is kept."""
    found, t, start = Found(), _turn.get(), time.perf_counter()
    token = _found.set(found if t else None)
    try:
        yield found
    finally:
        _found.reset(token)
        if t:
            with _safely("search"):
                _keep(t, q, scope, mode, k, target, found, int((time.perf_counter() - start) * 1000))


def near(hits: list[dict], ms: int) -> None:
    """The nearest passages, each with its `similarity`, and the time that pgvector took."""
    if f := _found.get():
        f.near, f.vector_ms = {h["id"]: h["similarity"] for h in hits}, ms


def _keep(t: Turn, q: str, scope, mode: str, k: int, target: str, f: Found, ms: int) -> None:
    if f.vector_ms is not None:
        t.vector_ms.append(f.vector_ms)
    filters = {n: v for n in ("document_id", "doc_type", "topic", "year_from", "notebook_id", "documents") if (v := getattr(scope, n))}
    ranked, id = bool(settings().rerank_model) and mode == "hybrid" and target == "passages", uuid.uuid4()
    of = lambda h, n: h.get(n) if isinstance(h, dict) else getattr(h, n)  # noqa: E731
    with db.pool().connection() as c, c.cursor() as cur:  # one transaction, so a search is never there without what it found
        cur.execute("""INSERT INTO retrievals (id, run_id, user_id, query_text, target, search_type, top_k, filters, results_count, duration_ms, vector_ms, reranked)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (id, t.run, t.user, q, target, SEARCH_TYPES.get(mode, "hybrid"), k, Jsonb(filters), None if f.hits is None else len(f.hits), ms, f.vector_ms, ranked))
        if f.hits:
            cur.executemany("INSERT INTO retrieved_chunks (retrieval_id, rank, document_id, chunk_id, page, section, similarity_score, rerank_score) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                            [(id, n, h["id"], None, None, "", None, None) if target == "documents" else
                             (id, n, of(h, "document_id"), of(h, "id"), of(h, "page"), of(h, "section"), f.near.get(of(h, "id")), of(h, "score") if ranked else None) for n, h in enumerate(f.hits, 1)])


# What Ask remembers about a reader

def memory(action: str, store: str, user: str = "", runs: list = (), fields: list[str] = ()) -> None:
    """Inside a turn, or with a `user` on a page of its own. It names the memory and never repeats it."""
    t = _turn.get()
    if not on() or not (t or user):
        return
    with _safely("memory"):
        db.rows("""INSERT INTO memory_changes (run_id, user_id, action, store, runs, fields) SELECT %s::uuid, %s, %s, %s, %s::uuid[], %s::text[]
                   WHERE NOT EXISTS (SELECT 1 FROM accounts a WHERE a.user_id=%s AND NOT a.record_activity)""",
                (t and t.run, who := t.user if t else user, action, store, [str(r) for r in runs], list(fields), who))


# What leaves the computer

@contextmanager
def about(user: str, words: str) -> Iterator[None]:
    """Around an online search, so that each request it makes is noted with the reader and with what they typed."""
    token = _about.set((user, words))
    try:
        yield
    finally:
        _about.reset(token)


PICTURE = re.compile(r"data:image/[a-z]+;base64,([A-Za-z0-9+/=]+)")


def sent(destination: str, host: str, text: str, rule: str, work: str | None = None) -> None:
    """Called just before something leaves. A request that was refused before it was sent is not noted. `work` is the question or search it is for."""
    if not on():
        return
    with _safely("egress"):
        user, words = _about.get() or (tracing.reader(), None)
        text = PICTURE.sub(lambda m: f"[a picture of {len(m[1]) * 3 // 4} bytes]", text).replace("\x00", "")
        row = {"id": str(uuid.uuid4()), "work": work or tracing.run_id.get(), "user": user, "destination": destination, "host": host, "text": text, "rule": rule, "query": words,
               "at": datetime.now(UTC).isoformat()}
        if tracing.is_local():  # the MCP connector, which may not write to the database
            spool.drop("egress", row | {"user": user or settings().mcp_user})
        else:
            _leave(row)


def _leave(r: dict) -> None:
    db.rows("""INSERT INTO egress_log (run_id, work_id, user_id, destination, host, exact_text_sent, allowed_by_rule, query, created_at)
               VALUES ((SELECT id FROM agent_runs WHERE id=%(work)s::uuid), %(work)s::uuid, %(user)s, %(destination)s, %(host)s, %(text)s, %(rule)s, %(query)s, %(at)s::timestamptz)""", r)


def outgoing(destination: str, rule: str) -> dict[str, list[Callable]]:
    """Event hooks for an httpx client. They note each request that carries something and goes to a computer that is not the owner's."""
    def note(request) -> None:
        if (body := request.read()) and not tracing.is_own(str(request.url)):
            sent(destination, request.url.host, f"{request.method} {request.url}\n{body.decode('utf-8', 'replace')}", rule)
    return {"request": [note]}


def forget_online(user: str, id=None) -> None:
    """A reader forgets one online search, or all of them, before its row goes. The words that were sent for it go too."""
    db.rows("""DELETE FROM egress_log e WHERE e.user_id=%(u)s AND e.query IS NOT NULL AND (%(i)s::uuid IS NULL
               OR lower(e.query) = (SELECT lower(o.query) FROM online_searches o WHERE o.id=%(i)s AND o.user_id=%(u)s))""", {"u": user, "i": id})


# The end of a conversation

RUNS = "SELECT * FROM agent_runs WHERE user_id = %(u)s AND (id = %(c)s OR thread_id = %(c)s)"
LAST = "SELECT max(created_at + coalesce(latency_ms, 0) * interval '1 millisecond') FROM agent_runs r WHERE r.id = c.id OR r.thread_id = c.id"
SUMMARY = f"""INSERT INTO conversation_summary (conversation_id, user_id, turns, questions_answered, no_answer_count, latency_p50_ms, latency_p95_ms, latency_max_ms, retrievals_total, chunks_retrieved,
    chunks_used_pct, books_touched, avg_grounded_pct, unsupported_claims_total, citations_total, errors, tokens_total, topics, summary_text, follow_ups)
  WITH r AS ({RUNS}), q AS (SELECT a.* FROM answer_quality a JOIN r ON r.id = a.run_id),
  t AS (SELECT count(*)::int AS n, count(*) FILTER (WHERE (checks->>'answered')::boolean)::int AS answered, count(error_code) FILTER (WHERE error_code <> 'STOPPED')::int AS errors,
          percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)::int AS p50, percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)::int AS p95, max(latency_ms) AS slowest,
          (array_agg(CASE WHEN made_with->>'persona' = 'interviewer' THEN coalesce(jsonb_path_query_first(steps, '$[*].reply_to') #>> '{{}}', question) ELSE question END ORDER BY created_at))[1] AS first FROM r),
  g AS (SELECT count(*) FILTER (WHERE no_answer)::int AS gaps, avg(grounded_pct)::real AS grounded, coalesce(sum(jsonb_array_length(unsupported_claims)), 0)::int AS unsupported, coalesce(sum(citation_count), 0)::int AS citations FROM q),
  k AS (SELECT c.* FROM retrieved_chunks c JOIN retrievals x ON x.id = c.retrieval_id JOIN r ON r.id = x.run_id WHERE c.chunk_id IS NOT NULL),
  b AS (SELECT coalesce(jsonb_agg(jsonb_build_object('document_id', document_id, 'count', n) ORDER BY n DESC, document_id), '[]') AS books FROM (SELECT document_id, count(*) AS n FROM k GROUP BY 1) x),
  s AS (SELECT coalesce(jsonb_agg(topic ORDER BY n DESC, topic), '[]') AS topics, string_agg(topic, ', ' ORDER BY n DESC, topic) AS named FROM (
          SELECT topic, count(DISTINCT d.id) AS n FROM documents d, unnest(d.topics) topic WHERE d.id IN (SELECT c.document_id FROM citations c JOIN r ON r.id = c.run_id) GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 5) x)
  SELECT %(c)s, %(u)s, t.n, t.answered, g.gaps, t.p50, t.p95, t.slowest, (SELECT count(*) FROM retrievals x JOIN r ON r.id = x.run_id), (SELECT count(*) FROM k),
         (SELECT (100.0 * count(*) FILTER (WHERE used_in_answer) / nullif(count(*), 0))::real FROM k), b.books, g.grounded, g.unsupported, g.citations, t.errors,
         (SELECT coalesce(sum(input_tokens + output_tokens), 0) FROM model_calls m JOIN r ON r.id = m.run_id), s.topics,
         concat('Questions: ', t.n, '. Answered: ', t.answered, '. Not covered by the library: ', g.gaps, '.', ' Subjects: ' || s.named || '.', ' First question: ', t.first),
         coalesce((SELECT jsonb_path_query_first(r.steps, '$[*] ? (@.name == "suggest").questions') FROM r ORDER BY created_at DESC LIMIT 1), '[]')
  FROM t, g, b, s"""


def end(conversation: str, user: str, reason: str) -> bool:
    """Ends it and writes its summary, both or neither. Leaving while an answer is being made ends nothing, because the answer goes on."""
    with db.pool().connection() as c, c.transaction():
        found = c.execute(f"""UPDATE conversations c SET end_reason = %(r)s, ended_at = CASE WHEN %(r)s IN ('timeout', 'crash') THEN ({LAST}) ELSE now() END
            WHERE id = %(c)s AND user_id = %(u)s AND (ended_at IS NULL OR (%(r)s = 'crash' AND end_reason = 'timeout'))
              AND NOT (%(r)s = 'user_closed' AND EXISTS (SELECT 1 FROM agent_runs r WHERE (r.id = c.id OR r.thread_id = c.id) AND r.answer IS NULL AND r.error_code IS NULL)) RETURNING id""",
                          {"r": reason, "c": conversation, "u": user}).fetchone()
        if found:
            c.execute("DELETE FROM conversation_summary WHERE conversation_id = %s", (conversation,))
            c.execute(SUMMARY, {"c": conversation, "u": user})
    return bool(found)


def close(conversation: str, user: str) -> bool:
    """The reader left the conversation."""
    closed = False
    if on():
        with _safely("close"):
            closed = end(conversation, user, "user_closed")
    return closed


def start() -> None:
    """When a service starts: the triggers in the database learn whether to record."""
    with _safely("start"):
        db.rows("""INSERT INTO app_state (key, value) SELECT 'record_conversations', %(v)s WHERE %(on)s OR EXISTS (SELECT 1 FROM app_state WHERE key = 'record_conversations')
                   ON CONFLICT (key) DO UPDATE SET value = excluded.value""", {"v": Jsonb(on()), "on": on()})


def recover() -> int:
    """When the service that answers starts, it is making no answer yet. So one without an end was cut off, and its conversation ended in a crash."""
    if not on():
        return 0
    cut = db.rows("""UPDATE agent_runs r SET error_code = 'CUT_OFF' FROM conversations c
                     WHERE c.id = coalesce(r.thread_id, r.id) AND r.answer IS NULL AND r.error_code IS NULL RETURNING c.id, c.user_id""")
    for c in cut:
        with _safely("recover"):
            end(str(c["id"]), c["user_id"], "crash")
    return len(cut)


def sweep() -> int:
    """Ends the conversations that have been quiet for half an hour. They ended when the last answer did."""
    quiet = db.rows(f"SELECT c.id, c.user_id FROM conversations c WHERE c.ended_at IS NULL AND ({LAST}) < now() - make_interval(mins => %s)", (QUIET_MINUTES,))
    for c in quiet:
        with _safely("sweep"):
            end(str(c["id"]), c["user_id"], "timeout")
    return len(quiet)


# The work of the worker

def take_in() -> int:
    """Makes rows of what the MCP connector left: its calls, and what it sent to a model that is not the owner's."""
    files = spool.waiting()
    for f in files:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
            {"egress": _leave, "call": _call}[r["kind"]](r)
        except (ValueError, KeyError, psycopg.DataError):  # it would fail each time, so it must not stand in the way of the next one
            f.rename(f.with_suffix(".unreadable"))
            _log.warning("record.failed", component="mcp", code="UNREADABLE")
        else:
            f.unlink()
    return len(files)


def _call(c: dict) -> None:
    db.rows("""INSERT INTO mcp_calls (id, user_id, caller, turn_id, trace_id, tool_name, args, result_summary, status, duration_ms, created_at)
               SELECT %(id)s::uuid, %(user)s, %(caller)s, %(turn_id)s, %(trace_id)s, %(tool)s, %(args)s, %(result)s, %(status)s, %(ms)s, %(at)s::timestamptz
               WHERE NOT EXISTS (SELECT 1 FROM accounts a WHERE a.user_id = %(user)s AND NOT a.record_activity)
               ON CONFLICT (id) DO NOTHING""", c | {"args": Jsonb(c["args"]), "result": Jsonb(c["result"])})


# Details that RECORD_KEEP_DAYS removes. The questions, answers, citations and summaries stay, and so do the changes of the library.
DETAILS = {"retrievals": "created_at", "mcp_calls": "created_at", "egress_log": "created_at", "memory_changes": "created_at", "system_health": "sampled_at"}


def tidy() -> dict[str, int]:
    """Deletes old details. It can not be undone, so it does nothing until the owner sets a number of days."""
    days = settings().record_keep_days
    if days <= 0:
        return {}
    return {t: len(db.rows(f"DELETE FROM {t} WHERE {at} < now() - make_interval(days => %s) RETURNING 1", (days,))) for t, at in DETAILS.items()}


_swept = 0.0


def tend() -> None:
    """One short pass, called by the worker between two documents."""
    global _swept
    if not on():
        return
    with _safely("tend"):
        take_in()
        if time.monotonic() - _swept > SWEEP_SECONDS:
            _swept = time.monotonic()
            sweep()
            tidy()
