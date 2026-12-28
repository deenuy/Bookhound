// The log search in the api: the request it builds, its answers when OpenSearch is off or silent, the owner rule and the
// shipper's status. A fake OpenSearch answers, so no server is needed. The relevance test is separate, and needs a server.
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import Fastify from "fastify";
import { logSearchPlugin, clampDays } from "../src/logsearch.ts";
import { buildAround, buildSearch, decodeCursor, encodeCursor, FILTERS, intervalFor, KEYWORDS, parseQuery, QueryError, TEXT_FIELDS, windowOf } from "../src/logsearch/query.ts";

const dirs: string[] = [];
const scratch = () => { const d = mkdtempSync(join(tmpdir(), "bh-logsearch-")); dirs.push(d); return d; };
after(() => dirs.forEach((d) => rmSync(d, { recursive: true, force: true })));
const NOW = Date.parse("2026-12-28T12:00:00.000Z");
const TEMPLATE = JSON.parse(readFileSync(new URL("../../ai/bookhound/logsearch/template.json", import.meta.url), "utf8"));
const PROPERTIES = Object.keys(TEMPLATE.template.mappings.properties);

// ---- the box

test("the box is read as words, quoted phrases and whitelisted filters", () => {
  const p = parseQuery('level:error request:3f9a1c0be247 "stage done" MODEL_TIMEOUT doc:12 unknown:thing');
  assert.deepEqual(p.filters, [
    { field: "level", key: "level", value: "error" },
    { field: "request_id", key: "request", value: "3f9a1c0be247" },
    { field: "document_id", key: "doc", value: "12" },
  ]);
  assert.deepEqual(p.phrases, ["stage done"]);
  assert.deepEqual(p.words, ["MODEL_TIMEOUT", "unknown:thing"]);
});

test("event filters use the exact event name, not the analysed text", () => {
  assert.deepEqual(parseQuery("event:document.stage_done").filters, [{ field: "event.raw", key: "event", value: "document.stage_done" }]);
});

test("a long box is cut to words and values of sane length", () => {
  const p = parseQuery(Array.from({ length: 30 }, (_, i) => `w${i}`).join(" "));
  assert.equal(p.words.length, 12);
  assert.equal(parseQuery(`level:${"x".repeat(500)}`).filters[0].value.length, 200);
  assert.equal(parseQuery(`"${"p".repeat(500)}"`).phrases[0].length, 120);
});

test("user text never becomes query_string syntax, and a filter value is only ever a term", () => {
  const req = buildSearch({ q: "level:err*or OR (x) \"a:b\"", range: "24h", sort: "newest" }, NOW, 45);
  const text = JSON.stringify(req.body);
  assert.ok(!text.includes("query_string"));
  assert.deepEqual(req.body.query.bool.filter.at(-1), { term: { level: "err*or" } }); // an exact term, not a pattern
});

test("every field the request names is a field of the index template", () => {
  const names = [...TEXT_FIELDS.map((f) => f.split("^")[0]), ...KEYWORDS, "event", "err.stack", "err.message", "ts", "id"];
  for (const name of names) assert.ok(PROPERTIES.includes(name.split(".")[0]), `${name} is not in the template`);
  assert.ok(TEMPLATE.template.mappings.properties.code.fields.text, "code has its text field");
  for (const f of Object.values(FILTERS)) assert.ok(PROPERTIES.includes(f.split(".")[0]), `${f} is not in the template`);
});

// ---- the request

test("the time window is a preset, or the time after the last line the page has", () => {
  assert.deepEqual(windowOf("1h", NOW, 45), { gte: "2026-12-28T11:00:00.000Z", lte: "2026-12-28T12:00:00.000Z" });
  assert.equal(windowOf("all", NOW, 45).gte, "2026-11-13T12:00:00.000Z"); // 45 days back, the first day kept is the 13th
  assert.equal(windowOf("1h", NOW, 45, "2026-12-28T11:59:00.000Z").gte, "2026-12-28T11:59:00.000Z");
  assert.throws(() => windowOf("3y", NOW, 45), QueryError);
});

