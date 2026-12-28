// Clicks: the browser sends them in small batches, a stream or Postgres takes them, and the Activity page shows them as they land.
// Every query here filters by the reader and by VISIBLE, so the totals and the live view can not say more than the reader may know.
import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import type { FastifyInstance } from "fastify";
import { signedIn } from "./account.ts";
import { rows, VISIBLE } from "./db.ts";
import { scrub } from "./log.ts";
import { consume, forget, publish, streaming } from "./stream.ts";

type Click = { id: string; session_id: string; seq: number; ago: number; name: string; surface: string; target?: string; position?: number; document_id?: number; page_no?: number; search_id?: string };

const KEEP_DAYS = 400, BATCH = 50, OPENED = 10;
const NAMES = ["document.click", "page.click", "link.click", "button.click"];
// Codes only. A title or a typed query does not fit these patterns, and a field that is not listed is dropped before the route runs.
const code = { type: "string", pattern: "^[a-z][a-z0-9.-]{0,39}$" }, whole = { type: "integer", minimum: 1, maximum: 2 ** 31 - 1 }, uuid = { type: "string", format: "uuid" };
const CLICKS = {
  type: "object", required: ["v", "events"], additionalProperties: false,
  properties: { v: { const: 1 }, events: { type: "array", minItems: 1, maxItems: BATCH, items: {
    type: "object", required: ["id", "session_id", "seq", "ago", "name", "surface"], additionalProperties: false,
    properties: { id: uuid, session_id: uuid, seq: { ...whole, minimum: 0 }, ago: { type: "integer", minimum: 0, maximum: 86_400_000 }, name: { enum: NAMES }, surface: code,
      target: { type: "string", pattern: "^(/[a-z/:]{0,59}|[a-z][a-z.-]{0,39})$" }, position: whole, document_id: { type: "integer", minimum: 1 }, page_no: whole, search_id: uuid },
  } } },
};

const stored = new EventEmitter().setMaxListeners(0);

/** The one place that writes clicks, whether they come from the stream or straight from the browser. Running it twice changes nothing.
 *  A click on a document the reader may not open is left out, and the first click after a search is what the Quality page counts. */
async function store(user: string, received: string, events: Click[]) {
  const [{ kept }] = await rows(`WITH new AS (
      INSERT INTO clicks (user_id, id, session_id, seq, name, surface, target, position, document_id, page_no, search_id, clicked_at, received_at)
      SELECT $1, e.id, e.session_id, e.seq, e.name, e.surface, e.target, e.position, d.id, e.page_no, s.id, $2::timestamptz - make_interval(secs => e.ago / 1000.0), $2::timestamptz
      FROM jsonb_to_recordset($3::jsonb) AS e(id uuid, session_id uuid, seq int, ago int, name text, surface text, target text, position int, document_id bigint, page_no int, search_id uuid)
      LEFT JOIN documents d ON d.id = e.document_id AND ${VISIBLE} LEFT JOIN searches s ON s.id = e.search_id AND s.user_id = $1
      WHERE (e.document_id IS NULL OR d.id IS NOT NULL) AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.user_id = $1 AND a.activity_cleared_at >= $2::timestamptz)
      ORDER BY e.session_id, e.seq ON CONFLICT DO NOTHING RETURNING *),
    first AS (
      UPDATE searches s SET clicked_rank = f.position, clicked_document_id = f.document_id
      FROM (SELECT DISTINCT ON (search_id) * FROM new WHERE position IS NOT NULL AND document_id IS NOT NULL AND search_id IS NOT NULL ORDER BY search_id, seq) f
      WHERE s.id = f.search_id AND s.user_id = $1 AND s.clicked_rank IS NULL)
    SELECT count(*)::int AS kept FROM new`, [user, received, JSON.stringify(events)]);
  if (kept) stored.emit(`for ${user}`);
}

