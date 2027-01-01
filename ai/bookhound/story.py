"""Reads the record of conversations: the full story of one conversation, and a report over some days.

Both show one reader their own record. The catalogue gives the titles each time, by the rule that decides which books the reader may open. An answer that used
a book they can no longer open is left out, as it is on the page of a saved conversation, and so are the places and statements in that book.
"""
from datetime import datetime

from . import db
from .retrieval.search import Scope

HIDDEN = "(a book that is not open to you now)"


def _titles(user: str, ids: set[int]) -> dict[int, str]:
    sql, params = Scope(user).where()
    return {d["id"]: d["title"] for d in db.rows(f"SELECT d.id, d.title FROM documents d WHERE d.id = ANY(%(ids)s::bigint[]) AND {sql}", params | {"ids": list(ids)})}


def _clock(t: datetime | None) -> str:
    """Stored in UTC, shown in the time of this computer."""
    return t.astimezone().strftime("%Y-%m-%d %H:%M:%S") if t else "-"


def _cell(x) -> str:
    return "-" if x is None else f"{x:.3f}".rstrip("0").rstrip(".") if isinstance(x, float) else str(x).replace("|", "/").replace("\n", " ")


def _table(head: list[str], rows: list[list]) -> list[str]:
    return ["", "| " + " | ".join(head) + " |", "|" + " --- |" * len(head), *("| " + " | ".join(_cell(c) for c in r) + " |" for r in rows), ""] if rows else ["", "Nothing.", ""]


def _ms(x: int | None) -> str:
    return "not measured" if x is None else f"{x} ms"


