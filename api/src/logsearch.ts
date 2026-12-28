// The Logs page: a search of the service logs held in OpenSearch. Owner only, like the Services page.
// The api reads the shipper's status file for how far behind the logs are, and asks OpenSearch for every answer.
// Off unless LOG_SEARCH is on. When OpenSearch or the shipper is not answering, the answer says so, and nothing is guessed.
import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import type { FastifyInstance, FastifyReply, FastifyRequest } from "fastify";
import { DATA } from "./services/components.ts";
import { buildAround, buildSearch, encodeCursor, parseQuery, QueryError, RANGES, SORTS, type Sort } from "./logsearch/query.ts";

export type LogSearchOptions = { fetch?: typeof fetch; now?: () => number; dataDir?: string; enabled?: boolean; url?: string; days?: number };

// The one prefix that Bookhound writes, shared with the shipper. The alias of the daily indices has the same name.
export const INDEX: string = JSON.parse(readFileSync(new URL("../../ai/bookhound/logsearch/contract.json", import.meta.url), "utf8")).prefix;
const TIMEOUT_MS = 5000, PROBE_MS = 1500;
const STALE_MS = 60_000; // the shipper writes its status every few seconds, so an older one means it has stopped
const BEHIND_MS = 60_000; // lines that wait longer than this are shown as behind

type Hit = { _id: string; _score: number | null; _source: Record<string, any>; highlight?: Record<string, string[]>; sort?: (number | string)[] };
type Shipper = { checked_at?: string; last_ok_at?: string; last_error?: { code: string; at: string } | null; pending_bytes?: number; pending_since?: string | null; newest_shipped?: string; totals?: Record<string, number>; last_prune_at?: string; days?: number };

/** A call to OpenSearch that did not answer in time, or at all. Anything else comes back as a status and a body. */
class Unreachable extends Error {}