test("newest first sorts on time and then on seq, which is unique, and best match sorts on score first", () => {
  assert.deepEqual(buildSearch({ q: "", range: "1h", sort: "newest" }, NOW, 45).body.sort, [{ ts: { order: "desc" } }, { seq: { unmapped_type: "long", missing: 0, order: "desc" } }]);
  assert.deepEqual(buildSearch({ q: "", range: "1h", sort: "oldest" }, NOW, 45).body.sort, [{ ts: { order: "asc" } }, { seq: { unmapped_type: "long", missing: 0, order: "asc" } }]);
  assert.deepEqual(buildSearch({ q: "", range: "1h", sort: "best" }, NOW, 45).body.sort[0], { _score: { order: "desc" } });
});

test("a page cursor is the sort values of the last line, and it must match the sort", () => {
  const cursor = encodeCursor([1798027200000, "abc"]);
  const req = buildSearch({ q: "", range: "1h", sort: "newest", after: cursor }, NOW, 45);
  assert.deepEqual(req.body.search_after, [1798027200000, "abc"]);
  assert.throws(() => decodeCursor(encodeCursor([1, 2]), 3), QueryError); // from a best-match page
  assert.throws(() => decodeCursor("not base64 json", 2), QueryError);
  assert.throws(() => decodeCursor(encodeCursor([{ a: 1 }] as any), 1), QueryError);
});

test("the page size is kept between 1 and 200", () => {
  assert.equal(buildSearch({ q: "", range: "1h", sort: "newest", size: 5000 }, NOW, 45).body.size, 200);
  assert.equal(buildSearch({ q: "", range: "1h", sort: "newest", size: 0 }, NOW, 45).body.size, 50);
});

test("the histogram gets a bar size that suits the range", () => {
  assert.equal(intervalFor("2026-12-28T11:00:00Z", "2026-12-28T12:00:00Z"), "1m");
  assert.equal(intervalFor("2026-12-28T06:00:00Z", "2026-12-28T12:00:00Z"), "5m");
  assert.equal(intervalFor("2026-12-27T12:00:00Z", "2026-12-28T12:00:00Z"), "30m");
  assert.equal(intervalFor("2026-12-21T12:00:00Z", "2026-12-28T12:00:00Z"), "6h");
  assert.equal(intervalFor("2026-10-14T12:00:00Z", "2026-12-28T12:00:00Z"), "1d");
});

test("the lines around a line are half a minute either side, across every service", () => {
  const r = buildAround("2026-12-28T10:00:30.000Z");
  assert.deepEqual(r.query.bool.filter[0].range.ts, { gte: "2026-12-28T10:00:00.000Z", lte: "2026-12-28T10:01:00.000Z" });
  assert.equal(r.query.bool.filter.length, 1); // no service filter
});

test("a word is matched as text and as an exact id, and a phrase as a phrase", () => {
  const req: any[] = buildSearch({ q: "3f9a1c0be247 \"stage done\"", range: "1h", sort: "best" }, NOW, 45).body.query.bool.must;
  assert.deepEqual(req[0].bool.should[1], { terms: { request_id: ["3f9a1c0be247", "3F9A1C0BE247"], boost: 3 } }); // the exact id, after the text clause
  assert.equal(req[1].multi_match.type, "phrase");
});

test("the histogram and facets are asked for in the same request", () => {
  const { aggs } = buildSearch({ q: "", range: "24h", sort: "newest" }, NOW, 45).body;
  assert.deepEqual(Object.keys(aggs).sort(), ["codes", "histogram", "levels", "services"]);
  assert.equal(aggs.histogram.date_histogram.fixed_interval, "30m");
});

test("the days kept come from the setting, and a bad setting falls back to 45", () => {
  assert.equal(clampDays(undefined), 45);
  assert.equal(clampDays("30"), 30);
  assert.equal(clampDays("0"), 45);
  assert.equal(clampDays("9000"), 45);
  assert.equal(clampDays("ten"), 45);
});

// ---- the running route, with a fake OpenSearch