const LINE = `c.n, c.clicked_at AS at, c.name, c.surface, c.target, c.position, c.document_id, c.page_no, d.title`;
/** A reader's own clicks, without those on documents they can no longer open. */
const MINE = `FROM clicks c LEFT JOIN documents d ON d.id = c.document_id AND ${VISIBLE} WHERE c.user_id = $1 AND (c.document_id IS NULL OR d.id IS NOT NULL)`;

export async function activity(app: FastifyInstance) {
  consume<Click>((m) => store(m.user, m.received, [m.event]), (text) => app.log.warn({ event: "clicks.stream_problem", detail: scrub(text) }));
  const tidy = () => rows(`DELETE FROM clicks WHERE received_at < now() - make_interval(days => ${KEEP_DAYS})`).catch((err) => app.log.warn({ event: "clicks.tidy_failed", detail: scrub(err?.message ?? err) }));
  setTimeout(tidy, 60_000).unref(); // the Python service may still be creating the table
  setInterval(tidy, 86_400_000).unref();

  const recording = async (user: string) => (await rows(`SELECT record_activity FROM accounts WHERE user_id = $1`, [user]))[0]?.record_activity ?? true;

  // Answers after the clicks are safe in the stream or the database. The page does not wait for it.
  app.post<{ Body: { events: Click[] } }>("/clicks", { schema: { body: CLICKS }, bodyLimit: 65_536 }, async (req, reply) => {
    const on = await recording(req.user), received = new Date();
    if (on && !(await publish(req.user, received, req.body.events))) await store(req.user, received.toISOString(), req.body.events);
    return reply.code(202).send({ recording: on }); // the page stops sending when this is false
  });

  app.get("/activity", async (req) => {
    const [on, days, surfaces, rising, recent] = await Promise.all([
      recording(req.user),
      rows(`WITH mine AS (SELECT c.clicked_at::date AS day, c.document_id ${MINE} AND c.clicked_at > current_date - 29),
              pages AS (SELECT e.created_at::date AS day, count(DISTINCT (e.document_id, e.page_no))::int AS n FROM events e JOIN documents d ON d.id = e.document_id
                        WHERE ${VISIBLE} AND e.user_id = $1 AND e.kind = 'read' AND e.created_at > current_date - 29 GROUP BY 1)
            SELECT to_char(g, 'YYYY-MM-DD') AS day, count(m.day)::int AS clicks, count(DISTINCT m.document_id)::int AS documents, coalesce(max(p.n), 0)::int AS pages
            FROM generate_series(current_date - 29, current_date, interval '1 day') g LEFT JOIN mine m ON m.day = g::date LEFT JOIN pages p ON p.day = g::date GROUP BY g ORDER BY g`, [req.user]),
      rows(`SELECT c.surface, count(*)::int AS clicks, percentile_cont(0.5) WITHIN GROUP (ORDER BY c.position)::float AS position ${MINE} AND c.clicked_at > now() - interval '30 days'
            GROUP BY 1 ORDER BY 2 DESC LIMIT 8`, [req.user]),
      rows(`SELECT d.id, d.title, d.doc_type, d.authors, d.year, d.page_count, d.stage, t.score, t.this_week, t.week_before
            FROM trending($1) t JOIN documents d ON d.id = t.document_id WHERE ${VISIBLE} ORDER BY t.score DESC, d.id LIMIT 8`, [req.user]),
      rows(`SELECT ${LINE} ${MINE} ORDER BY c.n DESC LIMIT 30`, [req.user]),
    ]);
    return { recording: on, streaming: streaming(), days, surfaces, trending: rising, recent };
  });

  // The books opened last, one entry each, from the clicks alone. The words are those of the last search that led to the book in the same sitting:
  // a result opens the book's page first, and the press on Read that follows no longer carries the search.
  app.get("/activity/opened", async (req) => {
    const [on, items] = await Promise.all([
      recording(req.user),
      rows(`SELECT d.id, d.title, d.doc_type, d.authors, d.year, d.page_count, d.stage, o.clicked_at AS at, f.query, f.notebook_id
            FROM (SELECT DISTINCT ON (document_id) document_id, clicked_at, n, session_id FROM clicks
                  WHERE user_id = $1 AND document_id IS NOT NULL AND name IN ('document.click', 'page.click') ORDER BY document_id, clicked_at DESC, n DESC) o
            JOIN documents d ON d.id = o.document_id
            LEFT JOIN LATERAL (SELECT s.query, s.notebook_id FROM clicks c JOIN searches s ON s.id = c.search_id AND s.user_id = $1
                  WHERE c.user_id = $1 AND c.document_id = o.document_id AND c.session_id = o.session_id ORDER BY c.clicked_at DESC, c.n DESC LIMIT 1) f ON true
            WHERE ${VISIBLE} ORDER BY o.clicked_at DESC, o.n DESC LIMIT ${OPENED}`, [req.user]),
    ]);
    return { recording: on, items };
  });

  // Server-sent events. A stored click only wakes this up. What is sent comes from the same query as the page, so the rules can not differ.
  app.get("/activity/live", async (req, reply) => {
    const out = new PassThrough(), wake = `for ${req.user}`;
    let last = Number(req.headers["last-event-id"]) || Number((await rows(`SELECT max(n) AS n FROM clicks WHERE user_id = $1`, [req.user]))[0].n ?? 0), busy = false, again = false;
    const push = async () => {
      again = true;
      if (busy) return;
      busy = true;
      try {
        while (again) {
          again = false;
          if (!(await signedIn(req))) { out.end(); break; } // a password was set, or this session was closed
          for (const c of await rows(`SELECT ${LINE} ${MINE} AND c.n > $2 ORDER BY c.n LIMIT 100`, [req.user, last])) { last = c.n; again = true; out.write(`id: ${c.n}\ndata: ${JSON.stringify(c)}\n\n`); }
        }
      } catch { out.end(); } finally { busy = false; } // the browser connects again by itself, and says where it was
    };
    const beat = setInterval(() => out.write(": still here\n\n"), 15_000);
    reply.raw.on("close", () => { clearInterval(beat); stored.off(wake, push); out.destroy(); });
    stored.on(wake, push);
    out.write("retry: 3000\n\n");
    void push();
    return reply.type("text/event-stream").header("cache-control", "no-cache").send(out);
  });

  app.put<{ Body: { on: boolean } }>("/activity/recording", { schema: { body: { type: "object", required: ["on"], properties: { on: { type: "boolean" } } } } }, async (req) => {
    await rows(`INSERT INTO accounts (user_id, record_activity) VALUES ($1, $2) ON CONFLICT (user_id) DO UPDATE SET record_activity = $2`, [req.user, req.body.on]);
    return { recording: req.body.on };
  });

  app.get("/activity/export", async (req, reply) => reply.header("content-disposition", `attachment; filename="bookhound-activity.json"`)
    .send(await rows(`SELECT c.id, c.session_id, c.seq, ${LINE}, c.search_id ${MINE} ORDER BY c.n`, [req.user])));

  // The time is stored first, so a click that is still in the stream, or replayed from it later, is refused. Reading progress is a separate choice.
  app.delete<{ Querystring: { reading?: string } }>("/activity", async (req) => {
    await rows(`INSERT INTO accounts (user_id, activity_cleared_at) VALUES ($1, $2) ON CONFLICT (user_id) DO UPDATE SET activity_cleared_at = $2`, [req.user, new Date()]);
    await forget(req.user);
    const [gone] = await rows(`WITH c AS (DELETE FROM clicks WHERE user_id = $1 RETURNING 1), e AS (DELETE FROM events WHERE user_id = $1 AND ($2 OR kind <> 'read') RETURNING 1),
        s AS (UPDATE searches SET clicked_rank = NULL, clicked_document_id = NULL WHERE user_id = $1 AND clicked_rank IS NOT NULL)
      SELECT (SELECT count(*) FROM c)::int AS clicks, (SELECT count(*) FROM e)::int AS events`, [req.user, req.query.reading === "1"]);
    return gone;
  });
}