export function logSearchPlugin(opts: LogSearchOptions = {}) {
  return async function logsearch(app: FastifyInstance) {
    const fetchFn = opts.fetch ?? fetch;
    const now = opts.now ?? (() => Date.now());
    const url = (opts.url ?? process.env.OPENSEARCH_URL ?? "http://127.0.0.1:9200").replace(/\/$/, "");
    const enabled = opts.enabled ?? /^(on|true|1|yes)$/i.test(process.env.LOG_SEARCH ?? "");
    const days = opts.days ?? clampDays(process.env.LOG_SEARCH_DAYS);
    const statusFile = join(opts.dataDir ?? DATA, "logsearch", "shipper.json");

    async function call(method: string, path: string, body?: unknown, ms = TIMEOUT_MS) {
      let res: Response;
      try {
        res = await fetchFn(url + path, { method, headers: body ? { "content-type": "application/json" } : undefined, body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(ms), cache: "no-store" });
      } catch {
        throw new Unreachable("OpenSearch did not answer");
      }
      const json = await res.json().catch(() => null);
      return { status: res.status, json };
    }

    async function shipperStatus(t: number): Promise<{ state: string; detail: string; behind_seconds: number | null } & Shipper> {
      let raw: Shipper | null = null;
      try { raw = JSON.parse(await readFile(statusFile, "utf8")).status ?? null; } catch { raw = null; }
      if (!raw?.checked_at) return { state: "unknown", detail: "The shipper has not reported yet. Start the ship-logs service.", behind_seconds: null };
      const age = t - Date.parse(raw.checked_at);
      if (age > STALE_MS) return { ...raw, state: "stopped", detail: `The shipper has not reported for ${Math.round(age / 60_000)} minutes. Check its service.`, behind_seconds: null };
      if (raw.last_error) return { ...raw, state: "waiting", detail: "OpenSearch is not answering. The lines stay in their files and are sent when it returns.", behind_seconds: pendingFor(raw, t) };
      const behind = pendingFor(raw, t);
      if (raw.pending_bytes && behind !== null && behind * 1000 > BEHIND_MS) return { ...raw, state: "behind", detail: `Lines have waited ${Math.round(behind / 60)} minutes to be sent.`, behind_seconds: behind };
      return { ...raw, state: "current", detail: "Every line written so far has been sent.", behind_seconds: behind };
    }

    /** How long the oldest waiting line has waited, in seconds, or null when nothing waits. */
    const pendingFor = (s: Shipper, t: number) => (s.pending_bytes && s.pending_since ? Math.max(0, Math.round((t - Date.parse(s.pending_since)) / 1000)) : null);

    /** Only the owner reads the logs. Other readers get a refusal, as on the Services page. */
    async function owner(req: FastifyRequest, reply: FastifyReply) {
      if (!req.owner) return reply.code(403).send({ error: "Only the owner of this library can do that.", code: "owner_only" });
    }

    function off(reply: FastifyReply) {
      return reply.code(503).send({ error: "Log search is off. Set LOG_SEARCH=on in .env, then start the ship-logs service.", code: "log_search_off" });
    }

    function unreachable(reply: FastifyReply) {
      return reply.code(503).send({ error: "OpenSearch is not answering, so the logs can not be searched right now. The lines are kept in their files.", code: "opensearch_unreachable" });
    }

    app.get("/logs/status", { onRequest: owner }, async () => {
      const t = now();
      const shipper = enabled ? await shipperStatus(t) : null;
      let search: { state: "off" | "up" | "down"; version: string | null; detail: string; count: number | null } = { state: enabled ? "down" : "off", version: null, detail: enabled ? "" : "Log search is off.", count: null };
      if (enabled) {
        try {
          const root = await call("GET", "/", undefined, PROBE_MS);
          search = { state: "up", version: root.json?.version?.number ?? null, detail: "Answering.", count: null };
          const count = await call("GET", `/${INDEX}/_count`);
          search.count = count.status === 200 ? count.json.count : 0; // no index yet means nothing is stored yet
        } catch {
          search = { state: "down", version: null, detail: "OpenSearch is not answering on this computer.", count: null };
        }
      }
      return { enabled, days, opensearch: search, shipper, checked_at: new Date(t).toISOString() };
    });

    app.get<{ Querystring: Record<string, string> }>("/logs/search", {
      onRequest: owner,
      schema: { querystring: { type: "object", additionalProperties: false, properties: {
        q: { type: "string", maxLength: 300 }, range: { type: "string", enum: Object.keys(RANGES) }, sort: { type: "string", enum: [...SORTS] },
        after: { type: "string", maxLength: 2000 }, size: { type: "integer", minimum: 1, maximum: 200 }, since: { type: "string", maxLength: 40 },
      } } },
    }, async (req, reply) => {
      if (!enabled) return off(reply);
      const { q = "", range = "24h", sort = "newest", after, size, since } = req.query;
      let built;
      try {
        built = buildSearch({ q, range, sort: sort as Sort, after, size: size ? Number(size) : undefined, since: since || undefined }, now(), days);
      } catch (err) {
        if (err instanceof QueryError) return reply.code(400).send({ error: err.message, code: "bad_query" });
        throw err;
      }
      let res;
      try {
        res = await call("POST", `/${INDEX}/_search`, built.body);
      } catch (err) {
        if (err instanceof Unreachable) return unreachable(reply);
        throw err;
      }
      if (res.status === 404) return { total: 0, relation: "eq", took_ms: 0, lines: [], facets: { levels: [], services: [], codes: [] }, histogram: { interval: built.interval, buckets: [] }, next: null, window: built.window, note: "Nothing is stored yet. The first lines arrive a few seconds after the services write them." };
      if (res.status >= 400) {
        app.log.warn({ event: "logsearch.search_failed", status: res.status });
        return reply.code(502).send({ error: "OpenSearch refused the search. The Bookhound log has the reason.", code: "opensearch_refused" });
      }
      const body = res.json;
      const hits: Hit[] = body.hits.hits;
      const lines = hits.map(toLine);
      const agg = body.aggregations ?? {};
      return {
        total: body.hits.total.value, relation: body.hits.total.relation, took_ms: body.took,
        lines,
        facets: { levels: buckets(agg.levels), services: buckets(agg.services), codes: buckets(agg.codes) },
        histogram: { interval: built.interval, buckets: (agg.histogram?.buckets ?? []).map((b: any) => ({ t: b.key_as_string ?? new Date(b.key).toISOString(), total: b.doc_count, levels: buckets(b.levels) })) },
        next: hits.length === built.body.size && hits.at(-1)?.sort ? encodeCursor(hits.at(-1)!.sort!) : null,
        window: built.window,
        query: parseQuery(q), // what the box was read as, so the page can show it
      };
    });

    app.get<{ Querystring: { id: string } }>("/logs/line", {
      onRequest: owner,
      schema: { querystring: { type: "object", required: ["id"], additionalProperties: false, properties: { id: { type: "string", pattern: "^[0-9a-f]{64}$" } } } },
    }, async (req, reply) => {
      if (!enabled) return off(reply);
      let found;
      try {
        found = await call("POST", `/${INDEX}/_search`, { size: 1, query: { term: { id: req.query.id } } });
      } catch (err) {
        if (err instanceof Unreachable) return unreachable(reply);
        throw err;
      }
      const hit: Hit | undefined = found.status === 200 ? found.json.hits.hits[0] : undefined;
      if (!hit) return reply.code(404).send({ error: "That line is not stored any more. It may have passed the retention limit.", code: "not_found" });
      const around = await call("POST", `/${INDEX}/_search`, buildAround(hit._source.ts));
      const lines = around.status === 200 ? around.json.hits.hits.map(toLine) : [];
      return { line: { id: hit._id, ...hit._source }, around: lines };
    });
  };
}

/** One line for the page. Only the fields that are shown are sent; the full line comes from /logs/line. */
function toLine(hit: Hit) {
  const s = hit._source;
  return {
    id: hit._id, ts: s.ts, level: s.level ?? "", service: s.service ?? "", event: s.event ?? "", detail: s.detail ?? "", text: s.text ?? "",
    source: s.source ?? "", approx: s.approx ?? false, method: s.method ?? null, status: s.status ?? null,
    code: s.code ?? null, request_id: s.request_id ?? null, run_id: s.run_id ?? null, document_id: s.document_id ?? null, route: s.route ?? null,
    highlight: hit.highlight ?? {}, score: hit._score, sort: hit.sort ?? [],
  };
}

function buckets(agg: { buckets?: { key: string; doc_count: number }[] } | undefined) {
  return (agg?.buckets ?? []).map((b) => ({ key: b.key, count: b.doc_count }));
}

/** The number of days kept. The default is 45, and a value outside 1 to 365 is not used, so a typo can not keep or drop everything. */
export function clampDays(text: string | undefined): number {
  const n = Number(text ?? 45);
  return Number.isInteger(n) && n >= 1 && n <= 365 ? n : 45;
}