def conversation(id: str, user: str) -> str | None:
    """Everything that is known of one conversation, as Markdown, or None when this reader has no such conversation."""
    c = db.one("SELECT * FROM conversations WHERE id = %s AND user_id = %s", (id, user))
    if not c:
        return None
    runs = db.rows("""SELECT b.*, u.text AS question, u.rewritten_query, u.created_at AS asked_at, r.sources, q.grounded_pct, q.unsupported_claims, q.no_answer, q.judge_score
                      FROM turns b JOIN turns u ON u.run_id = b.run_id AND u.speaker = 'user' JOIN agent_runs r ON r.id = b.run_id LEFT JOIN answer_quality q ON q.run_id = b.run_id
                      WHERE b.conversation_id = %s AND b.user_id = %s AND b.speaker = 'bookhound' ORDER BY b.seq""", (id, user))
    ids = [r["run_id"] for r in runs]
    of = lambda sql: db.rows(sql, {"u": user, "r": ids, "c": id})  # noqa: E731
    searches = of("SELECT * FROM retrievals WHERE run_id = ANY(%(r)s) AND user_id = %(u)s ORDER BY created_at")
    chunks = of("SELECT c.* FROM retrieved_chunks c JOIN retrievals r ON r.id = c.retrieval_id WHERE r.run_id = ANY(%(r)s) AND r.user_id = %(u)s ORDER BY c.rank")
    cited = of("SELECT * FROM citations WHERE run_id = ANY(%(r)s) AND user_id = %(u)s ORDER BY id")
    sent = of("SELECT * FROM egress_log WHERE run_id = ANY(%(r)s) ORDER BY id")
    memory = of("SELECT * FROM memory_changes WHERE run_id = ANY(%(r)s) AND user_id = %(u)s ORDER BY id")
    health = of("SELECT * FROM system_health WHERE conversation_id = %(c)s ORDER BY id")
    s = db.one("SELECT * FROM conversation_summary WHERE conversation_id = %s AND user_id = %s", (id, user))
    titles = _titles(user, {x["document_id"] for x in [*chunks, *cited]} | {x["document_id"] for r in runs for x in r["sources"] or []} | {b["document_id"] for b in (s or {}).get("books_touched", [])})
    title = lambda d: titles.get(d, HIDDEN)  # noqa: E731

    out = [f"# Conversation {id}", "", f"- Started {_clock(c['started_at'])}, ended {_clock(c['ended_at'])}" + (f", {c['duration_s']} s" if c["ended_at"] else ", still open"),
           f"- End: {c['end_reason'] or 'none yet'}", f"- Client: {c['client']}, device: {c['device'] or 'not known'}",
           f"- Bookhound {c['app_version']}, commit {c['commit_sha'] or 'not known'}, settings {c['config_hash']}, library {c['library_snapshot_id']}",
           f"- Models: answers {c['llm_model']}, meaning {c['embedding_model']}, reranker {c['reranker_model'] or 'none'}", f"- Prompts: {c['prompt_version']}"]
    for n, r in enumerate(runs, 1):
        hidden = any(x["document_id"] not in titles for x in r["sources"] or [])
        mine = [x for x in searches if x["run_id"] == r["run_id"]]
        out += ["", f"## Turn {n}, {_clock(r['asked_at'])}", "", f"**Reader:** {r['question']}", ""]
        if r["rewritten_query"]:
            out += [f"Read as: {r['rewritten_query']}", ""]
        out += ["**Bookhound:** " + ("This answer used a book that is no longer open to you, so it is not shown." if hidden else r["text"] or "(no answer)"), "",
                f"- Kind of question: {r['intent'] or 'not known'}. Steps: {' > '.join(r['langgraph_path'] or []) or 'none'}",
                f"- First words after {_ms(r['time_to_first_token_ms'])}, all after {_ms(r['total_latency_ms'])}. Tokens in {_cell(r['tokens_in'])}, out {_cell(r['tokens_out'])}. Model calls that failed: {r['retries']}",
                f"- Backed by the books: {'not measured' if r['grounded_pct'] is None else format(r['grounded_pct'], '.0f') + '%'}. Not backed: {len(r['unsupported_claims'] or [])}."
                + f" No answer in the library: {'not known' if r['no_answer'] is None else 'yes' if r['no_answer'] else 'no'}. Judge: {_cell(r['judge_score'])}",
                f"- Error: {r['error_code'] or 'none'}. Feedback: {r['user_feedback'] or 'none'}. Trace: {r['trace_id']}"]
        for i, x in enumerate(mine, 1):
            out += ["", f"### Search {n}.{i}: {x['query_text']}", "",
                    f"For {x['target']}, {x['search_type']}{' and reranked' if x['reranked'] else ''}. Found {_cell(x['results_count'])} of at most {x['top_k']} in {x['duration_ms']} ms (pgvector {_ms(x['vector_ms'])})."
                    + (f" Limited to {x['filters']}." if x["filters"] else "")]
            out += _table(["Rank", "Book", "Page", "Passage", "Chapter", "Similarity", "Rerank", "Used"], [[k["rank"], title(k["document_id"]), k["page"], k["chunk_id"], k["section"] if k["document_id"] in titles else "", k["similarity_score"], k["rerank_score"],
                          "-" if k["used_in_answer"] is None else "yes" if k["used_in_answer"] else "no"] for k in chunks if k["retrieval_id"] == x["id"]])
        out += [f"### Citations of turn {n}"]
        out += _table(["Source", "Book", "Page", "Statement", "Supported"], [[k["n"], title(k["document_id"]), k["page"], HIDDEN if hidden else k["statement"], "not checked" if k["supported"] is None else "yes" if k["supported"] else "no"]
                      for k in cited if k["run_id"] == r["run_id"]])
        out += [f"### Left the computer in turn {n}"]
        out += _table(["Time", "To", "Host", "Text", "Allowed by"], [[_clock(k["created_at"]), k["destination"], k["host"], k["exact_text_sent"], k["allowed_by_rule"]] for k in sent if k["run_id"] == r["run_id"]])
        out += [f"### Memory in turn {n}"]
        out += _table(["Action", "What", "Which"], [[k["action"], k["store"], ", ".join([*map(str, k["runs"]), *k["fields"]])] for k in memory if k["run_id"] == r["run_id"]])
        for k in (k for k in health if k["run_id"] == r["run_id"]):
            out += [f"Computer at the end of turn {n}: processor {_cell(k['cpu_pct'])}%, memory in use {_cell(k['ram_mb'])} MB, slowest pgvector query {_ms(k['pgvector_query_ms'])}."]
    out += ["", "## Summary", ""]
    if not s:
        return "\n".join([*out, "The conversation has not ended, so there is no summary yet."])
    out += [s["summary_text"], "", f"- Turns {s['turns']}, answered {s['questions_answered']}, no answer in the library {s['no_answer_count']}, errors {s['errors']}",
            f"- Time for an answer: middle {_ms(s['latency_p50_ms'])}, 95% within {_ms(s['latency_p95_ms'])}, longest {_ms(s['latency_max_ms'])}",
            f"- Searches {s['retrievals_total']}, passages found {s['chunks_retrieved']}, used {_cell(s['chunks_used_pct'])}%",
            f"- Backed by the books {_cell(s['avg_grounded_pct'])}%, statements not backed {s['unsupported_claims_total']}, citations {s['citations_total']}, tokens {s['tokens_total']}",
            f"- Subjects: {', '.join(s['topics']) or 'none'}", f"- Suggested next: {'; '.join(s['follow_ups']) or 'nothing'}"]
    return "\n".join([*out, *_table(["Book", "Passages found"], [[title(b["document_id"]), b["count"]] for b in s["books_touched"]])])


