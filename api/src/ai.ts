// Forwards to the Python service with the verified user and the request id attached, and serves the quality page.
// Every call to the Python service has a time limit, and a failure is logged once and answered with a code.
import { Readable } from "node:stream";
import type { FastifyInstance, FastifyReply, FastifyRequest } from "fastify";
import { rows, VISIBLE } from "./db.ts";
import { scrub } from "./log.ts";

export const AI_URL = process.env.AI_URL ?? "http://127.0.0.1:8000";
const TIMEOUT = 60_000, POLL_TIMEOUT = 5_000;

/** The headers every call to the Python service carries. The key is the one the desktop app shares with it. */
export const aiHeaders = (req: FastifyRequest) => ({ "content-type": "application/json", "x-user": req.user, "x-local-key": process.env.LOCAL_KEY ?? "", "x-request-id": req.id });

/** One call to the Python service, answered as JSON. A failure is logged and comes back as status 503, never as a thrown error. */
export async function aiJson(req: FastifyRequest, path: string, timeout = POLL_TIMEOUT, method = "GET"): Promise<{ ok: boolean; status: number; data: any }> {
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), timeout), started = Date.now();
  try {
    const res = await fetch(AI_URL + path, { method, headers: aiHeaders(req), signal: ctl.signal });
    return { ok: res.ok, status: res.status, data: await res.json().catch(() => null) };
  } catch (e) {
    unreachable(req, path, e, started);
    return { ok: false, status: 503, data: null };
  } finally { clearTimeout(timer); }
}

const lastWarned = new Map<string, number>();

/** Logs why the Python service did not answer. A time limit and a refused connection are different faults.
 *  The Add page asks every few seconds, so a warning is written once a minute per route and the rest are debug lines. */
function unreachable(req: FastifyRequest, path: string, e: unknown, started: number) {
  const timedOut = (e as Error)?.name === "AbortError";
  const cause = (e as { cause?: { code?: string } })?.cause?.code ?? (e as { code?: string })?.code ?? "";
  const route = path.split("?")[0], now = Date.now();  // the time a request took is in ms
  const write = now - (lastWarned.get(route) ?? 0) >= 60_000 ? "warn" : "debug";
  if (write === "warn") lastWarned.set(route, now);
  req.log[write]({ event: timedOut ? "upstream.timeout" : "upstream.unreachable", component: "ai", route, method: req.method,
    code: timedOut ? "AI_TIMEOUT" : "AI_UNREACHABLE", ms: Date.now() - started, detail: cause || scrub((e as Error)?.message ?? "") });
}

export const forward = (path: (req: any) => string, opts: { timeout?: number } = {}) => async (req: FastifyRequest, reply: FastifyReply) => {
  const left = new AbortController(), timeout = opts.timeout ?? TIMEOUT, started = Date.now();
  let gone = false, timedOut = false;
  // Closing the tab ends this request. An answer is made to the end all the same, and a reloaded page reads along at /runs/:id/live. The time limit is for the start of the reply only: an answer or a download is a stream that may run for minutes.
  reply.raw.on("close", () => { gone = true; left.abort(); clearTimeout(timer); });
  const timer = setTimeout(() => { timedOut = true; left.abort(); }, timeout);
  let res: Response;
  try {
    res = await fetch(AI_URL + path(req), {
      method: req.method,
      headers: aiHeaders(req),
      body: req.method === "GET" ? undefined : JSON.stringify(req.body),
      signal: left.signal,
    });
    clearTimeout(timer);
  } catch (e) {
    clearTimeout(timer);
    if (gone) return reply;
    unreachable(req, path(req), e, started);
    return timedOut || (e as Error)?.name === "AbortError"
      ? reply.code(504).send({ error: "The search service took too long to answer. Try again.", code: "AI_TIMEOUT", request_id: req.id })
      : reply.code(503).send({ error: "Search is not running. Start the ai service.", code: "AI_UNREACHABLE", request_id: req.id });
  }
  reply.code(res.status).header("content-type", res.headers.get("content-type") ?? "application/json").header("cache-control", res.headers.get("cache-control") ?? "no-cache");
  for (const h of ["content-security-policy", "x-content-type-options"]) if (res.headers.has(h)) reply.header(h, res.headers.get(h)!);
  return reply.send(res.body ? Readable.fromWeb(res.body as any) : null);
};

