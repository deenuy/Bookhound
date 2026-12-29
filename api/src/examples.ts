// From an answer to a test question. A thumb or a review makes a candidate, and only a person makes a test question of it. docs/FEEDBACK-LOOP-DESIGN.md
import type { FastifyInstance, FastifyReply, FastifyRequest } from "fastify";
import { rows, VISIBLE } from "./db.ts";

const PAGE = 10;
type Decision = { status: "approved" | "rejected" | "duplicate"; question?: string; answerable?: "yes" | "partly" | "no"; pages?: { document_id: number; page: number }[]; answer?: string; duplicate_of?: number };
const BODY = { type: "object", required: ["status"], additionalProperties: false, properties: {
  status: { enum: ["approved", "rejected", "duplicate"] }, question: { type: "string", minLength: 1, maxLength: 2000 }, answerable: { enum: ["yes", "partly", "no"] }, answer: { type: "string", maxLength: 4000 }, duplicate_of: { type: "integer", minimum: 1 },
  pages: { type: "array", maxItems: 20, items: { type: "object", required: ["document_id", "page"], additionalProperties: false, properties: { document_id: { type: "integer", minimum: 1 }, page: { type: "integer", minimum: 1 } } } } } };
const KEY = "question_key(r.question, r.scope_document_id, r.thread_id)";
/** The answers of this reader that they judged, each with the key of its question. */
const JUDGED = `judged AS (SELECT r.id, r.question, r.answer, r.sources, r.checks->'labels'->>'failure' AS failure, r.created_at, r.thread_id IS NOT NULL AS follow_up, ${KEY} AS key, f.good, coalesce(f.comment, '') AS comment, coalesce(f.correction, '') AS correction, f.updated_at
  FROM agent_runs r LEFT JOIN answer_feedback f ON f.run_id = r.id AND f.user_id = r.user_id LEFT JOIN reviews v ON v.run_id = r.id
  WHERE r.user_id = $1 AND r.answer IS NOT NULL AND r.checks->>'asked_back' IS NULL AND r.made_with->>'persona' IS DISTINCT FROM 'interviewer' AND (f.run_id IS NOT NULL OR v.run_id IS NOT NULL))`;

