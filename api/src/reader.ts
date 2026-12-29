// Reader state: page text, highlights, bookmarks, and the event log the recommender learns from.
import type { FastifyInstance } from "fastify";
import { coach } from "./coach.ts";
import { rows, VISIBLE } from "./db.ts";

export async function reader(app: FastifyInstance) {
  await app.register(coach); // what a reader keeps for interviews, which is reader state too

  app.get<{ Params: { id: string; page: string } }>("/pages/:id/:page", async (req, reply) => {
    const [p] = await rows(`SELECT p.text FROM pages p JOIN documents d ON d.id = p.document_id WHERE ${VISIBLE} AND p.document_id = $2 AND p.page_no = $3`,
      [req.user, Number(req.params.id) || 0, Number(req.params.page) || 0]);
    return p ?? reply.code(404).send({ error: "This page has not been processed yet" });
  });

  app.get<{ Querystring: { document?: string } }>("/annotations", (req) =>
    rows(`SELECT a.id, a.document_id, a.kind, a.page_no, a.quote, a.note, a.created_at, d.title FROM annotations a JOIN documents d ON d.id = a.document_id
          WHERE ${VISIBLE} AND a.user_id = $1 AND ($2::bigint IS NULL OR a.document_id = $2) ORDER BY a.document_id, a.page_no, a.id LIMIT 1000`,
      [req.user, req.query.document ? Number(req.query.document) : null]));

  app.post<{ Body: { document_id: number; kind: string; page_no: number; quote?: string; note?: string } }>("/annotations", async (req) => {
    const b = req.body;
    const [a] = await rows(`INSERT INTO annotations (user_id, document_id, kind, page_no, quote, note)
      SELECT $1, d.id, $3, $4, $5, $6 FROM documents d WHERE ${VISIBLE} AND d.id = $2 RETURNING *`,
      [req.user, b.document_id, b.kind, b.page_no, (b.quote ?? "").slice(0, 4000), (b.note ?? "").slice(0, 4000)]);
    if (!a) throw Object.assign(new Error("No such document"), { statusCode: 404 });
    if (b.kind === "highlight") await rows(`INSERT INTO events (user_id, document_id, kind, page_no) VALUES ($1, $2, 'highlight', $3)`, [req.user, b.document_id, b.page_no]);
    return a;
  });

  app.patch<{ Params: { id: string }; Body: { note: string } }>("/annotations/:id", async (req) => {
    await rows(`UPDATE annotations SET note = $1 WHERE id = $2 AND user_id = $3`, [req.body.note.slice(0, 4000), Number(req.params.id), req.user]);
    return { ok: true };
  });

  app.delete<{ Params: { id: string } }>("/annotations/:id", async (req) => {
    await rows(`DELETE FROM annotations WHERE id = $1 AND user_id = $2`, [Number(req.params.id), req.user]);
    return { ok: true };
  });

  app.post<{ Body: { document_id: number; kind: "open" | "read"; page_no?: number; source?: string } }>("/events", async (req, reply) => {
    const b = req.body;
    if (!["open", "read"].includes(b.kind)) return reply.code(400).send({ error: "Unknown event" });
    await rows(`INSERT INTO events (user_id, document_id, kind, page_no, source) SELECT $1, d.id, $3, $4, $5 FROM documents d WHERE ${VISIBLE} AND d.id = $2`,
      [req.user, b.document_id, b.kind, b.page_no ?? null, b.source ?? null]);
    return { ok: true };
  });
}
