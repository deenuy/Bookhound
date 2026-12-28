// The shared server holds other projects' indices too. This test proves that Bookhound's shipper, search, status and
// retention touch only the bookhound-logs prefix: two foreign indices (one unrelated, one with a close name) must keep
// their documents, mapping, settings and count, and no search may return their documents. It needs a real OpenSearch,
// so it skips without OPENSEARCH_TEST_URL. It creates only indices with the names it uses, and deletes those by exact name.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import Fastify from "fastify";
import { logSearchPlugin } from "../src/logsearch.ts";

const URL_ = process.env.OPENSEARCH_TEST_URL ?? "";
const AI = new URL("../../ai", import.meta.url).pathname;
const FOREIGN = ["other-app-2026.12.20", "bookhound-logsx-2020.01.01"]; // an unrelated name, and one that only looks close
const EXPIRED = "bookhound-logs-2020.01.01"; // Bookhound's own daily index, older than 45 days: retention must delete it
const WORD = "zzforeign"; // made up, and in the foreign documents only
const dirs: string[] = [];
const created: string[] = [];
after(async () => {
  for (const name of [...created, ...FOREIGN]) await fetch(`${URL_}/${name}`, { method: "DELETE" }).catch(() => undefined);
  for (const d of dirs) rmSync(d, { recursive: true, force: true });
});