export async function examples(app: FastifyInstance) {
  // The tests run for everyone, so only the owner decides what is in them, and only about their own questions.
  const ownerOnly = async (req: FastifyRequest, reply: FastifyReply) => { if (!req.owner) return reply.code(403).send({ error: "Only the owner of this library can choose test questions." }); };

  app.get<{ Querystring: { offset?: number } }>("/examples", { onRequest: ownerOnly, schema: { querystring: { type: "object", properties: { offset: { type: "integer", minimum: 0, default: 0 } } } } }, async (req) => {
    const [candidates, decided] = await Promise.all([
      // One for each question. Of several answers to it, the one that the reader corrected or did not like is shown.
      rows(`WITH ${JUDGED}, one AS (SELECT DISTINCT ON (key) *, count(*) FILTER (WHERE good) OVER (PARTITION BY key)::int AS up, count(*) FILTER (WHERE NOT good) OVER (PARTITION BY key)::int AS down, count(*) OVER (PARTITION BY key)::int AS answers
              FROM judged WHERE NOT EXISTS (SELECT 1 FROM examples e WHERE e.user_id = $1 AND e.key = judged.key) ORDER BY key, correction = '', good NULLS LAST, created_at DESC)
            SELECT id, question, answer, sources, failure, follow_up, comment, correction, up, down, answers, count(*) OVER ()::int AS total FROM one ORDER BY down = 0, created_at DESC, id LIMIT ${PAGE} OFFSET $2`, [req.user, req.query.offset]),
      // `again`: a thumb down that came after the decision. It changes nothing by itself.
      rows(`WITH ${JUDGED} SELECT e.id, e.question, e.status, e.answerable, e.half, jsonb_array_length(e.pages) AS pages, e.duplicate_of, e.reviewed_at,
              EXISTS (SELECT 1 FROM judged j WHERE j.key = e.key AND NOT j.good AND j.updated_at > e.reviewed_at) AS again
            FROM examples e WHERE e.user_id = $1 ORDER BY e.id DESC`, [req.user]),
    ]);
    return { candidates: candidates.map(({ total: _, ...c }) => c), total: candidates[0]?.total ?? 0, page: PAGE, decided };
  });

  app.put<{ Params: { run: string }; Body: Decision }>("/examples/:run", { onRequest: ownerOnly, schema: { params: { type: "object", properties: { run: { type: "string", format: "uuid" } } }, body: BODY } }, async (req, reply) => {
    const { status, answerable, duplicate_of } = req.body, approved = status === "approved", answer = req.body.answer?.trim() ?? "", bad = (error: string) => reply.code(400).send({ error });
    const [run] = await rows(`WITH ${JUDGED} SELECT j.id, j.question, j.sources, j.failure FROM judged j WHERE j.id = $2`, [req.user, req.params.run]);
    if (!run) return reply.code(404).send({ error: "No such answer, or nobody has judged it yet" });
    const question = req.body.question?.trim() || run.question, chosen = approved ? req.body.pages ?? [] : [];
    if (approved && !answerable) return bad("Say whether the library can answer this question.");
    if (approved && (answerable === "no") !== (chosen.length === 0)) return bad(answerable === "no" ? "A question that the library can not answer has no right page." : "Mark at least one page that answers the question.");
    if (approved && run.failure === "wrong_author" && !answer) return bad("This answer credits the wrong person. Write what a right answer says.");
    const books = new Map((await rows(`SELECT d.id::int AS id, d.sha256, d.page_count FROM documents d WHERE ${VISIBLE} AND d.id = ANY($2::bigint[])`, [req.user, chosen.map((p) => p.document_id)])).map((d: any) => [d.id, d]));
    if (chosen.some((p) => !books.has(p.document_id) || p.page > books.get(p.document_id).page_count)) return bad("One of the pages does not exist.");
    const pages = chosen.map((p) => ({ file: books.get(p.document_id).sha256, page: p.page, hash: run.sources.find((s: any) => s.document_id === p.document_id && s.page === p.page)?.hash ?? null }));
    if (status === "duplicate" && !(await rows(`SELECT 1 FROM examples WHERE id = $1 AND user_id = $2 AND status = 'approved' AND run_id IS DISTINCT FROM $3`, [duplicate_of ?? 0, req.user, req.params.run])).length) return bad("Choose the test question that asks the same.");
    const [saved] = await rows(`INSERT INTO examples (user_id, key, question, status, answerable, book, pages, answer, duplicate_of, run_id, reviewed_by)
        SELECT r.user_id, ${KEY}, $3, $4, $5, (SELECT sha256 FROM documents WHERE id = r.scope_document_id), $6::jsonb, $7, $8, r.id, $2 FROM agent_runs r WHERE r.id = $1 AND r.user_id = $2
      ON CONFLICT (user_id, key) DO UPDATE SET question = excluded.question, status = excluded.status, answerable = excluded.answerable, book = excluded.book, pages = excluded.pages, answer = excluded.answer,
        duplicate_of = excluded.duplicate_of, run_id = excluded.run_id, reviewed_by = excluded.reviewed_by, reviewed_at = now() RETURNING id, status, half`,
      [req.params.run, req.user, question, status, approved ? answerable : null, JSON.stringify(pages), approved ? answer : "", status === "duplicate" ? duplicate_of : null]);
    return saved;
  });

  /** Out of the tests, and kept, so that older results still make sense. */
  app.post<{ Params: { id: number } }>("/examples/:id/archive", { onRequest: ownerOnly, schema: { params: { type: "object", properties: { id: { type: "integer", minimum: 1 } } } } }, async (req, reply) => {
    const done = await rows(`UPDATE examples SET status = 'archived', reviewed_by = $2, reviewed_at = now() WHERE id = $1 AND user_id = $2 AND status IN ('approved', 'archived') RETURNING id, status`, [req.params.id, req.user]);
    return done[0] ?? reply.code(404).send({ error: "No such test question" });
  });
}