def calls(id: str, user: str) -> str | None:
    """What another app read in the library for one of its own turns, found by the turn id or trace id that it sent."""
    rows = db.rows("SELECT * FROM mcp_calls WHERE user_id = %s AND (turn_id = %s OR trace_id = %s) ORDER BY created_at, id", (user, id, id))
    if not rows:
        return None
    titles = _titles(user, {d["document_id"] for r in rows for d in r["result_summary"].get("documents", [])})
    out = [f"# Calls of another app for {id}"]
    for n, r in enumerate(rows, 1):
        out += ["", f"## Call {n}, {_clock(r['created_at'])}: {r['tool_name']}", "", f"- Caller: {r['caller']}. Turn: {r['turn_id'] or 'not sent'}. Trace: {r['trace_id'] or 'not sent'}", f"- Asked with: {r['args']}",
                f"- Result: {r['status']} after {r['duration_ms']} ms, {_cell(r['result_summary'].get('count'))} found"]
        out += _table(["Book", "Pages"], [[titles.get(d["document_id"], HIDDEN), ", ".join(map(str, d["pages"])) or "-"] for d in r["result_summary"].get("documents", [])])
    return "\n".join(out)


# The report of a week. Each query takes the reader and the number of days, and works in any client for Postgres.
SINCE = "now() - make_interval(days => %(days)s)"
VISIBLE = "d.collection IN (SELECT name FROM collections WHERE members = '{}' OR %(user)s = ANY(members))"
REPORT = {
    "Books that were searched most": (["Book", "Searches", "Passages found", "Passages used"], f"""
        WITH found AS (
          SELECT c.document_id, r.id::text AS search, c.chunk_id, c.used_in_answer FROM retrievals r JOIN retrieved_chunks c ON c.retrieval_id = r.id WHERE r.user_id = %(user)s AND r.created_at >= {SINCE}
          UNION ALL
          SELECT (x->>'document_id')::bigint, m.id::text, NULL, NULL FROM mcp_calls m, jsonb_array_elements(m.result_summary->'documents') x WHERE m.user_id = %(user)s AND m.created_at >= {SINCE})
        SELECT d.title, count(DISTINCT f.search) AS searches, count(f.chunk_id) AS passages, count(*) FILTER (WHERE f.used_in_answer) AS used
        FROM found f JOIN documents d ON d.id = f.document_id WHERE {VISIBLE} GROUP BY d.id, d.title ORDER BY 2 DESC, 3 DESC, 1 LIMIT 10"""),
    "Questions without a good answer": (["Asked", "Question", "Why"], f"""
        SELECT r.created_at, r.question, concat_ws(', ', CASE WHEN q.no_answer THEN 'nothing in the library' END, CASE WHEN r.checks->>'outside' IS NOT NULL THEN 'no book can answer it' END, CASE WHEN r.error_code <> 'STOPPED' THEN 'error ' || r.error_code END, CASE WHEN r.feedback = -1 THEN 'thumb down' END) AS why
        FROM agent_runs r JOIN conversations c ON c.id = coalesce(r.thread_id, r.id) LEFT JOIN answer_quality q ON q.run_id = r.id
        WHERE r.user_id = %(user)s AND r.created_at >= {SINCE} AND (q.no_answer OR r.checks->>'outside' IS NOT NULL OR r.error_code <> 'STOPPED' OR r.feedback = -1) ORDER BY 1 DESC LIMIT 20"""),
    "Answers that the books back least": (["Asked", "Question", "Backed by the books, %", "Statements not backed"], f"""
        SELECT r.created_at, r.question, q.grounded_pct, jsonb_array_length(q.unsupported_claims) AS unsupported
        FROM answer_quality q JOIN agent_runs r ON r.id = q.run_id JOIN conversations c ON c.id = coalesce(r.thread_id, r.id)
        WHERE r.user_id = %(user)s AND r.created_at >= {SINCE} AND q.grounded_pct IS NOT NULL ORDER BY 3, 1 DESC LIMIT 10"""),
    "Slowest searches": (["At", "Searched for", "Kind", "Time, ms", "Of that pgvector, ms", "Found"], f"""
        SELECT created_at, query_text, search_type || ' for ' || target AS kind, duration_ms, vector_ms, results_count
        FROM retrievals WHERE user_id = %(user)s AND created_at >= {SINCE} ORDER BY duration_ms DESC LIMIT 10"""),
}


def report(user: str, days: int = 7) -> str:
    out = [f"# Ask Bookhound, the last {days} days, up to {_clock(datetime.now().astimezone())}"]
    for name, (head, sql) in REPORT.items():
        rows = db.rows(sql, {"user": user, "days": days})
        out += ["", f"## {name}", *_table(head, [[_clock(v) if isinstance(v, datetime) else v for v in r.values()] for r in rows])]
    return "\n".join(out)
