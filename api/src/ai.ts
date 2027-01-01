// Forwards to the Python service with the verified user and the request id attached, and serves the quality page.
// Every call to the Python service has a time limit, and a failure is logged once and answered with a code.
import { Readable } from "node:stream";
import type { FastifyInstance, FastifyReply, FastifyRequest } from "fastify";
import { deviceOf } from "./account.ts";
import { rows, VISIBLE } from "./db.ts";
import { scrub } from "./log.ts";

/** The test searches that QUALITY_LEAVE_OUT names, as from/to in ISO time. The same rule as `left_out` in ai/bookhound/measures.py. A part that can not be read leaves nothing out. */
export const spans = (text: string): [Date[], Date[]] => {
  const good = text.split(",").map((s) => s.split("/").map((x) => new Date(x.trim()))).filter((s) => s.length === 2 && s[0] < s[1]);
  return [good.map((s) => s[0]), good.map((s) => s[1])];
};
const LEAVE_OUT = spans(process.env.QUALITY_LEAVE_OUT ?? "");
const TESTED = "EXISTS (SELECT 1 FROM unnest($2::timestamptz[], $3::timestamptz[]) AS t(a, b) WHERE created_at >= a AND created_at < b)";
export const AI_URL = process.env.AI_URL ?? "http://127.0.0.1:8000";
const TIMEOUT = 60_000, POLL_TIMEOUT = 5_000;

