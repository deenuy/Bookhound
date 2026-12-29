// Every conversation of this reader with what was measured about it: the row says how much and how bad, and the answers in it say where.
// Only codes and numbers leave here. The text of an answer and of an unsupported statement stays on the Ask page.
import type { FastifyInstance } from "fastify";
import { rows } from "./db.ts";

const LANGFUSE = (process.env.LANGFUSE_LINK ?? "").replace(/\/+$/, "");
const link = (path: string) => (/^https?:\/\//.test(LANGFUSE) ? `${LANGFUSE}/${path}` : null);
export const trace = (run: string) => link(`traces/${run.replaceAll("-", "")}`);

const PAGE = 20;
// The same rule as `failure` in ai/bookhound/measures.py, and older answers without labels are judged by their unsupported statements. To refuse is no fault.
// A question turned away or asked back, and a reply that the interviewer marked, is named as such, and not as "no fault found": whether the turn-away was right is for the reader's thumb to say.
const FAILURE = `CASE WHEN r.answer IS NULL THEN CASE WHEN r.created_at < now() - interval '10 minutes' THEN 'stopped' ELSE 'running' END
  WHEN r.checks->'labels'->>'outcome' IN ('outside', 'asked_back', 'marked') THEN r.checks->'labels'->>'outcome'
  ELSE coalesce(r.checks->'labels'->>'failure', CASE WHEN jsonb_array_length(coalesce(r.checks->'unsupported', '[]')) > 0 THEN 'unsupported' ELSE 'none' END) END`;
const SHOW = { all: "true", look: `bool_or(r.feedback < 0 OR ${FAILURE} NOT IN ('none', 'running', 'outside', 'asked_back', 'marked'))`, down: "bool_or(r.feedback < 0)" };

export type Answer = { id: string; question: string; at: string; ms: number | null; tokens_in: number; tokens_out: number; calls: number; calls_failed: number; claims: number | null; supported: number | null;
  failure: string; outcome: string | null; outlier: string | null; measured: Record<string, number | boolean>; vote: number; reasons: string[]; reviewed: boolean | null; personal: boolean; version: string | null };

/** The row of a conversation. Statements are added up and never averaged over answers, so a short bad answer is not hidden by a long good one. */
export function total(answers: Answer[]) {
  const sum = (f: (a: Answer) => number | null) => answers.reduce((n, a) => n + (f(a) ?? 0), 0);
  return { answers: answers.length, tokens_in: sum((a) => a.tokens_in), tokens_out: sum((a) => a.tokens_out), claims: sum((a) => a.claims), supported: sum((a) => a.supported),
    slowest: answers.reduce<number | null>((m, a) => (a.ms === null ? m : Math.max(m ?? 0, a.ms)), null), up: answers.filter((a) => a.vote > 0).length, down: answers.filter((a) => a.vote < 0).length,
    failures: [...new Set(answers.map((a) => a.failure).filter((f) => f !== "none"))] };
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
             coalesce(r.feedback, 0) AS vote, coalesce(f.reasons, '{}') AS reasons, v.good AS reviewed, r.made_with ? 'reader' AS personal, r.made_with->>'app' AS version
      FROM mine r LEFT JOIN cost c ON c.run_id = r.id LEFT JOIN answer_feedback f ON f.run_id = r.id AND f.user_id = r.user_id LEFT JOIN reviews v ON v.run_id = r.id
      ORDER BY r.created_at`, [req.user, found.map((f) => f.id)]) : [];
    return { total: count, page: PAGE, conversations: found.map(({ id }) => {
      const mine = answers.filter((a) => a.conversation === id).map(({ conversation: _, ...a }) => ({ ...a, trace: trace(a.id) }));
      return { id, session: link(`sessions/${id}`), ...total(mine), list: mine };
    }) };
  });
}