export async function ai(app: FastifyInstance) {
  app.post("/search", forward(() => "/search"));
  app.post("/diagnose", forward(() => "/diagnose"));
  app.get<{ Params: { id: string; page: string } }>("/epub/:id/:page", forward((r) => `/epub/${Number(r.params.id) || 0}/${Number(r.params.page) || 0}`));
  app.get<{ Params: { id: string }; Querystring: { name?: string } }>("/epub/:id/image", forward((r) => `/epub/${Number(r.params.id) || 0}/image?name=${encodeURIComponent(r.query.name ?? "")}`));
  app.post("/ask", forward(() => "/ask"));
  app.get<{ Params: { id: string } }>("/runs/:id/live", forward((r) => `/runs/${encodeURIComponent(r.params.id)}/live`));
  app.post<{ Params: { id: string } }>("/runs/:id/stop", forward((r) => `/runs/${encodeURIComponent(r.params.id)}/stop`));
  app.get("/health", forward(() => "/health"));
  app.get("/ingestion/stats", forward((r) => `/ingestion/stats?storage=${r.owner}`)); // sizes on the disk are the owner's business
  app.get("/ingestion/graphs", forward(() => "/ingestion/graphs"));
  app.get<{ Querystring: { state?: string; q?: string; offset?: string } }>("/ingestion/books", forward((r) => `/ingestion/books?${new URLSearchParams({ state: String(r.query.state ?? ""), q: String(r.query.q ?? "").slice(0, 200), offset: String(Math.max(0, Number(r.query.offset) || 0)) })}`));
  app.get("/recommend", forward(() => "/recommend"));
  app.get<{ Params: { id: string } }>("/similar/:id", forward((r) => `/similar/${Number(r.params.id) || 0}`));
  app.post<{ Params: { name: string } }>("/collections/:name", forward((r) => `/collections/${encodeURIComponent(r.params.name)}`));

  app.get("/quality", async (req) => {
    const [[search], evals, stages, missed, decisions, failed, reports] = await Promise.all([
      rows(`SELECT count(*)::int AS searches, avg((results = 0)::int)::float AS zero_rate, avg((clicked_rank IS NOT NULL)::int)::float AS click_rate,
                   avg(CASE WHEN clicked_rank IS NULL THEN 0 ELSE 1.0 / clicked_rank END)::float AS click_mrr,
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50, percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95
            FROM searches WHERE user_id = $1 AND created_at > now() - interval '30 days'`, [req.user]),
      rows(`SELECT DISTINCT ON (suite) suite, config, metrics, failures, created_at FROM eval_runs ORDER BY suite, id DESC`),
      rows(`SELECT stage, count(*)::int AS n FROM documents GROUP BY 1`),
      rows(`SELECT query, count(*)::int AS n, max(results) AS results FROM searches WHERE user_id = $1 AND created_at > now() - interval '30 days'
            GROUP BY query HAVING bool_and(clicked_rank IS NULL) ORDER BY max(results) = 0 DESC, 2 DESC LIMIT 8`, [req.user]),
      rows(`SELECT kind, count(*)::int AS n, avg(accepted::int)::float AS accepted, avg(((probability >= 0.5) = final)::int) FILTER (WHERE NOT accepted AND final IS NOT NULL)::float AS agreement
            FROM decisions WHERE created_at > now() - interval '30 days' GROUP BY 1`),
      rows(`SELECT d.id, d.title, d.error FROM documents d WHERE ${VISIBLE} AND d.stage = 'failed' ORDER BY d.updated_at DESC LIMIT 8`, [req.user]),
      // "no permission" is folded in here. Shown separately it would confirm that a hidden document exists.
      rows(`SELECT CASE cause WHEN 'no permission' THEN 'not in the library' ELSE cause END AS cause, count(*)::int AS reported, count(fixed_at)::int AS fixed FROM search_reports GROUP BY 1 ORDER BY 2 DESC`),
    ]);
    return { search, evals, stages, missed, decisions, failed, reports };
  });
}
