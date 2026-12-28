// How well the log search ranks, measured. The corpus is made up and small, and every line belongs to a scenario that is
// written here by hand. The judgements (0 to 2, per scenario or request) are also written by hand, before the queries were
// run, and are a sample for a check, not a benchmark. The same request runs against two indexes: the same fields, once with
// the log analyser and once with the standard analyser. It needs a real OpenSearch, so it skips without OPENSEARCH_TEST_URL.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { after, test } from "node:test";
import { buildSearch } from "../src/logsearch/query.ts";

const URL_ = process.env.OPENSEARCH_TEST_URL ?? "";
const NOW = Date.parse("2026-12-28T12:00:00.000Z");
const OURS = "bookhound-eval-ours", PLAIN = "bookhound-eval-plain"; // not daily names, so retention never matches them
const TEMPLATE = JSON.parse(readFileSync(new URL("../../ai/bookhound/logsearch/template.json", import.meta.url), "utf8"));

type Scenario = { name: string; count: number; fields: (i: number) => Record<string, any>; tag?: (i: number) => string | null };
const SERVICE_REQUEST = "3f9a1c0be247";
const SCENARIOS: Scenario[] = [
  { name: "embed-timeout", count: 12, fields: () => ({ level: "error", service: "worker", event: "model.call_failed", purpose: "embed", code: "MODEL_TIMEOUT", detail: "embedding call timed out after 120 seconds", err: { type: "TimeoutError", message: "timed out reading response" } }) },
  { name: "answer-timeout", count: 8, fields: () => ({ level: "error", service: "ai", event: "model.call_failed", purpose: "answer", code: "MODEL_TIMEOUT", detail: "answer model did not reply in time", err: { type: "ReadTimeout", message: "read operation timed out" } }) },
  { name: "model-refused", count: 6, fields: () => ({ level: "error", service: "worker", event: "model.call_failed", purpose: "embed", code: "MODEL_UNAVAILABLE", detail: "model server refused the connection", err: { type: "ConnectError", message: "connection refused" } }) },
  { name: "file-damaged", count: 10, fields: (i) => ({ level: "warning", service: "worker", event: "document.failed", stage: "extract", code: "FILE_DAMAGED", detail: "could not open the file", err: { type: "PDFSyntaxError", message: "cross-reference table is damaged" }, document_id: String(200 + i) }), tag: (i) => (i < 3 ? "request-3f9a" : null) },
  { name: "dimension-mismatch", count: 6, fields: () => ({ level: "error", service: "worker", event: "document.attempt_failed", stage: "embed", code: "INTERNAL", detail: "vectors do not fit the index", err: { type: "ValueError", message: "embedding has 768 dimensions, expected 1024" } }) },
  { name: "json-invalid", count: 5, fields: () => ({ level: "error", service: "api", event: "request.failed", route: "/api/ai/answer", method: "POST", status: 500, code: "INTERNAL", err: { type: "JSONDecodeError", message: "Expecting value: line 1 column 1 (char 0)" } }), tag: (i) => (i < 2 ? "request-3f9a" : null) },
  { name: "stage-done", count: 30, fields: (i) => ({ level: "info", service: "worker", event: "document.stage_done", stage: ["identify", "extract", "embed"][i % 3], document_id: String(300 + i), detail: "stage finished in 812 ms" }) },
  { name: "worker-restart", count: 4, fields: () => ({ level: "info", service: "api", event: "service.restart", component: "worker", outcome: "ok", detail: "restarted after a stall" }) },
  { name: "connector-call", count: 14, fields: () => ({ level: "info", service: "mcp", event: "connector.call", tool: "search_passages", client: "project-a", outcome: "ok", detail: "passages returned to a project" }) },
  { name: "ingest-paused", count: 4, fields: () => ({ level: "warning", service: "worker", event: "ingest.paused", detail: "disk space is under the limit, so ingestion paused" }) },
  { name: "agent-step", count: 12, fields: (i) => ({ level: "info", service: "ai", event: "agent.step_done", purpose: "plan", detail: `step ${i % 4} finished` }) },
  { name: "slow-search", count: 5, fields: () => ({ level: "warning", service: "api", event: "request.slow", route: "/api/search", method: "GET", status: 200, ms: 2400 }) },
  { name: "noise-requests", count: 150, fields: (i) => ({ level: "info", service: "api", event: "request.done", route: ["/api/library", "/api/ready", "/api/activity"][i % 3], method: "GET", status: 200, ms: 5 + (i % 30) }) },
  { name: "noise-clicks", count: 60, fields: () => ({ level: "info", service: "api", event: "clicks.stored", detail: "one click stored" }) },
];

