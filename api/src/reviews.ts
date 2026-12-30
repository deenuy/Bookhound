// Reading answers one at a time and saying what went wrong first. This is where the evals get their questions from.
import type { FastifyInstance } from "fastify";
import { conversations, trace } from "./conversations.ts";
import { rows } from "./db.ts";
import { examples } from "./examples.ts";
import { toLangfuse } from "./outbox.ts";

const STEPS = ["library", "plan", "act", "reflect", "write", "verify"];
// What a question can ask for, from KINDS in ai/bookhound/agent/kinds.py without the length of a spoken answer. The names on the page are in web/app/quality/model.ts.
export const KINDS = ["topical", "known_item", "author_scoped", "comparison", "definition", "summarize_doc", "navigational", "unanswerable", "chit_chat",
  "spoken", "spoken_design", "spoken_versus", "brief", "brief_case", "brief_explained", "brief_risks"];
type Review = { good: boolean; step?: string; note?: string; mode?: string; kind?: string; named?: string };
const BODY = { type: "object", required: ["good"], additionalProperties: false, properties: {
  good: { type: "boolean" }, step: { enum: STEPS }, note: { type: "string", maxLength: 1000 }, mode: { type: "string", maxLength: 60 },
  kind: { enum: KINDS }, named: { type: "string", maxLength: 200 } } };

/** Why a person is asked: what the evaluators said, newest version first. Without them the same is told from the random share, the thumb and the check by code,
 *  so the labels that are collected before the evaluators are turned on can be used to test them. */
const CHOSEN = `coalesce((SELECT e.chosen FROM evaluations e WHERE e.run_id = r.id AND e.evaluator = 'code' AND e.status = 'done' ORDER BY e.created_at DESC LIMIT 1), CASE WHEN in_random_share(r.id) THEN 'random' WHEN r.feedback = -1 THEN 'thumb' WHEN r.checks->'labels'->>'failure' = 'wrong_author' THEN 'author' END)`;

/** Where a browser opens the trace of an answer. Langfuse has its own sign-in. The address that the services use is often not one that a browser can reach. */

/** The step that finished before the one that failed. The same step fails for different reasons after different ones. */
const before = (steps: { name: string }[], failed: string) => { const i = steps.findIndex((s) => s.name === failed); return i > 0 ? steps[i - 1].name : "start"; };

export async function reviews(app: FastifyInstance) {
  await examples(app);
  await conversations(app);

  app.get("/reviews", async (req) => {
    const [[next], [counts], failed] = await Promise.all([
      // Those that the evaluators or a thumb picked come first. The rest is in a fixed random order: newest first would only show today's subject.
      // What the evaluators said is not sent with it, because the person's own verdict comes first.
      rows(`SELECT r.id, r.question, r.answer, r.sources, r.steps, r.checks, r.latency_ms, r.created_at, r.made_with->>'persona' AS persona, ${CHOSEN} AS chosen, f.reasons, f.comment, f.correction
            FROM agent_runs r LEFT JOIN reviews v ON v.run_id = r.id LEFT JOIN answer_feedback f ON f.run_id = r.id AND f.user_id = r.user_id
            WHERE r.user_id = $1 AND r.answer IS NOT NULL AND r.checks->>'asked_back' IS NULL AND r.made_with->>'persona' IS DISTINCT FROM 'interviewer' AND v.run_id IS NULL ORDER BY ${CHOSEN} IS NULL, md5(r.id::text) LIMIT 1`, [req.user]),
      rows(`SELECT count(*) FILTER (WHERE v.run_id IS NULL)::int AS waiting, count(v.good)::int AS done, count(*) FILTER (WHERE v.good)::int AS good
            FROM agent_runs r LEFT JOIN reviews v ON v.run_id = r.id WHERE r.user_id = $1 AND r.answer IS NOT NULL AND r.checks->>'asked_back' IS NULL AND r.made_with->>'persona' IS DISTINCT FROM 'interviewer'`, [req.user]),
      rows(`SELECT r.id, r.question, r.steps, v.step, v.note, v.mode FROM reviews v JOIN agent_runs r ON r.id = v.run_id WHERE r.user_id = $1 AND NOT v.good ORDER BY v.reviewed_at DESC`, [req.user]),
    ]);
    const paths: Record<string, number> = {}, modes: Record<string, number> = {};
    for (const f of failed) {
      if (f.step) { const path = `${f.step === "library" ? "start" : before(f.steps, f.step)} > ${f.step}`; paths[path] = (paths[path] ?? 0) + 1; }
      if (f.mode) modes[f.mode] = (modes[f.mode] ?? 0) + 1;
    }
    const most = (o: Record<string, number>) => Object.entries(o).map(([name, n]) => ({ name, n })).sort((a, b) => b.n - a.n);
    return { next: next ? { ...next, trace: trace(next.id) } : null, ...counts, modes: most(modes), paths: most(paths), failed: failed.map(({ steps: _, ...f }) => f) };
  });

  app.put<{ Params: { id: string }; Body: Review }>("/reviews/:id", { schema: { params: { type: "object", properties: { id: { type: "string", format: "uuid" } } }, body: BODY } }, async (req, reply) => {
    const { good, step, note, mode, kind, named } = req.body;
    const saved = await rows(`WITH mine AS (SELECT r.id, ${CHOSEN} AS chosen FROM agent_runs r WHERE r.id = $1 AND r.user_id = $2),
        kept AS (INSERT INTO reviews (run_id, good, step, note, mode, chosen, kind, named) SELECT id, $3::boolean, $4, $5, $6, coalesce(chosen, 'reader'), $7, $8 FROM mine
          ON CONFLICT (run_id) DO UPDATE SET good = excluded.good, step = excluded.step, note = excluded.note, mode = excluded.mode, reviewed_at = now(),
            kind = coalesce(excluded.kind, reviews.kind), named = coalesce(excluded.named, reviews.named)), -- giving a mistake its name later does not send these again
        ${toLangfuse("(mine.id, 'reader: good', CASE WHEN $3::boolean THEN '1' ELSE '0' END, 'BOOLEAN'), (mine.id, 'reader: failed first', coalesce($4, 'nothing'), 'CATEGORICAL')")}
      SELECT id FROM mine`,
      [req.params.id, req.user, good, good ? null : step ?? null, note?.trim() ?? "", good ? null : mode?.replace(/\s+/g, " ").trim() || null, kind ?? null, named?.replace(/\s+/g, " ").trim() ?? null]);
    if (!saved.length) return reply.code(404).send({ error: "No such answer" });
    // Now that the person has decided, what Bookhound had taken it for, and what the evaluators thought of the same answer.
    const [taken] = await rows(`SELECT r.checks->'labels'->>'answer_kind' AS kind, coalesce(r.checks->'authors', r.checks->'books', '[]') AS named FROM agent_runs r WHERE r.id = $1`, [req.params.id]);
    return { ok: true, taken, evaluators: await rows(`SELECT DISTINCT ON (evaluator) evaluator, verdicts, step, failure, why FROM evaluations WHERE run_id = $1 AND evaluator <> 'code' AND status = 'done' ORDER BY evaluator, created_at DESC`, [req.params.id]) };
  });
}