/** The headers every call to the Python service carries. The key is the one the desktop app shares with it. */
export const aiHeaders = (req: FastifyRequest) => ({ "content-type": "application/json", "x-user": req.user, "x-local-key": process.env.LOCAL_KEY ?? "", "x-request-id": req.id, "x-device": deviceOf(String(req.headers["user-agent"] ?? "")) });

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
  app.get("/personas", forward(() => "/personas", { timeout: POLL_TIMEOUT })); // whether the interview coach is on
  app.get("/preferences", forward(() => "/preferences", { timeout: POLL_TIMEOUT })); // how this reader likes to be answered
  app.put("/preferences", { bodyLimit: 16_000 }, forward(() => "/preferences", { timeout: POLL_TIMEOUT }));
  app.post("/preferences/try", { bodyLimit: 32_000 }, forward(() => "/preferences/try"));
  app.post("/names/check", { bodyLimit: 16_000 }, forward(() => "/names/check", { timeout: POLL_TIMEOUT })); // while a question is written
  app.get<{ Params: { id: string } }>("/runs/:id/live", forward((r) => `/runs/${encodeURIComponent(r.params.id)}/live`));
  app.post<{ Params: { id: string } }>("/runs/:id/stop", forward((r) => `/runs/${encodeURIComponent(r.params.id)}/stop`));
  app.post<{ Params: { id: string } }>("/conversations/:id/close", forward((r) => `/conversations/${encodeURIComponent(r.params.id)}/close`, { timeout: POLL_TIMEOUT })); // the reader left it
  app.get("/health", forward(() => "/health"));
  app.get("/ingestion/stats", forward((r) => `/ingestion/stats?storage=${r.owner}`)); // sizes on the disk are the owner's business
  app.get("/ingestion/flow", forward(() => "/ingestion/flow"));
  app.get("/quality/scorecard", forward(() => "/quality/scorecard")); // the values are the reader's own, or of a test
  app.get<{ Querystring: { state?: string; q?: string; offset?: string } }>("/ingestion/books", forward((r) => `/ingestion/books?${new URLSearchParams({ state: String(r.query.state ?? ""), q: String(r.query.q ?? "").slice(0, 200), offset: String(Math.max(0, Number(r.query.offset) || 0)) })}`));
  app.get("/recommend", forward(() => "/recommend"));
  app.get<{ Params: { id: string } }>("/similar/:id", forward((r) => `/similar/${Number(r.params.id) || 0}`));
  app.post<{ Params: { name: string } }>("/collections/:name", forward((r) => `/collections/${encodeURIComponent(r.params.name)}`));

  // One row stands for every search with the same words, so it carries the id of the last one.
  const LAST_ID = "(array_agg(id ORDER BY created_at DESC))[1] AS id";
  app.get("/quality", async (req) => {
    const [[search], evals, stages, missed, queries, decisions, failed, reports] = await Promise.all([
      // zero and clicks are counts beside the rates, so a percentage of 50 searches is never shown alone.
      rows(`SELECT count(*)::int AS searches, count(*) FILTER (WHERE results = 0)::int AS zero, count(*) FILTER (WHERE clicked_rank IS NOT NULL)::int AS clicks,
                   avg((results = 0)::int)::float AS zero_rate, avg((clicked_rank IS NOT NULL)::int)::float AS click_rate,
                   avg(CASE WHEN clicked_rank IS NULL THEN 0 ELSE 1.0 / clicked_rank END)::float AS click_mrr,
                   percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50, percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95,
                   (SELECT count(*)::int FROM searches WHERE user_id = $1 AND created_at > now() - interval '30 days' AND ${TESTED}) AS left_out
            FROM searches WHERE user_id = $1 AND created_at > now() - interval '30 days' AND NOT ${TESTED}`, [req.user, ...LEAVE_OUT]),
      rows(`SELECT DISTINCT ON (suite) suite, config, metrics, failures, created_at FROM eval_runs ORDER BY suite, id DESC`),
      rows(`SELECT d.stage, count(*)::int AS n FROM documents d WHERE ${VISIBLE} GROUP BY 1`, [req.user]),
      rows(`SELECT ${LAST_ID}, query, count(*)::int AS n, max(results) AS results FROM searches WHERE user_id = $1 AND created_at > now() - interval '30 days' AND NOT ${TESTED}
            GROUP BY query HAVING bool_and(clicked_rank IS NULL) ORDER BY max(results) = 0 DESC, 2 DESC LIMIT 50`, [req.user, ...LEAVE_OUT]),
      rows(`SELECT ${LAST_ID}, query, count(*)::int AS n, count(*) FILTER (WHERE clicked_rank IS NOT NULL)::int AS clicks, max(results) AS results, max(created_at) AS last
            FROM searches WHERE user_id = $1 AND created_at > now() - interval '30 days' AND NOT ${TESTED} GROUP BY query ORDER BY 2 DESC, 1 LIMIT 20`, [req.user, ...LEAVE_OUT]),
      rows(`SELECT kind, count(*)::int AS n, avg(accepted::int)::float AS accepted, avg(((probability >= 0.5) = final)::int) FILTER (WHERE NOT accepted AND final IS NOT NULL)::float AS agreement
            FROM decisions WHERE created_at > now() - interval '30 days' GROUP BY 1`),
      rows(`SELECT d.id, d.title, d.error, d.failed_stage, d.attempts, d.updated_at FROM documents d WHERE ${VISIBLE} AND d.stage = 'failed' ORDER BY d.updated_at DESC LIMIT 50`, [req.user]),
      // "no permission" is folded in here. Shown separately it would confirm that a hidden document exists. Reports are the reader's own.
      rows(`SELECT CASE cause WHEN 'no permission' THEN 'not in the library' ELSE cause END AS cause, count(*)::int AS reported, count(fixed_at)::int AS fixed FROM search_reports WHERE user_id = $1 GROUP BY 1 ORDER BY 2 DESC`, [req.user]),
    ]);
    // The last identification check names up to 20 documents per fault, for anyone, so only the ones this reader may see are sent.
    // The run itself is sent without its documents and failures: those hold titles of documents this reader may not open.
    const check = evals.find((e: any) => e.suite === "identification"), named: Record<string, number[]> = check?.config.documents ?? {};
    const ids = [...new Set(Object.values(named).flat())];
    const visible = ids.length ? await rows(`SELECT d.id, d.title FROM documents d WHERE ${VISIBLE} AND d.id = ANY($2::bigint[])`, [req.user, ids]) : [];
    const titles = new Map(visible.map((d: any) => [d.id, d.title]));
    const examples = Object.fromEntries(Object.entries(named).map(([fault, list]) => [fault, list.map(Number).filter((id) => titles.has(id)).map((id) => ({ id, title: titles.get(id) }))]));
    const safe = evals.map(({ config, failures, ...rest }: any) => {
      const kept = { ...(config ?? {}) };
      delete kept.documents;
      // The questions a search or an answer missed, and why. Titles and answer text stay on the server.
      const misses = (failures ?? []).map((f: any) => ({ question: f.question, cause: f.cause ?? null, rank: f.rank ?? null }));
      return { ...rest, config: kept, failures: rest.suite === "retrieval" || rest.suite === "answers" ? misses : [] };
    });
    return { search, evals: safe, stages, missed, queries, decisions, failed, reports, examples, checked_at: check?.created_at ?? null };
  });

  // The search test run after run, oldest first. Only the keys named here leave the server, and the question-by-question
  // results are not selected at all: a question is shown by its number, and its words never leave the library.
  const PROGRESS_KEYS = ["app", "commit", "embedding", "library", "set", "run", "search", "passages", "halves", "method"];
  app.get("/quality/progress", async () => {
    const runs = await rows(`SELECT id, config, metrics, created_at FROM eval_runs WHERE suite = 'progress' ORDER BY created_at, id`);
    return {
      runs: runs.map((r: any) => ({
        id: Number(r.id), at: r.created_at,
        config: Object.fromEntries(PROGRESS_KEYS.filter((k) => k in (r.config ?? {})).map((k) => [k, r.config[k]])),
        metrics: r.metrics,
      })),
    };
  });
}
