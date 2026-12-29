// Catalogue: browse, facets, one document, its file, its cover, corrections and collection rules.
import { createReadStream } from "node:fs";
import { stat } from "node:fs/promises";
import { extname, join } from "node:path";
import type { FastifyInstance } from "fastify";
import { aiJson } from "./ai.ts";
import { rows, VISIBLE } from "./db.ts";

export const CARD = `d.id, d.title, d.doc_type, d.authors, d.year, d.topics, d.summary, d.page_count, d.collection, d.stage`;
const TYPES = ["book", "paper", "article", "report", "slides", "email", "other"];
const MIME: Record<string, string> = { ".pdf": "application/pdf", ".epub": "application/epub+zip", ".html": "text/plain; charset=utf-8", ".htm": "text/plain; charset=utf-8" };

export type Filters = { type?: string; topic?: string; collection?: string; format?: string; tag?: string; q?: string };
// The last document of a page is the bookmark for the next one, whatever the order. OFFSET gets slower with every page, this does not.
const SORTS: Record<string, { by: string; next: string }> = {
  newest: { by: "d.id DESC", next: "d.id < ?" },
  // When a book could first be searched, as the notifications tell it. Books that are still being read come last.
  ready: { by: "coalesce(d.ready_at, '-infinity') DESC, d.id DESC", next: "(coalesce(d.ready_at, '-infinity'), d.id) < (SELECT coalesce(ready_at, '-infinity'), id FROM documents WHERE id = ?)" },
  title: { by: "lower(d.title), d.id", next: "(lower(d.title), d.id) > (SELECT lower(title), id FROM documents WHERE id = ?)" },
  year: { by: "coalesce(d.year, 0) DESC, d.id DESC", next: "(coalesce(d.year, 0), d.id) < (SELECT coalesce(year, 0), id FROM documents WHERE id = ?)" },
};
/** The filters of the library page as SQL, always with the permission rule. $1 is the user. */
export function matching(user: string, { type, topic, collection, format, tag, q }: Filters) {
  const params: unknown[] = [user], where = [VISIBLE];
  const add = (sql: string, v: unknown) => where.push(sql.replace("?", `$${params.push(v)}`));
  if (type) add("d.doc_type = ?", type);
  if (topic) add("? = ANY(d.topics)", topic);
  if (collection) add("d.collection = ?", collection);
  if (format) add("d.file_ext = ?", `.${format}`);
  if (tag) add("EXISTS (SELECT 1 FROM tags t WHERE t.document_id = d.id AND t.user_id = $1 AND t.tag = ?)", tag);
  if (q) add("d.title ILIKE ?", `%${q.replace(/[%_\\]/g, "\\$&")}%`);
  return { where: where.join(" AND "), params };
}