async function call(method: string, path: string, body?: unknown) {
  const res = await fetch(`${URL_}${path}`, { method, headers: { "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  return { status: res.status, json: await res.json().catch(() => ({})) as any };
}

/** The parts of an index that must not change: its count, mapping and settings. */
async function snapshot(name: string) {
  const [count, mapping, settings] = await Promise.all([call("GET", `/${name}/_count`), call("GET", `/${name}/_mapping`), call("GET", `/${name}/_settings`)]);
  return { count: count.json.count, mapping: mapping.json, settings: settingsOf(settings.json, name) };
}
function settingsOf(json: any, name: string) {
  const s = structuredClone(json[name]?.settings ?? {});
  delete s.index?.creation_date; delete s.index?.uuid; delete s.index?.provided_name; delete s.index?.version;
  return s;
}

test("the shipper, search, status and retention touch only the Bookhound prefix", { skip: URL_ ? false : "needs OPENSEARCH_TEST_URL" }, async () => {
  const today = new Date();
  const ourDay = `bookhound-logs-${today.toISOString().slice(0, 10).replaceAll("-", ".")}`;
  created.push(ourDay, EXPIRED);
  // Foreign indices, with old and recent documents. They are made with the default mapping, as another app would make them.
  for (const name of FOREIGN) {
    await call("PUT", `/${name}`, {});
    for (const [i, ts] of [["2020-01-01T10:00:00Z", 1], ["2026-12-20T10:00:00Z", 2], [new Date().toISOString(), 3]] as const) {
      await call("PUT", `/${name}/_doc/${i}?refresh=true`, { ts, text: `${WORD} ${name} line ${i}`, event: "other.event" });
    }
  }
  // Bookhound's own expired daily index, with the alias, as a real one has. Retention must delete it by its exact name.
  await call("PUT", `/${EXPIRED}`, { aliases: { "bookhound-logs": {} } });
  await call("PUT", `/${EXPIRED}/_doc/old?refresh=true`, { ts: "2020-01-01T10:00:00Z", event: "old.line" });
  const before = { foreign: await Promise.all(FOREIGN.map(snapshot)), cluster: (await call("GET", "/_cluster/settings?include_defaults=false")).json };
  // The server may hold other Bookhound lines from earlier runs, so the checks compare with this count, not with zero.
  const baseline = (await call("GET", "/bookhound-logs/_count")).json.count as number;

  // Made-up logs: one fresh JSON line, one plain line, and one JSON line from long ago, which must not be sent.
  const dir = mkdtempSync(join(tmpdir(), "bookhound-isolation-"));
  dirs.push(dir);
  const logs = join(dir, "logs");
  mkdirSync(logs);
  const fresh = new Date().toISOString();
  writeFileSync(join(logs, "api.log"), [
    JSON.stringify({ ts: fresh, level: "info", service: "api", version: "0.4.0", event: "request.done", route: "/api/search", status: 200, ms: 12, request_id: "a1b2c3d4e5f6" }),
    "Uvicorn running on http://127.0.0.1:4200",
    JSON.stringify({ ts: "2020-01-01T10:00:00.000Z", level: "info", service: "api", version: "0.4.0", event: "request.done" }),
  ].join("\n") + "\n");
  const env = { ...process.env, LOG_SEARCH: "on", OPENSEARCH_URL: URL_, DATA_DIR: dir, BOOKHOUND_SERVICE: "ship" };
  const out = execFileSync("uv", ["run", "--directory", AI, "bookhound", "ship-logs", "--once", "--folder", logs], { env, encoding: "utf8" });
  const status = JSON.parse(out.slice(out.lastIndexOf("\n{\n") + 1)); // the status is the last object, printed over several lines
  assert.equal(status.totals.accepted, 2, "two lines are sent: the fresh JSON line and the plain line");
  assert.equal(status.sources.api.too_old, 1, "the old line is counted as too old, not sent");

  // The api, against the same server and the same data folder. Searches see a write after the next refresh, so the test asks for one.
  await call("POST", "/bookhound-logs/_refresh");
  // The api, against the same server and the same data folder.
  const app = Fastify();
  app.decorateRequest("owner", false);
  app.addHook("onRequest", async (req) => { (req as any).owner = req.headers["x-owner"] === "yes"; });
  app.register(logSearchPlugin({ enabled: true, url: URL_, dataDir: dir, days: 45 }));
  await app.ready();
  const owner = { "x-owner": "yes" };
  const word = await app.inject({ method: "GET", url: `/logs/search?q=${WORD}&range=all`, headers: owner });
  assert.equal(word.json().total, 0, "the foreign word is in no Bookhound search");
  const all = await app.inject({ method: "GET", url: "/logs/search?q=&range=all&size=200", headers: owner });
  const hits = all.json().lines.map((l: any) => `${l.event} ${l.text}`);
  assert.equal(all.json().total, baseline + 1, "a search counts Bookhound's lines only: two shipped, one expired and deleted");
  assert.ok(hits.every((h: string) => !h.includes(WORD) && !h.includes("other")), "no foreign document comes back");
  const byRequest = await app.inject({ method: "GET", url: "/logs/search?q=request:a1b2c3d4e5f6&range=all", headers: owner });
  assert.equal(byRequest.json().total, 1, "the shipped line is found by its request id");
  const st = await app.inject({ method: "GET", url: "/logs/status", headers: owner });
  assert.equal(st.json().opensearch.count, baseline + 1, "the status counts Bookhound's lines only");
  await app.close();

  // The foreign indices are unchanged, and the expired one of ours is gone by its exact name.
  for (const [i, name] of FOREIGN.entries()) assert.deepEqual(await snapshot(name), before.foreign[i], `${name} count, mapping and settings are unchanged`);
  assert.equal((await call("HEAD", `/${EXPIRED}`)).status, 404, "Bookhound's expired daily index is deleted");
  assert.equal((await call("HEAD", `/bookhound-logsx-2020.01.01`)).status, 200, "a name that only looks close is never deleted");
  assert.deepEqual((await call("GET", "/_cluster/settings?include_defaults=false")).json, before.cluster, "cluster settings are unchanged");
  // Our templates must match only our own names.
  const templates = (await call("GET", "/_index_template")).json.index_templates ?? [];
  const ours = templates.find((t: any) => t.name === "bookhound-logs");
  assert.deepEqual(ours.index_template.index_patterns, ["bookhound-logs-*"]);
  for (const name of FOREIGN) {
    const matched = templates.filter((t: any) => t.index_template.index_patterns.some((p: string) => new RegExp(`^${p.replaceAll(".", "\\.").replaceAll("*", ".*")}$`).test(name)));
    assert.ok(matched.every((t: any) => t.name !== "bookhound-logs"), `our template does not match ${name}`);
  }
});
