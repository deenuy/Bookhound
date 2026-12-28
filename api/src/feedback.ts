// Thumbs up or down on an answer, with the reasons when it was not good. The press itself is a click like any other. This is what was meant by it.
import type { FastifyInstance } from "fastify";
import { AI_URL } from "./ai.ts";
import { rows } from "./db.ts";

const REASONS = ["out_of_date", "inaccurate", "wrong_sources", "too_long", "too_short"], PAGES = ["ask", "reader"], WORKFLOW = "ask"; // only the ask graph writes answers so far
/** `good` is true, false, or null to take the vote back. The body is the whole verdict, so what is left out is cleared. */
type Feedback = { good: boolean | null; page: string; reasons?: string[]; comment?: string };
const BODY = { type: "object", required: ["good", "page"], additionalProperties: false, properties: {
  good: { type: ["boolean", "null"] }, page: { enum: PAGES }, reasons: { type: "array", items: { enum: REASONS }, uniqueItems: true, maxItems: REASONS.length }, comment: { type: "string", maxLength: 1000 } } };

export async function feedback(app: FastifyInstance) {
  app.post<{ Params: { id: string }; Body: Feedback }>("/runs/:id/feedback", { schema: { params: { type: "object", properties: { id: { type: "string", format: "uuid" } } }, body: BODY } }, async (req, reply) => {
    const { good, page, reasons = [], comment = "" } = req.body, run = [req.params.id, req.user];
    // Both places change in one statement, and only when the answer belongs to this reader.
    const [{ found }] = good === null
      ? await rows(`WITH mine AS (UPDATE agent_runs SET feedback = NULL WHERE id = $1 AND user_id = $2 RETURNING id),
            gone AS (DELETE FROM answer_feedback f USING mine WHERE f.run_id = mine.id AND f.user_id = $2)
          SELECT count(*)::int AS found FROM mine`, run)
      : await rows(`WITH mine AS (UPDATE agent_runs SET feedback = CASE WHEN $3::boolean THEN 1 ELSE -1 END WHERE id = $1 AND user_id = $2 RETURNING id),
            saved AS (INSERT INTO answer_feedback (run_id, user_id, page, workflow, good, reasons, comment) SELECT id, $2, $4, $5, $3::boolean, $6, $7 FROM mine
              ON CONFLICT (run_id, user_id) DO UPDATE SET page = excluded.page, workflow = excluded.workflow, good = excluded.good, reasons = excluded.reasons, comment = excluded.comment, updated_at = now())
          SELECT count(*)::int AS found FROM mine`, [...run, good, page, WORKFLOW, good ? [] : reasons, good ? "" : comment.trim()]);
    if (!found) return reply.code(404).send({ error: "No such answer" });
    // The verdict and the reason codes also go on the trace in Langfuse, without the comment. It is saved either way, so nothing waits for this.
    void fetch(`${AI_URL}/runs/${req.params.id}/feedback/trace`, { method: "POST", headers: { "x-user": req.user, "x-local-key": process.env.LOCAL_KEY ?? "" }, signal: AbortSignal.timeout(5000) })
      .catch((err) => req.log.warn({ event: "feedback.trace", err }));
    return { ok: true };
  });
}
