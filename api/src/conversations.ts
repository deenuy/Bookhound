// Every conversation of this reader with what was measured about it: the row says how much and how bad, and the answers in it say where.
// Codes, numbers and the name that a question was limited to leave here. The text of an answer and of an unsupported statement stays on the Ask page.
import type { FastifyInstance } from "fastify";
import { rows } from "./db.ts";

const LANGFUSE = (process.env.LANGFUSE_LINK ?? "").replace(/\/+$/, "");
const link = (path: string) => (/^https?:\/\//.test(LANGFUSE) ? `${LANGFUSE}/${path}` : null);
export const trace = (run: string) => link(`traces/${run.replaceAll("-", "")}`);

const PAGE = 10; // other sections follow the list, so it is short
// The same rule as `failure` in ai/bookhound/measures.py, and older answers without labels are judged by their unsupported statements. To refuse is no fault.
// A question turned away or asked back, and a reply that the interviewer marked, is named as such, and not as "no fault found": whether the turn-away was right is for the reader's thumb to say.
const FAILURE = `CASE WHEN r.answer IS NULL THEN CASE WHEN r.created_at < now() - interval '10 minutes' THEN 'stopped' ELSE 'running' END
  WHEN r.checks->'labels'->>'outcome' IN ('outside', 'asked_back', 'marked') THEN r.checks->'labels'->>'outcome'
  ELSE coalesce(r.checks->'labels'->>'failure', CASE WHEN jsonb_array_length(coalesce(r.checks->'unsupported', '[]')) > 0 THEN 'unsupported' ELSE 'none' END) END`;
const SHOW = { all: "true", look: `bool_or(r.feedback < 0 OR ${FAILURE} NOT IN ('none', 'running', 'outside', 'asked_back', 'marked'))`, down: "bool_or(r.feedback < 0)" };

export type Answer = { id: string; question: string; at: string; ms: number | null; tokens_in: number; tokens_out: number; calls: number; calls_failed: number; claims: number | null; supported: number | null;
  failure: string; outcome: string | null; outlier: string | null; measured: Record<string, number | boolean>; vote: number; reasons: string[]; reviewed: boolean | null; personal: boolean; version: string | null;
  /** What the question was taken to ask for, and whose words: null for answers from before this was kept */ kind: string | null; named: string | null; names: string[]; /** Statements that were taken out of the answer because no passage backed them */ withdrawn: number;
  /** The agent that answered. Empty is Ask Bookhound itself */ persona: string; /** What the reader said on Review answers */ meant: string | null };

/** The row of a conversation. Statements are added up and never averaged over answers, so a short bad answer is not hidden by a long good one. */
export function total(answers: Answer[]) {
  const sum = (f: (a: Answer) => number | null) => answers.reduce((n, a) => n + (f(a) ?? 0), 0);
  return { answers: answers.length, tokens_in: sum((a) => a.tokens_in), tokens_out: sum((a) => a.tokens_out), claims: sum((a) => a.claims), supported: sum((a) => a.supported), withdrawn: sum((a) => a.withdrawn),
    slowest: answers.reduce<number | null>((m, a) => (a.ms === null ? m : Math.max(m ?? 0, a.ms)), null), up: answers.filter((a) => a.vote > 0).length, down: answers.filter((a) => a.vote < 0).length,
    failures: [...new Set(answers.map((a) => a.failure).filter((f) => f !== "none"))] };
}

const SMALL = new Set("a an the of in on at to for from by with and or but so is are was were be do does did can could should would will has have it its this that these those what which who whom whose why how when where me my i you your we our please tell explain describe show give about mean means".split(" "));
const words = (text: string) => new Set((text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).filter((w) => !SMALL.has(w)).map((w) => (w.length > 3 ? w.replace(/s$/, "") : w)));
/** Much the same words, whatever the order. A sign that the answer before did not help, and no proof of it. */
export function alike(a: string, b: string) {
  const x = words(a), y = words(b), both = [...x].filter((w) => y.has(w)).length;
  return both > 0 && both / (x.size + y.size - both) >= 0.6;
}

type Turn = { question: string; persona: string; outcome: string | null };
/** How each question follows the ones before it in its conversation. A reply to the interviewer is no question.
 *  The same words again to the Interview Coach are a press on the switch for the other length, and not a second try. */
export function follows(turns: Turn[]): ("first" | "again" | "handed" | "next" | "reply")[] {
  const before: Turn[] = [];
  return turns.map((t) => {
    if (t.outcome === "marked") return "reply";
    const last = before.at(-1), same = before.filter((b) => b.persona === t.persona);
    before.push(t);
    if (!last) return "first";
    if (last.persona !== t.persona) return "handed";
    return same.some((b) => alike(b.question, t.question) && !(t.persona && b.question === t.question)) ? "again" : "next";
  });
}

/** The last 30 days in counts. Only questions after the first one of a conversation can be asked again or handed over, so they are the whole of both. */
export function flow(turns: (Turn & { conversation: string })[]) {
  const talks = Map.groupBy(turns, (t) => t.conversation), all = [...talks.values()].flatMap(follows), n = (what: string) => all.filter((x) => x === what).length;
  return { questions: all.length - n("reply"), later: n("again") + n("handed") + n("next"), again: n("again"), handed: n("handed"), asked_back: turns.filter((t) => t.outcome === "asked_back").length };
}

export async function conversations(app: FastifyInstance) {
  app.get<{ Querystring: { show: keyof typeof SHOW; offset: number; run?: string } }>("/quality/conversations", { schema: { querystring: { type: "object", additionalProperties: false, properties: {
    show: { enum: Object.keys(SHOW), default: "all" }, offset: { type: "integer", minimum: 0, maximum: 100_000, default: 0 }, run: { type: "string", format: "uuid" } } } } }, async (req) => {
    const { show, offset, run } = req.query;
    // The total is counted apart, so that a page past the end still says how many conversations there are.
    const from = `FROM agent_runs r WHERE r.user_id = $1 AND ($2::uuid IS NULL OR coalesce(r.thread_id, r.id) = (SELECT coalesce(thread_id, id) FROM agent_runs WHERE id = $2 AND user_id = $1))
      GROUP BY coalesce(r.thread_id, r.id) HAVING ${SHOW[show]}`;
    const [{ n: count }] = await rows<{ n: number }>(`SELECT count(*)::int AS n FROM (SELECT 1 ${from}) g`, [req.user, run ?? null]);
    const found = await rows<{ id: string }>(`SELECT coalesce(r.thread_id, r.id) AS id ${from} ORDER BY max(r.created_at) DESC LIMIT ${PAGE} OFFSET $3`, [req.user, run ?? null, offset]);
    // The models that judge an answer later are not a part of what the answer cost.
    const answers = found.length ? await rows<Answer & { conversation: string }>(`
      WITH mine AS (SELECT * FROM agent_runs WHERE user_id = $1 AND coalesce(thread_id, id) = ANY($2::uuid[])),
        cost AS (SELECT run_id, sum(input_tokens)::int AS tokens_in, sum(output_tokens)::int AS tokens_out, count(*)::int AS calls, count(*) FILTER (WHERE NOT ok)::int AS calls_failed
                 FROM model_calls WHERE run_id IN (SELECT id FROM mine) AND purpose NOT IN ('analyse', 'judge') GROUP BY 1)
      SELECT coalesce(r.thread_id, r.id) AS conversation, r.id, r.question, r.created_at AS at, r.latency_ms AS ms,
             coalesce(c.tokens_in, 0) AS tokens_in, coalesce(c.tokens_out, 0) AS tokens_out, coalesce(c.calls, 0) AS calls, coalesce(c.calls_failed, 0) AS calls_failed,
             CASE WHEN (r.checks->>'complete')::boolean AND r.checks->>'marked' IS NULL THEN (r.checks->>'claims')::int END AS claims, CASE WHEN (r.checks->>'complete')::boolean AND r.checks->>'marked' IS NULL THEN (r.checks->>'supported')::int END AS supported,
             ${FAILURE} AS failure, r.checks->'labels'->>'outcome' AS outcome, r.checks->'labels'->>'outlier' AS outlier, coalesce(r.checks->'measured', '{}') AS measured,
             coalesce(r.feedback, 0) AS vote, coalesce(f.reasons, '{}') AS reasons, v.good AS reviewed, r.made_with ? 'reader' AS personal, r.made_with->>'app' AS version,
             r.checks->'labels'->>'answer_kind' AS kind, r.checks->'labels'->>'named' AS named, coalesce(r.checks->'authors', r.checks->'books', '[]') AS names,
             -- What was taken out of the marks for a reply is no statement of an answer
             CASE WHEN (r.checks->>'complete')::boolean AND r.checks->>'marked' IS NULL THEN jsonb_array_length(coalesce(r.checks->'withdrawn', '[]')) ELSE 0 END AS withdrawn,
             coalesce(r.made_with->>'persona', '') AS persona, v.kind AS meant
      FROM mine r LEFT JOIN cost c ON c.run_id = r.id LEFT JOIN answer_feedback f ON f.run_id = r.id AND f.user_id = r.user_id LEFT JOIN reviews v ON v.run_id = r.id
      ORDER BY r.created_at`, [req.user, found.map((f) => f.id)]) : [];
    const turns = run ? [] : await rows<Turn & { conversation: string }>(`SELECT coalesce(thread_id, id) AS conversation, question, coalesce(made_with->>'persona', '') AS persona, checks->'labels'->>'outcome' AS outcome
      FROM agent_runs WHERE user_id = $1 AND created_at > now() - interval '30 days' ORDER BY created_at LIMIT 5000`, [req.user]);
    return { total: count, page: PAGE, flow: run ? null : flow(turns), conversations: found.map(({ id }) => {
      const asked = answers.filter((a) => a.conversation === id), how = follows(asked);
      const mine = asked.map(({ conversation: _, ...a }, i) => ({ ...a, follows: how[i], trace: trace(a.id) }));
      return { id, session: link(`sessions/${id}`), ...total(mine), list: mine };
    }) };
  });
}