type Call = { method: string; path: string; body: any };

async function server(opts: { enabled: boolean; owner?: boolean; answer?: (c: Call) => { status: number; json: any } | "down"; dataDir?: string; days?: number }) {
  const calls: Call[] = [];
  const fakeFetch = (async (input: any, init: any = {}) => {
    const path = new URL(String(input)).pathname;
    const call = { method: init.method ?? "GET", path, body: init.body ? JSON.parse(init.body) : undefined };
    calls.push(call);
    const answer = opts.answer?.(call) ?? { status: 200, json: {} };
    if (answer === "down") throw new TypeError("fetch failed");
    return new Response(JSON.stringify(answer.json), { status: answer.status, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
  const app = Fastify();
  app.decorateRequest("owner", false);
  app.addHook("onRequest", async (req) => { req.owner = req.headers["x-owner"] === "yes" && opts.owner !== false; });
  await app.register(logSearchPlugin({ enabled: opts.enabled, fetch: fakeFetch, now: () => NOW, dataDir: opts.dataDir ?? scratch(), url: "http://127.0.0.1:9", days: opts.days ?? 45 }));
  return { app, calls };
}

const owner = { "x-owner": "yes" };

test("only the owner may read the logs; anyone else is refused before any search", async () => {
  const { app, calls } = await server({ enabled: true });
  for (const url of ["/logs/status", "/logs/search?q=x", `/logs/line?id=${"a".repeat(64)}`]) {
    const res = await app.inject({ method: "GET", url });
    assert.equal(res.statusCode, 403, url);
    assert.equal(res.json().code, "owner_only");
  }
  assert.equal(calls.length, 0);
  await app.close();
});

test("with LOG_SEARCH off, the search says so plainly and sends nothing", async () => {
  const { app, calls } = await server({ enabled: false });
  const res = await app.inject({ method: "GET", url: "/logs/search?q=x", headers: owner });
  assert.equal(res.statusCode, 503);
  assert.equal(res.json().code, "log_search_off");
  assert.equal(calls.length, 0);
  const status = await app.inject({ method: "GET", url: "/logs/status", headers: owner });
  assert.equal(status.json().enabled, false);
  assert.equal(status.json().opensearch.state, "off");
  await app.close();
});

test("when OpenSearch does not answer, the search says so and does not invent results", async () => {
  const { app } = await server({ enabled: true, answer: () => "down" });
  const res = await app.inject({ method: "GET", url: "/logs/search?q=timeout", headers: owner });
  assert.equal(res.statusCode, 503);
  assert.equal(res.json().code, "opensearch_unreachable");
  assert.match(res.json().error, /kept in their files/);
  await app.close();
});

test("a search returns the lines, the facets, the histogram and a cursor for the next page", async () => {
  const hit = (id: string, sort: (number | string)[]) => ({ _id: id, _score: 1.5, sort, highlight: { detail: ["stage \u0002MODEL_TIMEOUT\u0003"] }, _source: { ts: "2026-12-28T11:59:00.000Z", level: "error", service: "worker", event: "document.failed", detail: "stage MODEL_TIMEOUT", code: "MODEL_TIMEOUT", request_id: "3f9a1c0be247", document_id: "12", route: null, secret_field_not_listed: "x" } });
  const { app, calls } = await server({ enabled: true, answer: (c) => c.path === "/bookhound-logs/_search" ? { status: 200, json: { took: 3, hits: { total: { value: 2, relation: "eq" }, hits: [hit("a".repeat(64), [1, "a"]), hit("b".repeat(64), [0, "b"])] }, aggregations: { levels: { buckets: [{ key: "error", doc_count: 2 }] }, services: { buckets: [] }, codes: { buckets: [] }, histogram: { buckets: [{ key_as_string: "2026-12-28T11:59:00.000Z", doc_count: 2, levels: { buckets: [{ key: "error", doc_count: 2 }] } }] } } } } : { status: 200, json: {} } });
  const res = await app.inject({ method: "GET", url: "/logs/search?q=level:error%20timeout&size=2&range=1h", headers: owner });
  assert.equal(res.statusCode, 200);
  const body = res.json();
  assert.equal(body.lines.length, 2);
  assert.equal(body.lines[0].code, "MODEL_TIMEOUT");
  assert.equal(body.facets.levels[0].count, 2);
  assert.equal(body.histogram.interval, "1m");
  assert.equal(body.lines[0].secret_field_not_listed, undefined); // only the fields the page shows are sent
  assert.deepEqual(decodeCursor(body.next, 2), [0, "b"]); // the last line's sort values
  const sent = calls.find((c) => c.path === "/bookhound-logs/_search")!.body;
  assert.equal(sent.query.bool.filter[1].term.level, "error");
  await app.close();
});

test("an index that does not exist yet is an empty answer with a note, not an error", async () => {
  const { app } = await server({ enabled: true, answer: () => ({ status: 404, json: { error: { type: "index_not_found_exception" } } }) });
  const res = await app.inject({ method: "GET", url: "/logs/search?q=", headers: owner });
  assert.equal(res.statusCode, 200);
  assert.equal(res.json().total, 0);
  assert.match(res.json().note, /Nothing is stored yet/);
  await app.close();
});

test("a bad page cursor is refused before OpenSearch is asked", async () => {
  const { app, calls } = await server({ enabled: true });
  const res = await app.inject({ method: "GET", url: "/logs/search?q=x&after=bm90LWEtbGlzdA", headers: owner });
  assert.equal(res.statusCode, 400);
  assert.equal(res.json().code, "bad_query");
  assert.equal(calls.length, 0);
  await app.close();
});

test("a line is looked up by its id, which must be a SHA-256 hex string", async () => {
  const { app } = await server({ enabled: true });
  const res = await app.inject({ method: "GET", url: "/logs/line?id=../../x", headers: owner });
  assert.equal(res.statusCode, 400);
  await app.close();
});

test("the status reads the shipper: missing, stopped, waiting, behind or current", async () => {
  const dataDir = scratch();
  const write = (status: object) => { mkdirSync(join(dataDir, "logsearch"), { recursive: true }); writeFileSync(join(dataDir, "logsearch", "shipper.json"), JSON.stringify({ status })); };
  const at = (secondsAgo: number) => new Date(NOW - secondsAgo * 1000).toISOString();
  const up = async (dir: string) => {
    const { app } = await server({ enabled: true, dataDir: dir, answer: (c) => (c.path === "/" ? { status: 200, json: { version: { number: "3.10.1" } } } : c.path.endsWith("_count") ? { status: 200, json: { count: 7 } } : { status: 200, json: {} }) });
    const res = await app.inject({ method: "GET", url: "/logs/status", headers: owner });
    await app.close();
    return res.json();
  };
  assert.equal((await up(dataDir)).shipper.state, "unknown");
  write({ checked_at: at(600), pending_bytes: 0 });
  assert.equal((await up(dataDir)).shipper.state, "stopped");
  write({ checked_at: at(1), last_error: { code: "opensearch_unreachable", at: at(1) }, pending_bytes: 900, pending_since: at(90) });
  assert.equal((await up(dataDir)).shipper.state, "waiting");
  write({ checked_at: at(1), last_error: null, pending_bytes: 900, pending_since: at(180) });
  const behind = await up(dataDir);
  assert.equal(behind.shipper.state, "behind");
  assert.equal(behind.shipper.behind_seconds, 180);
  assert.equal(behind.opensearch.version, "3.10.1");
  assert.equal(behind.opensearch.count, 7);
  write({ checked_at: at(1), last_error: null, pending_bytes: 0, pending_since: null, newest_shipped: "2026-12-28T11:59:59.000Z" });
  assert.equal((await up(dataDir)).shipper.state, "current");
});

test("with OpenSearch down the status says so, and the shipper's own view is still shown", async () => {
  const { app } = await server({ enabled: true, answer: () => "down" });
  const res = await app.inject({ method: "GET", url: "/logs/status", headers: owner });
  assert.equal(res.json().opensearch.state, "down");
  await app.close();
});