/** A second set of scenarios, and queries, written after the analyser was last changed and never used to tune it. Reported on their own. */
const HELD_SCENARIOS: Scenario[] = [
  { name: "ingest-stalled", count: 4, fields: () => ({ level: "warning", service: "worker", event: "ingest.stalled", document_id: "555", detail: "no page finished for 25 minutes, so the book was given back" }) },
  { name: "lease-taken", count: 3, fields: () => ({ level: "info", service: "worker", event: "document.lease_expired", document_id: "556", detail: "lease expired, and another worker took the book" }) },
  { name: "no-passage", count: 6, fields: () => ({ level: "info", service: "api", event: "search.answered", route: "/api/search", detail: "no passage matched the words" }) },
  { name: "reranker-off", count: 5, fields: () => ({ level: "info", service: "ai", event: "rerank.skipped", detail: "reranker is not configured" }) },
  { name: "backup-done", count: 3, fields: () => ({ level: "info", service: "api", event: "backup.finished", detail: "nightly copy finished" }) },
  { name: "index-built", count: 3, fields: () => ({ level: "info", service: "ai", event: "index.built", detail: "vector index built over 40000 passages" }) },
  { name: "tls-failed", count: 4, fields: () => ({ level: "error", service: "api", event: "upstream.failed", route: "/api/online", code: "UPSTREAM", detail: "a book source did not answer", err: { type: "SSLError", message: "certificate verify failed" } }) },
];

type Doc = { id: string; scenario: string; tag: string | null; body: Record<string, unknown> };

/** The made-up lines, spread over the six days before NOW. Each line's id is the hash of its bytes, as in the shipper. */
function corpus(): Doc[] {
  const out: Doc[] = [];
  let n = 0;
  for (const s of [...SCENARIOS, ...HELD_SCENARIOS]) {
    for (let i = 0; i < s.count; i++, n++) {
      const ts = new Date(NOW - ((n * 7919) % (6 * 86_400_000))).toISOString();
      const request = s.tag?.(i) === "request-3f9a" ? SERVICE_REQUEST : createHash("sha256").update(`req${n}`).digest("hex").slice(0, 12);
      const body = { ts, version: "0.4.0", request_id: request, ...s.fields(i) };
      const raw = JSON.stringify(body);
      out.push({ id: createHash("sha256").update(raw).digest("hex"), scenario: s.name, tag: s.tag?.(i) ?? null, body: { ...body, id: createHash("sha256").update(raw).digest("hex") } });
    }
  }
  return out;
}

/** Judgements, written before any query was run: the grade of a line of each scenario, or of each request, for one query. */
const JUDGED: { q: string; rel: Record<string, number> }[] = [
  { q: "MODEL_TIMEOUT", rel: { "embed-timeout": 2, "answer-timeout": 2 } },
  { q: "timeout", rel: { "embed-timeout": 2, "answer-timeout": 2 } },
  { q: "model timed out", rel: { "embed-timeout": 2, "answer-timeout": 1 } },
  { q: "model failed", rel: { "embed-timeout": 2, "answer-timeout": 2, "model-refused": 2 } },
  { q: "damaged file", rel: { "file-damaged": 2 } },
  { q: "FILE_DAMAGED", rel: { "file-damaged": 2 } },
  { q: "dimensions 1024", rel: { "dimension-mismatch": 2 } },
  { q: "1024", rel: { "dimension-mismatch": 2 } },
  { q: "stage", rel: { "stage-done": 2 } },
  { q: "stage_done", rel: { "stage-done": 2 } },
  { q: "\"stage finished\"", rel: { "stage-done": 2 } },
  { q: "restart worker", rel: { "worker-restart": 2 } },
  { q: "restarted", rel: { "worker-restart": 2 } },
  { q: "connector", rel: { "connector-call": 2 } },
  { q: "search_passages", rel: { "connector-call": 2 } },
  { q: "paused disk", rel: { "ingest-paused": 2 } },
  { q: "slow request", rel: { "slow-search": 2 } },
  { q: "/api/search", rel: { "slow-search": 2 } },
  { q: "failed", rel: { "embed-timeout": 2, "answer-timeout": 2, "model-refused": 2, "file-damaged": 2, "dimension-mismatch": 2, "json-invalid": 2, "tls-failed": 2 } }, // tls-failed was added to the corpus later, and this judgement was corrected to include it
  { q: SERVICE_REQUEST, rel: { "request-3f9a": 2 } },
  { q: "INTERNAL", rel: { "dimension-mismatch": 2, "json-invalid": 2 } },
  { q: "json decode", rel: { "json-invalid": 2 } },
  { q: "agent plan", rel: { "agent-step": 2 } },
  { q: "stall", rel: { "worker-restart": 2 } },
  { q: "error timeout", rel: { "embed-timeout": 2, "answer-timeout": 2 } },
];

