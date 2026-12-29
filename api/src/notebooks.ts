// Notebooks, and the list of earlier questions and searches.
import type { FastifyInstance } from "fastify";
import { rows, VISIBLE } from "./db.ts";

const missing = (what: string) => Object.assign(new Error(`No such ${what}`), { statusCode: 404 });
const id = (x: unknown) => { const n = Number(x); return Number.isSafeInteger(n) && n > 0 ? n : 0; };

export async function notebooks(app: FastifyInstance) {
  const own = async (user: string, notebook: string) => {
    const [n] = await rows(`SELECT id, name, description FROM notebooks WHERE user_id = $1 AND id = $2`, [user, id(notebook)]);
    if (!n) throw missing("notebook");
    return n;
  };

  // With ?document it also says which notebooks already hold that document.
  app.get<{ Querystring: { document?: string } }>("/notebooks", (req) =>
    rows(`SELECT n.id, n.name, n.description, count(d.id)::int AS documents, coalesce(bool_or(d.id = $2), false) AS has
          FROM notebooks n LEFT JOIN notebook_documents x ON x.notebook_id = n.id LEFT JOIN documents d ON d.id = x.document_id AND ${VISIBLE}
          WHERE n.user_id = $1 GROUP BY n.id ORDER BY n.created_at DESC`, [req.user, id(req.query.document)]));

  type Edit = { name?: string; description?: string };
  const fields = (b: Edit | undefined) => {
    const name = String(b?.name ?? "").trim().slice(0, 80);
    if (!name) throw Object.assign(new Error("Give the notebook a name."), { statusCode: 400 });
    return [name, String(b?.description ?? "").trim().slice(0, 300)];
  };
  app.post<{ Body: Edit }>("/notebooks", async (req) =>
    (await rows(`INSERT INTO notebooks (user_id, name, description) VALUES ($1, $2, $3) RETURNING id, name, description`, [req.user, ...fields(req.body)]))[0]);
  app.patch<{ Params: { id: string }; Body: Edit }>("/notebooks/:id", async (req) => {
    const n = await own(req.user, req.params.id);
    await rows(`UPDATE notebooks SET name = $2, description = $3 WHERE id = $1`, [n.id, ...fields(req.body)]);
    return { ok: true };
  });
  app.delete<{ Params: { id: string } }>("/notebooks/:id", async (req) => {
    await rows(`DELETE FROM notebooks WHERE user_id = $1 AND id = $2`, [req.user, id(req.params.id)]);
    return { ok: true };
  });

  app.get<{ Params: { id: string } }>("/notebooks/:id", async (req) => {
    const n = await own(req.user, req.params.id);
    const items = await rows(`SELECT d.id, d.title, d.doc_type, d.authors, d.year, d.topics, d.summary, d.page_count, d.collection, d.stage
      FROM notebook_documents x JOIN documents d ON d.id = x.document_id WHERE ${VISIBLE} AND x.notebook_id = $2 ORDER BY x.added_at DESC, d.id`, [req.user, n.id]);
    return { ...n, items };
  });
  app.put<{ Params: { id: string; document: string } }>("/notebooks/:id/documents/:document", async (req) => {
    const n = await own(req.user, req.params.id);
    const [d] = await rows(`SELECT d.id FROM documents d WHERE ${VISIBLE} AND d.id = $2`, [req.user, id(req.params.document)]);
    if (!d) throw missing("document");
    await rows(`INSERT INTO notebook_documents (notebook_id, document_id) VALUES ($1, $2) ON CONFLICT DO NOTHING`, [n.id, d.id]);
    return { ok: true };
  });
  app.delete<{ Params: { id: string; document: string } }>("/notebooks/:id/documents/:document", async (req) => {
    const n = await own(req.user, req.params.id);
    await rows(`DELETE FROM notebook_documents WHERE notebook_id = $1 AND document_id = $2`, [n.id, id(req.params.document)]);
    return { ok: true };
  });

  // One row per conversation, named after its first question, and one per distinct search. A practice begins with a reply, so it is named after the question that was asked.
  app.get<{ Querystring: { limit?: string } }>("/recent", (req) =>
    rows(`SELECT * FROM (
        SELECT 'ask' AS kind, r.id::text AS id, CASE WHEN r.made_with->>'persona' = 'interviewer' THEN coalesce(jsonb_path_query_first(r.steps, '$[*].reply_to') #>> '{}', r.question) ELSE r.question END AS text, t.at, r.pinned, r.notebook_id
        FROM (SELECT coalesce(thread_id, id) AS id, max(created_at) AS at FROM agent_runs WHERE user_id = $1 GROUP BY 1) t JOIN agent_runs r ON r.id = t.id
        UNION ALL
        SELECT 'search', query, query, max(created_at), bool_or(pinned), notebook_id FROM searches WHERE user_id = $1 GROUP BY query, notebook_id
      ) x ORDER BY pinned DESC, at DESC LIMIT $2`, [req.user, Math.min(id(req.query.limit) || 30, 300)]));

  type Item = { kind: "ask" | "search"; id: string; notebook_id?: number | null; pinned?: boolean };
  const change = (ask: string, search: string) => async (user: string, b: Item, extra: unknown[] = []) => {
    if (b?.kind === "ask" && /^[\da-f-]{36}$/i.test(b.id)) await rows(`${ask} WHERE user_id = $1 AND (id = $2 OR thread_id = $2)`, [user, b.id, ...extra]);
    else if (b?.kind === "search") await rows(`${search} WHERE user_id = $1 AND query = $2 AND notebook_id IS NOT DISTINCT FROM $${3 + extra.length}::bigint`, [user, String(b.id), ...extra, b.notebook_id ?? null]);
    return { ok: true };
  };
  const pin = change(`UPDATE agent_runs SET pinned = $3`, `UPDATE searches SET pinned = $3`);
  const forget = change(`DELETE FROM agent_runs`, `DELETE FROM searches`);
  app.post<{ Body: Item }>("/recent/pin", (req) => pin(req.user, req.body, [!!req.body?.pinned]));
  app.post<{ Body: Item }>("/recent/remove", (req) => forget(req.user, req.body));

  // A saved conversation. An answer that used a document this reader can no longer open is left out, because its sources quote that document.
  app.get<{ Params: { id: string } }>("/threads/:id", async (req) => {
    if (!/^[\da-f-]{36}$/i.test(req.params.id)) throw missing("conversation");
    const runs = await rows(`SELECT r.id, r.question, r.answer, r.answer_blocks, r.sources, r.steps, r.checks, r.latency_ms, r.notebook_id, r.feedback, coalesce(r.made_with->>'asked_by', r.made_with->>'persona') AS persona,
        EXISTS (SELECT 1 FROM jsonb_array_elements(r.sources) s WHERE NOT EXISTS (SELECT 1 FROM documents d WHERE d.id = (s->>'document_id')::bigint AND ${VISIBLE}))
        OR EXISTS (SELECT 1 FROM jsonb_path_query(r.answer_blocks, '$[*].items[*].document_id') b WHERE NOT EXISTS (SELECT 1 FROM documents d WHERE d.id = (b #>> '{}')::bigint AND ${VISIBLE}))
        OR EXISTS (SELECT 1 FROM jsonb_path_query(r.steps, '$[*].choices[*].books[*].id') b WHERE NOT EXISTS (SELECT 1 FROM documents d WHERE d.id = (b #>> '{}')::bigint AND ${VISIBLE}))
        OR EXISTS (SELECT 1 FROM jsonb_path_query(r.steps, '$[*].exercise.points[*].documents[*]') b WHERE NOT EXISTS (SELECT 1 FROM documents d WHERE d.id = (b #>> '{}')::bigint AND ${VISIBLE})) AS hidden
      FROM agent_runs r WHERE r.user_id = $1 AND (r.id = $2 OR r.thread_id = $2) ORDER BY r.created_at`, [req.user, req.params.id]);
    if (!runs.length) throw missing("conversation");
    return runs.map(({ hidden, ...r }) => (hidden ? { ...r, answer: "This answer used a document that is no longer in your library, so it can not be shown.", answer_blocks: null, sources: [], steps: [], checks: { answered: false, claims: 0, unsupported: [] } } : r));
  });
}
