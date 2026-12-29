// Thumbs up or down on an answer, with the reasons when it was not good. The press itself is a click like any other. This is what was meant by it.
import type { FastifyInstance } from "fastify";
import { rows } from "./db.ts";
import { toLangfuse } from "./outbox.ts";

const REASONS = ["out_of_date", "inaccurate", "wrong_sources", "too_long", "too_short"], PAGES = ["ask", "reader"], WORKFLOW = "ask"; // only the ask graph writes answers so far
/** `good` is true, false, or null to take the vote back. The body is the whole verdict, so what is left out is cleared. */
type Feedback = { good: boolean | null; page: string; reasons?: string[]; comment?: string; correction?: string };
const BODY = { type: "object", required: ["good", "page"], additionalProperties: false, properties: {
  good: { type: ["boolean", "null"] }, page: { enum: PAGES }, reasons: { type: "array", items: { enum: REASONS }, uniqueItems: true, maxItems: REASONS.length }, comment: { type: "string", maxLength: 1000 }, correction: { type: "string", maxLength: 4000 } } };

export async function feedback(app: FastifyInstance) {
  app.post<{ Params: { id: string }; Body: Feedback }>("/runs/:id/feedback", { schema: { params: { type: "object", properties: { id: { type: "string", format: "uuid" } } }, body: BODY } }, async (req, reply) => {
    const { good, page, reasons = [], comment = "", correction = "" } = req.body, run = [req.params.id, req.user];
    // Everything changes in one statement, and only when the answer belongs to this reader. The verdict and the reason codes also go to Langfuse, without the comment or the correction.
    const [{ found }] = good === null
      ? await rows(`WITH mine AS (UPDATE agent_runs SET feedback = NULL WHERE id = $1 AND user_id = $2 RETURNING id),
            gone AS (DELETE FROM answer_feedback f USING mine WHERE f.run_id = mine.id AND f.user_id = $2),
            ${toLangfuse("(mine.id, 'reader: thumb', 'taken back', 'CATEGORICAL'), (mine.id, 'reader: reasons', 'nothing', 'CATEGORICAL')")}
          SELECT count(*)::int AS found FROM mine`, run)
      : await rows(`WITH mine AS (UPDATE agent_runs SET feedback = CASE WHEN $3::boolean THEN 1 ELSE -1 END WHERE id = $1 AND user_id = $2 RETURNING id),
            saved AS (INSERT INTO answer_feedback (run_id, user_id, page, workflow, good, reasons, comment, correction) SELECT id, $2, $4, $5, $3::boolean, $6, $7, $9 FROM mine
              ON CONFLICT (run_id, user_id) DO UPDATE SET page = excluded.page, workflow = excluded.workflow, good = excluded.good, reasons = excluded.reasons, comment = excluded.comment, correction = excluded.correction, updated_at = now()),
            ${toLangfuse("(mine.id, 'reader: thumb', CASE WHEN $3::boolean THEN 'up' ELSE 'down' END, 'CATEGORICAL'), (mine.id, 'reader: reasons', $8, 'CATEGORICAL')")}
          SELECT count(*)::int AS found FROM mine`, [...run, good, page, WORKFLOW, good ? [] : reasons, good ? "" : comment.trim(), (good ? [] : [...reasons].sort()).join(", ") || "nothing", good ? "" : correction.trim()]);
    if (!found) return reply.code(404).send({ error: "No such answer" });
    return { ok: true };
  });
}