/** The held-out judgements. Written before they were run, and kept apart from the set the analyser was checked against. */
const HELD_OUT: { q: string; rel: Record<string, number> }[] = [
  { q: "stalled", rel: { "ingest-stalled": 2 } },
  { q: "ingestion stuck", rel: { "ingest-stalled": 2 } },
  { q: "no passage matched", rel: { "no-passage": 2 } },
  { q: "reranker", rel: { "reranker-off": 2 } },
  { q: "backup finished", rel: { "backup-done": 2 } },
  { q: "vector index", rel: { "index-built": 2 } },
  { q: "certificate verify", rel: { "tls-failed": 2 } },
  { q: "SSLError", rel: { "tls-failed": 2 } },
  { q: "lease", rel: { "lease-taken": 2 } },
  { q: "another worker", rel: { "lease-taken": 2 } },
  { q: "error", rel: { "embed-timeout": 2, "answer-timeout": 2, "model-refused": 2, "dimension-mismatch": 2, "json-invalid": 2, "tls-failed": 2 } },
  { q: "ingestion", rel: { "ingest-stalled": 2, "ingest-paused": 1 } },
  { q: "passages", rel: { "connector-call": 2, "no-passage": 1 } },
];

const gradeOf = (d: Doc, rel: Record<string, number>) => Math.max(rel[d.scenario] ?? 0, d.tag ? rel[d.tag] ?? 0 : 0, d.tag ? rel[`request-${d.tag.slice(8)}`] ?? 0 : 0);

/** nDCG at 10, with gain 2^grade - 1 and the ideal order taken from the same judgements. */
export function ndcg(ranked: number[], ideal: number[]): number {
  const dcg = (g: number[]) => g.slice(0, 10).reduce((sum, x, i) => sum + (2 ** x - 1) / Math.log2(i + 2), 0);
  const best = dcg([...ideal].sort((a, b) => b - a));
  return best === 0 ? 0 : dcg(ranked) / best;
}

/** Share of the top five that is relevant at all (grade 1 or more). */
export function precisionAt5(ranked: number[]): number {
  return ranked.slice(0, 5).filter((x) => x > 0).length / 5;
}

/** A plain mapping: the same fields and types, with the standard analyser everywhere a text field uses the log analyser. */
function plainMapping() {
  const body = JSON.parse(JSON.stringify(TEMPLATE.template));
  const swap = (node: any) => {
    if (node && typeof node === "object") for (const k of Object.keys(node)) k === "analyzer" && node[k] === "log_text" ? (node[k] = "standard") : swap(node[k]);
  };
  swap(body.mappings);
  delete body.settings.analysis;
  delete body.aliases;
  return body;
}

async function call(method: string, path: string, body?: unknown, raw?: string) {
  const res = await fetch(URL_ + path, { method, headers: { "content-type": raw ? "application/x-ndjson" : "application/json" }, body: raw ?? (body ? JSON.stringify(body) : undefined) });
  return { status: res.status, json: await res.json().catch(() => null) };
}

