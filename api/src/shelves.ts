// What a reader decides about documents: want to read, finished, and their own collections.
// The database calls a collection of this kind a tag, because `collections` are folders with permissions.
import type { FastifyInstance } from "fastify";
import { rows, VISIBLE } from "./db.ts";
import { CARD, matching, type Filters } from "./library.ts";

const PAGE = 48;
const missing = () => Object.assign(new Error("No such document"), { statusCode: 404 });
const tagName = (x: unknown) => String(x ?? "").replace(/\s+/g, " ").trim().slice(0, 60);

// `at` is when the reader finished, chose or last read the document, and it orders the timeline.
// Finished also lists what was read to the last page and not confirmed, so that one press settles it.
const SHELVES: Record<string, { at: string; where: string }> = {
  want: { at: "m.marked_at", where: "m.mark = 'want'" },
  reading: { at: "r.at", where: "r.at IS NOT NULL AND m.mark IS DISTINCT FROM 'finished' AND r.page_no < d.page_count" },
  finished: { at: "CASE WHEN m.mark = 'finished' THEN m.marked_at ELSE r.at END", where: "(m.mark = 'finished' OR (r.at IS NOT NULL AND r.page_no >= d.page_count))" },
};

export async function shelves(app: FastifyInstance) {
  const visible = async (user: string, id: string) => {
    const [d] = await rows(`SELECT d.id FROM documents d WHERE ${VISIBLE} AND d.id = $2`, [user, Number(id) || 0]);
    if (!d) throw missing();
    return d.id as number;
  };

  app.get<{ Params: { name: string }; Querystring: { skip?: string } }>("/shelves/:name", async (req, reply) => {
    const s = Object.hasOwn(SHELVES, req.params.name) ? SHELVES[req.params.name] : null;
    if (!s) return reply.code(404).send({ error: "No such shelf" });
    const items = await rows(`WITH r AS (SELECT DISTINCT ON (document_id) document_id, page_no, created_at AS at FROM events WHERE user_id = $1 AND kind = 'read' ORDER BY document_id, id DESC)
      SELECT ${CARD}, r.page_no AS last_page, m.mark, ${s.at} AS at, count(*) OVER ()::int AS total
      FROM documents d LEFT JOIN r ON r.document_id = d.id LEFT JOIN reading_marks m ON m.document_id = d.id AND m.user_id = $1
      WHERE ${VISIBLE} AND ${s.where} ORDER BY at DESC, d.id DESC LIMIT ${PAGE} OFFSET $2`, [req.user, Math.max(0, Math.trunc(Number(req.query.skip)) || 0)]);
    return { items: items.map(({ total, ...d }) => d), total: items[0]?.total ?? 0 };
  });

  app.put<{ Params: { id: string }; Body: { mark?: string | null } }>("/library/:id/mark", async (req, reply) => {
    const id = await visible(req.user, req.params.id), mark = req.body?.mark ?? null;
    if (mark === null) await rows(`DELETE FROM reading_marks WHERE user_id = $1 AND document_id = $2`, [req.user, id]);
    else if (mark === "want" || mark === "finished")
      await rows(`INSERT INTO reading_marks (user_id, document_id, mark) VALUES ($1, $2, $3) ON CONFLICT (user_id, document_id) DO UPDATE SET mark = $3, marked_at = now()`, [req.user, id, mark]);
    else return reply.code(400).send({ error: "Choose want to read or finished." });
    return { ok: true };
  });

  app.get("/tags", (req) =>
    rows(`SELECT t.tag, count(*)::int AS documents FROM tags t JOIN documents d ON d.id = t.document_id WHERE ${VISIBLE} AND t.user_id = $1 GROUP BY t.tag ORDER BY lower(t.tag)`, [req.user]));

  app.put<{ Params: { id: string }; Body: { tag?: string } }>("/library/:id/tags", async (req, reply) => {
    const id = await visible(req.user, req.params.id), tag = tagName(req.body?.tag);
    if (!tag) return reply.code(400).send({ error: "Give the collection a name." });
    await rows(`INSERT INTO tags (user_id, tag, document_id) VALUES ($1, coalesce((SELECT tag FROM tags WHERE user_id = $1 AND lower(tag) = lower($2) LIMIT 1), $2), $3) ON CONFLICT DO NOTHING`, [req.user, tag, id]);
    return { ok: true };
  });
  app.delete<{ Params: { id: string }; Body: { tag?: string } }>("/library/:id/tags", async (req) => {
    await rows(`DELETE FROM tags WHERE user_id = $1 AND document_id = $2 AND tag = $3`, [req.user, Number(req.params.id) || 0, String(req.body?.tag ?? "")]);
    return { ok: true };
  });

  // Everything that matches the filters on the library page, because a large library is not sorted one document at a time.
  app.post<{ Querystring: Filters; Body: { tag?: string } }>("/tags/add", async (req, reply) => {
    const tag = tagName(req.body?.tag);
    if (!tag) return reply.code(400).send({ error: "Give the collection a name." });
    const { where, params } = matching(req.user, req.query);
    params.push(tag);
    const added = await rows(`INSERT INTO tags (user_id, tag, document_id) SELECT $1, coalesce((SELECT tag FROM tags WHERE user_id = $1 AND lower(tag) = lower($${params.length}) LIMIT 1), $${params.length}), d.id
      FROM documents d WHERE ${where} ON CONFLICT DO NOTHING RETURNING document_id`, params);
    return { added: added.length };
  });

  // An empty new name removes the collection. The documents stay in the library.
  app.post<{ Body: { from?: string; to?: string } }>("/tags/rename", async (req) => {
    const from = String(req.body?.from ?? ""), to = tagName(req.body?.to);
    if (to && to !== from) await rows(`INSERT INTO tags (user_id, tag, document_id, added_at) SELECT user_id, $3, document_id, added_at FROM tags WHERE user_id = $1 AND tag = $2 ON CONFLICT DO NOTHING`, [req.user, from, to]);
    if (to !== from) await rows(`DELETE FROM tags WHERE user_id = $1 AND tag = $2`, [req.user, from]);
    return { ok: true };
  });
}
