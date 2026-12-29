// Reading answers one at a time and saying what went wrong first. This is where the evals get their questions from.
import type { FastifyInstance } from "fastify";
import { AI_URL } from "./ai.ts";
import { rows } from "./db.ts";

const STEPS = ["library", "plan", "act", "reflect", "write", "verify"];
type Review = { good: boolean; step?: string; note?: string; mode?: string };
const BODY = { type: "object", required: ["good"], additionalProperties: false, properties: {
  good: { type: "boolean" }, step: { enum: STEPS }, note: { type: "string", maxLength: 1000 }, mode: { type: "string", maxLength: 60 } } };

/** The step that finished before the one that failed. The same step fails for different reasons after different ones. */
const before = (steps: { name: string }[], failed: string) => { const i = steps.findIndex((s) => s.name === failed); return i > 0 ? steps[i - 1].name : "start"; };

export async function reviews(app: FastifyInstance) {
  app.get("/reviews", async (req) => {
    const [[next], [counts], failed] = await Promise.all([
      // In a fixed random order. Newest first would only show today's subject, and picking by hand would only show the odd ones.
      rows(`SELECT r.id, r.question, r.answer, r.sources, r.steps, r.checks, r.latency_ms, r.created_at FROM agent_runs r LEFT JOIN reviews v ON v.run_id = r.id
            WHERE r.user_id = $1 AND r.answer IS NOT NULL AND r.checks->>'asked_back' IS NULL AND v.run_id IS NULL ORDER BY md5(r.id::text) LIMIT 1`, [req.user]),
      rows(`SELECT count(*) FILTER (WHERE v.run_id IS NULL)::int AS waiting, count(v.good)::int AS done, count(*) FILTER (WHERE v.good)::int AS good
            FROM agent_runs r LEFT JOIN reviews v ON v.run_id = r.id WHERE r.user_id = $1 AND r.answer IS NOT NULL AND r.checks->>'asked_back' IS NULL`, [req.user]),
      rows(`SELECT r.id, r.question, r.steps, v.step, v.note, v.mode FROM reviews v JOIN agent_runs r ON r.id = v.run_id WHERE r.user_id = $1 AND NOT v.good ORDER BY v.reviewed_at DESC`, [req.user]),
    ]);
    const paths: Record<string, number> = {}, modes: Record<string, number> = {};
    for (const f of failed) {
      if (f.step) { const path = `${f.step === "library" ? "start" : before(f.steps, f.step)} > ${f.step}`; paths[path] = (paths[path] ?? 0) + 1; }
      if (f.mode) modes[f.mode] = (modes[f.mode] ?? 0) + 1;
    }
    const most = (o: Record<string, number>) => Object.entries(o).map(([name, n]) => ({ name, n })).sort((a, b) => b.n - a.n);
    return { next: next ?? null, ...counts, modes: most(modes), paths: most(paths), failed: failed.map(({ steps: _, ...f }) => f) };
  });

  app.put<{ Params: { id: string }; Body: Review }>("/reviews/:id", { schema: { params: { type: "object", properties: { id: { type: "string", format: "uuid" } } }, body: BODY } }, async (req, reply) => {
    const { good, step, note, mode } = req.body;
    const saved = await rows(`INSERT INTO reviews (run_id, good, step, note, mode) SELECT id, $3, $4, $5, $6 FROM agent_runs WHERE id = $1 AND user_id = $2
      ON CONFLICT (run_id) DO UPDATE SET good = $3, step = $4, note = $5, mode = $6, reviewed_at = now() RETURNING run_id`,
      [req.params.id, req.user, good, good ? null : step ?? null, note?.trim() ?? "", good ? null : mode?.replace(/\s+/g, " ").trim() || null]);
    // The verdict also goes on the trace in Langfuse. It is saved either way, so nothing waits for this.
    if (saved.length) void fetch(`${AI_URL}/reviews/${req.params.id}/trace`, { method: "POST", headers: { "x-user": req.user, "x-local-key": process.env.LOCAL_KEY ?? "" }, signal: AbortSignal.timeout(5000) })
      .catch((err) => req.log.warn({ event: "review.trace", err }));
    return saved.length ? { ok: true } : reply.code(404).send({ error: "No such answer" });
  });
}