async function index(name: string, mapping: unknown, docs: Doc[]) {
  await call("DELETE", `/${name}`);
  const made = await call("PUT", `/${name}`, mapping);
  assert.ok(made.status < 300, `could not make ${name}: ${JSON.stringify(made.json)}`);
  const raw = docs.map((d) => `{"index":{"_id":"${d.id}"}}\n${JSON.stringify(d.body)}\n`).join("");
  const res = await call("POST", `/${name}/_bulk?refresh=true`, undefined, raw);
  assert.equal(res.json.errors, false, "every made-up line should be accepted");
}

async function ranked(name: string, q: string, docs: Doc[]): Promise<string[]> {
  const { body } = buildSearch({ q, range: "all", sort: "best", size: 10 }, NOW, 45);
  const res = await call("POST", `/${name}/_search`, body);
  assert.equal(res.status, 200, JSON.stringify(res.json));
  return res.json.hits.hits.map((h: { _id: string }) => h._id);
}

test("the log analyser ranks made-up log lines better than the standard analyser", { skip: URL_ ? false : "needs OPENSEARCH_TEST_URL, a test OpenSearch" }, async (t) => {
  // LOGSEARCH_EVAL_KEEP=1 keeps the two indexes, so a person can ask them questions by hand afterwards.
  after(async () => { if (!process.env.LOGSEARCH_EVAL_KEEP) { await call("DELETE", `/${OURS}`); await call("DELETE", `/${PLAIN}`); } });
  const docs = corpus();
  const byId = new Map(docs.map((d) => [d.id, d]));
  await index(OURS, TEMPLATE.template, docs);
  await index(PLAIN, plainMapping(), docs);
  const mean = (xs: number[]) => xs.reduce((a, b) => a + b, 0) / xs.length;

  const measure = async (set: { q: string; rel: Record<string, number> }[], label: string) => {
    const rows: string[] = [];
    const out = { ours: [] as number[], plain: [] as number[], p5Ours: [] as number[], p5Plain: [] as number[] };
    for (const { q, rel } of set) {
      const grades = docs.map((d) => gradeOf(d, rel));
      const pick = async (name: string) => (await ranked(name, q, docs)).map((id) => gradeOf(byId.get(id)!, rel));
      const ours = await pick(OURS), plain = await pick(PLAIN);
      out.ours.push(ndcg(ours, grades)); out.plain.push(ndcg(plain, grades));
      out.p5Ours.push(precisionAt5(ours)); out.p5Plain.push(precisionAt5(plain));
      rows.push(`${q.padEnd(22)} relevant ${String(grades.filter((g) => g > 0).length).padStart(3)}   nDCG@10 log ${out.ours.at(-1)!.toFixed(2)}  standard ${out.plain.at(-1)!.toFixed(2)}`);
    }
    const summary = `${label}: ${set.length} queries. nDCG@10 log analyser ${mean(out.ours).toFixed(3)}, standard ${mean(out.plain).toFixed(3)}. P@5 log ${mean(out.p5Ours).toFixed(3)}, standard ${mean(out.p5Plain).toFixed(3)}.`;
    t.diagnostic(`${rows.join("\n")}\n${summary}`);
    return out;
  };
  const tuned = await measure(JUDGED, "checked during the build");
  const held = await measure(HELD_OUT, "held out");
  t.diagnostic(`${docs.length} made-up lines in all.`);
  assert.ok(mean(held.ours) > mean(held.plain), "on the held-out queries the log analyser should rank better");
  assert.ok(mean(tuned.ours) > mean(tuned.plain), "on the checked queries the log analyser should rank better");
});

test("the judged lines are made up, and every scenario has at least one line", () => {
  const docs = corpus();
  for (const s of [...SCENARIOS, ...HELD_SCENARIOS]) assert.ok(docs.some((d) => d.scenario === s.name), s.name);
  assert.equal(new Set(docs.map((d) => d.id)).size, docs.length, "no two made-up lines share an id");
  assert.ok(docs.every((d) => !String(d.body.detail ?? "").includes("@")), "no email-like text in the corpus");
});

test("the measures are right on a case that is worked out by hand", () => {
  assert.equal(ndcg([2, 0, 0], [2]), 1); // the only relevant line is first
  assert.ok(Math.abs(ndcg([0, 2], [2]) - 1 / Math.log2(3)) < 1e-9); // second place costs log2(3)
  assert.equal(precisionAt5([1, 0, 1, 0, 0]), 0.4);
});