export async function library(app: FastifyInstance) {
  app.get<{ Querystring: Filters & { after?: string; sort?: string } }>("/library", async (req) => {
    const { where: filters, params: filterParams } = matching(req.user, req.query);
    const after = Number(req.query.after) || 0, sort = Object.hasOwn(SORTS, req.query.sort ?? "") ? SORTS[req.query.sort!] : SORTS.newest;
    const items = await rows(`SELECT ${CARD} FROM documents d WHERE ${filters}${after ? ` AND ${sort.next.replace("?", `$${filterParams.length + 1}`)}` : ""} ORDER BY ${sort.by} LIMIT 48`, after ? [...filterParams, after] : filterParams);
    const read = new Map((await rows(`SELECT DISTINCT ON (document_id) document_id, page_no FROM events WHERE user_id = $1 AND kind = 'read' AND document_id = ANY($2) ORDER BY document_id, id DESC`,
      [req.user, items.map((d) => d.id)])).map((r) => [r.document_id, r.page_no]));
    const marks = new Map((await rows(`SELECT document_id, mark FROM reading_marks WHERE user_id = $1 AND document_id = ANY($2)`, [req.user, items.map((d) => d.id)])).map((r) => [r.document_id, r.mark]));
    for (const d of items) { d.last_page = read.get(d.id) ?? null; d.mark = marks.get(d.id) ?? null; }
    if (after) return { items };
    const [types, topics, collections] = await Promise.all([
      rows(`SELECT d.doc_type AS name, count(*)::int AS n FROM documents d WHERE ${filters} GROUP BY 1 ORDER BY 2 DESC`, filterParams),
      rows(`SELECT t AS name, count(*)::int AS n FROM documents d, unnest(d.topics) t WHERE ${filters} GROUP BY 1 ORDER BY 2 DESC`, filterParams),
      rows(`SELECT d.collection AS name, count(*)::int AS n FROM documents d WHERE ${filters} GROUP BY 1 ORDER BY 2 DESC`, filterParams),
    ]);
    return { items, facets: { types, topics, collections }, total: types.reduce((a, t) => a + t.n, 0) };
  });

  const find = async (user: string, id: string) => {
    const [d] = await rows(`SELECT ${CARD}, d.path, d.file_ext, d.publisher, d.identifiers, d.outline, d.type_source, d.type_confidence, d.type_evidence, d.error
                            FROM documents d WHERE ${VISIBLE} AND d.id = $2`, [user, Number(id) || 0]);
    if (!d) throw Object.assign(new Error("No such document"), { statusCode: 404 });
    return d;
  };

  app.get<{ Params: { id: string } }>("/library/:id", async (req) => {
    const { path, ...d } = await find(req.user, req.params.id);
    const [last] = await rows(`SELECT page_no FROM events WHERE user_id = $1 AND document_id = $2 AND kind = 'read' ORDER BY id DESC LIMIT 1`, [req.user, d.id]);
    const [mark] = await rows(`SELECT mark FROM reading_marks WHERE user_id = $1 AND document_id = $2`, [req.user, d.id]);
    const tags = await rows(`SELECT tag FROM tags WHERE user_id = $1 AND document_id = $2 ORDER BY lower(tag)`, [req.user, d.id]);
    return { ...d, last_page: last?.page_no ?? null, mark: mark?.mark ?? null, tags: tags.map((t) => t.tag) };
  });

  // A correction is also a label: evals compare it with what the pipeline predicted.
  app.patch<{ Params: { id: string }; Body: { doc_type?: string; title?: string } }>("/library/:id", async (req, reply) => {
    const d = await find(req.user, req.params.id);
    const type = req.body.doc_type ?? d.doc_type;
    const title = (req.body.title ?? d.title).trim();
    if (!TYPES.includes(type) || !title) return reply.code(400).send({ error: "Choose a known type and keep a title" });
    await rows(`UPDATE documents SET doc_type = $1, title = $2, type_source = 'user' WHERE id = $3`, [type, title.slice(0, 500), d.id]);
    // The title and kind may be on the cover. If this fails the old cover stays, which is no reason to refuse the correction.
    await aiJson(req, `/covers/${d.id}`, 30_000, "POST"); // best effort: a failure is logged inside aiJson
    return { ok: true };
  });

  app.get<{ Params: { id: string } }>("/files/:id", async (req, reply) => {
    const d = await find(req.user, req.params.id);
    const file = await stat(d.path).catch(() => null);
    if (file?.isDirectory()) return reply.code(409).send({ error: "This book is an unpacked folder, so there is no single file to open. Read it here instead." });
    const size = file?.size ?? null;
    if (size === null) return reply.code(404).send({ error: "The file has moved. Run add-documents to find it again." });
    reply.header("Accept-Ranges", "bytes").header("Cache-Control", "private, max-age=3600").type(MIME[extname(d.path).toLowerCase()] ?? "text/plain; charset=utf-8");
    // Range requests let the reader open page 400 of a large book without downloading the whole file.
    const m = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range ?? "");
    if (!m || (!m[1] && !m[2])) return reply.header("Content-Length", size).send(createReadStream(d.path));
    const start = m[1] ? Number(m[1]) : Math.max(size - Number(m[2]), 0);
    const end = m[1] && m[2] ? Math.min(Number(m[2]), size - 1) : size - 1;
    if (start > end) return reply.code(416).header("Content-Range", `bytes */${size}`).send();
    return reply.code(206).header("Content-Range", `bytes ${start}-${end}/${size}`).header("Content-Length", end - start + 1).send(createReadStream(d.path, { start, end }));
  });

  app.get<{ Params: { id: string } }>("/covers/:id", async (req, reply) => {
    const d = await find(req.user, req.params.id);
    const file = join(process.env.DATA_DIR ?? "", "covers", `${d.id}.jpg`);
    const s = await stat(file).catch(() => null);
    if (!s) return reply.code(404).send({ error: "No cover yet" });
    // A cover can be drawn again, so the browser asks each time and is usually told that nothing changed.
    const tag = `"${s.mtimeMs.toString(36)}-${s.size}"`;
    reply.header("Cache-Control", "private, no-cache").header("ETag", tag);
    if (req.headers["if-none-match"] === tag) return reply.code(304).send();
    return reply.type("image/jpeg").send(createReadStream(file));
  });

  app.get("/collections", (req) =>
    rows(`SELECT c.name, c.ai_enabled, cardinality(c.members) AS members, count(d.id)::int AS documents
          FROM collections c LEFT JOIN documents d ON d.collection = c.name
          WHERE c.members = '{}' OR $1 = ANY(c.members) GROUP BY c.name ORDER BY c.name`, [req.user]));

  app.get("/continue", (req) =>
    rows(`SELECT * FROM (SELECT DISTINCT ON (d.id) ${CARD}, e.page_no AS last_page, e.created_at FROM events e JOIN documents d ON d.id = e.document_id
          WHERE ${VISIBLE} AND e.user_id = $1 AND e.kind = 'read' ORDER BY d.id, e.id DESC) x ORDER BY created_at DESC LIMIT 6`, [req.user]));
}
