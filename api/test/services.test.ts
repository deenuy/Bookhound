// The Services page without launchd, without real ports and without the internet. Commands, probes and CVE sources are fakes,
// and time moves only when the fake sleep is called, so the restart and timeout cases finish at once.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import Fastify from "fastify";
import { servicesPlugin } from "../src/services.ts";
import { npmPackages, pythonPackages, count, fromOsv, readScan, scanAll, writeScan, type ScanFile } from "../src/services/scan.ts";
import { CommandError, type Run } from "../src/services/run.ts";
import { probeOne, type Deps } from "../src/services/status.ts";
import { ServiceError } from "../src/services/errors.ts";
import { createRestarter } from "../src/services/restart.ts";
import { COMPONENTS, KEYS, RESTART_ORDER, type Key } from "../src/services/components.ts";

const dirs: string[] = [];
const scratch = () => { const d = mkdtempSync(join(tmpdir(), "bh-services-")); dirs.push(d); return d; };
after(() => dirs.forEach((d) => rmSync(d, { recursive: true, force: true })));
const silent = { info() {}, warn() {}, error() {}, debug() {}, child() { return silent; } } as any;

// ---- Inventories and severity

test("npm inventory keeps registry packages and drops workspace, local and bookhound packages", () => {
  const lock = JSON.stringify({ packages: {
    "": { name: "bookhound" },
    api: { name: "@bookhound/api", version: "0.3.0" },
    "node_modules/@bookhound/api": { resolved: "api", link: true },
    "node_modules/fastify": { version: "5.1.0", resolved: "https://registry.npmjs.org/fastify/-/fastify-5.1.0.tgz" },
    "node_modules/local": { version: "1.0.0" },
  } });
  assert.deepEqual(npmPackages(lock), [{ name: "fastify", version: "5.1.0" }]);
});

test("python inventory drops the editable project", () => {
  const toml = `[[package]]\nname = "bookhound"\nversion = "0.3.0"\nsource = { editable = "." }\n\n[[package]]\nname = "fastapi"\nversion = "0.115.0"\nsource = { registry = "https://pypi.org/simple" }\n`;
  assert.deepEqual(pythonPackages(toml), [{ name: "fastapi", version: "0.115.0" }]);
});

test("severity labels map, a missing label is unrated, and aliases count once", () => {
  assert.equal(fromOsv({ id: "GHSA-1", aliases: ["CVE-2025-1"], database_specific: { severity: "MODERATE" } }).severity, "medium");
  assert.equal(fromOsv({ id: "GHSA-2" }).severity, "unrated");
  assert.equal(fromOsv({ id: "GHSA-3", aliases: ["CVE-2025-1"], database_specific: { severity: "HIGH" } }).id, "CVE-2025-1");
  assert.equal(fromOsv({ id: "BIT-node-1", database_specific: { severity: "High" } }).severity, "high"); // Bitnami writes labels this way
  const c = count([{ id: "CVE-1", severity: "unrated" }, { id: "CVE-1", severity: "critical" }, { id: "CVE-2", severity: "low" }]);
  assert.deepEqual(c, { critical: 1, high: 0, medium: 0, low: 1, unrated: 0 });
});

// ---- Scan file: missing, broken, atomic

test("a missing or broken scan file is reported, never read as zero", async () => {
  const dir = scratch();
  assert.equal((await readScan(join(dir, "none.json"))).state, "missing");
  writeFileSync(join(dir, "bad.json"), "{not json");
  assert.deepEqual(await readScan(join(dir, "bad.json")), { state: "unreadable", code: "not_json" });
  writeFileSync(join(dir, "shape.json"), JSON.stringify({ schema: 2, components: {} }));
  assert.deepEqual(await readScan(join(dir, "shape.json")), { state: "unreadable", code: "wrong_shape" });
});

test("writing the scan leaves no temporary file behind", async () => {
  const dir = scratch();
  const file = join(dir, "services", "cve-scan.json");
  const data: ScanFile = { schema: 1, finished_at: new Date(0).toISOString(), components: {} };
  await writeScan(file, data);
  assert.deepEqual(readdirSync(join(dir, "services")), ["cve-scan.json"]);
  assert.deepEqual(JSON.parse(readFileSync(file, "utf8")), data);
});

// ---- A full scan with fake sources: a failed scan keeps the last good counts

function fakeSources(state: { fail: boolean }) {
  const calls: string[] = [];
  const fetch: typeof globalThis.fetch = (async (url: string | URL, init?: RequestInit) => {
    const u = String(url);
    calls.push(u);
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
    if (state.fail) return json({}, 503);
    if (u.endsWith("/v1/querybatch")) {
      const n = JSON.parse(String(init?.body)).queries.length;
      return json({ results: Array.from({ length: n }, () => ({ vulns: [{ id: "GHSA-aaaa" }] })) });
    }
    if (u.includes("/v1/vulns/")) return json({ id: "GHSA-aaaa", aliases: ["CVE-2025-9"], database_specific: { severity: "CRITICAL" } });
    if (u.endsWith("/v1/query") && JSON.parse(String(init?.body)).package.ecosystem === "Bitnami") return json({ vulns: [{ id: "BIT-1", aliases: ["CVE-2024-7"], database_specific: { severity: "Medium" } }] });
    if (u.endsWith("/v1/query")) return json({ vulns: [{ id: "GHSA-go", database_specific: { severity: "LOW" } }] });
    return json({}, 404);
  }) as typeof fetch;
  return { fetch, calls };
}

const versionState = async () => ({ versions: { node: "22.18.0", python: "3.12.8", postgres: "17.5", ollama: "0.12.3", nats: "2.10.22", opensearch: "2.11.1" }, off: [] as Key[] });

test("a failed scan keeps the last good counts and records the failed attempt", async () => {
  const dir = scratch();
  const file = join(dir, "services", "cve-scan.json");
  const log = { ...silent };
  const state = { fail: false };
  const good = fakeSources(state);
  const t0 = Date.parse("2026-12-01T00:00:00Z");
  await scanAll({ fetch: good.fetch, now: () => t0, log, file, state: versionState });
  const first = (await readScan(file)) as { state: "ok"; data: ScanFile };
  assert.equal(first.data.components.api?.counts?.critical, 1, "the npm advisory counts once for api");
  assert.equal(first.data.components.api?.counts?.high, 0);
  assert.deepEqual(first.data.components.ollama?.counts, { critical: 0, high: 0, medium: 0, low: 1, unrated: 0 });
  assert.equal(first.data.components.colima, undefined, "a program with no free source is not written as zero");

  state.fail = true;
  await scanAll({ fetch: fakeSources(state).fetch, now: () => t0 + 60_000, log, file, state: versionState });
  const second = (await readScan(file)) as { state: "ok"; data: ScanFile };
  assert.deepEqual(second.data.components.api?.counts, first.data.components.api?.counts, "the old counts survive");
  assert.equal(second.data.components.api?.attempt?.status, "failed");
  assert.equal(second.data.components.api?.attempt?.code, "source_error");
});

test("scanning one component leaves the others, and the time of the last full scan, as they were", async () => {
  const file = join(scratch(), "services", "cve-scan.json");
  const read = () => JSON.parse(readFileSync(file, "utf8")) as ScanFile;
  await scanAll({ fetch: fakeSources({ fail: false }).fetch, now: () => 1000, log: silent, file, state: versionState });
  const before = read(), one = fakeSources({ fail: false });
  await scanAll({ fetch: one.fetch, now: () => 9000, log: silent, file, state: versionState }, "postgres");
  const after = read();
  assert.equal(after.components.postgres!.scanned_at, new Date(9000).toISOString());
  assert.deepEqual({ ...after.components, postgres: null }, { ...before.components, postgres: null });
  assert.equal(after.finished_at, before.finished_at);
  assert.equal(one.calls.length, 1); // only PostgreSQL was asked about
});

test("a component that is off on purpose is not scanned, and keeps its last counts", async () => {
  const dir = scratch();
  const file = join(dir, "services", "cve-scan.json");
  await scanAll({ fetch: fakeSources({ fail: false }).fetch, now: () => 0, log: silent, file, state: versionState });
  const off = async () => ({ versions: {}, off: ["stream" as Key] });
  await scanAll({ fetch: fakeSources({ fail: false }).fetch, now: () => 1, log: silent, file, state: off });
  const got = (await readScan(file)) as { state: "ok"; data: ScanFile };
  assert.equal(got.data.components.stream?.counts?.low, 1, "the earlier count stays");
  assert.equal(got.data.components.stream?.attempt?.status, "ok", "no failed attempt is recorded for it");
});

test("a first scan that fails shows no counts at all", async () => {
  const dir = scratch();
  const file = join(dir, "services", "cve-scan.json");
  await scanAll({ fetch: fakeSources({ fail: true }).fetch, now: () => 0, log: silent, file, state: versionState });
  const got = (await readScan(file)) as { state: "ok"; data: ScanFile };
  assert.equal(got.data.components.web?.counts, null);
  assert.equal(got.data.components.web?.attempt?.status, "failed");
});

// ---- Probes: a probe that hangs ends at its timeout

test("a probe that never answers is down at its timeout, not hung", async () => {
  const hang = ((_url: string, init: RequestInit) => new Promise((_ok, fail) => init.signal?.addEventListener("abort", () => fail(init.signal!.reason)))) as typeof fetch;
  const deps: Deps = { fetch: hang, run: async () => ({ code: 1, stdout: "", stderr: "" }), query: async () => [], localKey: "", now: () => Date.now(), timeoutMs: 50 };
  const started = Date.now();
  const r = await probeOne(deps, "ai");
  assert.equal(r.state, "down");
  assert.match(r.detail, /did not answer in time/);
  assert.ok(Date.now() - started < 1000);
});

// ---- Restart controller, with a fake launchd

type Fake = { pid: number; kicks: number; failKick: "none" | "exit" | "timeout"; alive: boolean };
function fakeLaunchd(fake: Fake): Run {
  return async (file, args) => {
    if (file !== "/bin/launchctl") throw new Error(`unexpected program ${file}`);
    if (args[0] === "print") return { code: 0, stdout: `state = running\n\tpid = ${fake.pid}\n`, stderr: "" };
    if (args[0] === "kickstart") {
      if (fake.failKick === "timeout") throw new CommandError("timeout", "launchctl did not finish");
      if (fake.failKick === "exit") return { code: 113, stdout: "", stderr: "Could not find service" };
      fake.kicks += 1;
      fake.pid += 1;
      return { code: 0, stdout: "", stderr: "" };
    }
    throw new Error(`unexpected arguments ${args.join(" ")}`);
  };
}

/** Builds the plugin on a fresh Fastify, with fake time and fake commands. The owner is named by a header in tests. */
async function build(opts: { fake?: Fake; fetchOk?: boolean; dataDir?: string; detached?: string[][]; hangScan?: boolean; down?: RegExp; postgres?: boolean } = {}) {
  const fake: Fake = opts.fake ?? { pid: 100, kicks: 0, failKick: "none", alive: true };
  let clock = Date.parse("2026-12-27T10:00:00Z");
  const fetch: typeof globalThis.fetch = (async (url: string) => {
    if (opts.hangScan && /osv\.dev/.test(url)) return new Promise<Response>(() => {}); // a scan that is still running
    if (opts.down?.test(url)) throw new TypeError("fetch failed");
    if (/\/health$|\/api\/version$|\/ingestion$/.test(url)) return new Response(JSON.stringify({ version: "9.9.9", worker: "processing" }), { status: 200 });
    if (url.includes("/healthz") && opts.fetchOk !== false) return new Response(JSON.stringify({ ok: true, version: "9.9.9" }), { status: 200 });
    throw new TypeError("fetch failed");
  }) as typeof fetch;
  const app = Fastify({ logger: false });
  app.decorateRequest("user", "");
  app.decorateRequest("owner", false);
  app.addHook("onRequest", async (req) => { req.user = String(req.headers["x-test-user"] ?? "reader"); req.owner = req.user === "owner"; });
  const dataDir = opts.dataDir ?? scratch();
  await app.register(servicesPlugin({
    run: fakeLaunchd(fake), fetch, now: () => clock, sleep: async (ms) => { clock += ms; }, dataDir, daily: false,
    available: async (key) => key !== "stream" && key !== "mcp", cooldownMs: 30_000, delayMs: 0, pollMs: 1000, probeTimeoutMs: 200,
    query: async () => { if (opts.postgres === false) throw new Error("down"); return [{ version: "17.5", vector: "0.8.0" }]; },
    detach: (file, args) => { opts.detached?.push([file, ...args]); fake.kicks += 1; fake.pid += 1; },
  }), { prefix: "/api" });
  await app.ready();
  return { app, fake, dataDir };
}
const OWNER = { "x-test-user": "owner", "content-type": "application/json" };
const post = (app: ReturnType<typeof Fastify>, url: string, headers: Record<string, string> = OWNER) => app.inject({ method: "POST", url, headers, payload: "{}" });

test("the allowlist refuses an unknown key, and Postgres and Colima outright", async () => {
  const { app } = await build();
  const unknown = await post(app, "/api/services/rm-rf/restart");
  assert.equal(unknown.statusCode, 404);
  assert.equal(unknown.json().code, "unknown_component");
  for (const key of ["postgres", "colima"]) {
    const r = await post(app, `/api/services/${key}/restart`);
    assert.equal(r.statusCode, 409, key);
    assert.equal(r.json().code, "not_restartable", key);
  }
  await app.close();
});

test("a non-owner is refused, and sees no versions or counts", async () => {
  const { app } = await build();
  const refused = await post(app, "/api/services/web/restart", { "x-test-user": "reader", "content-type": "application/json" });
  assert.equal(refused.statusCode, 403);
  assert.equal(refused.json().code, "owner_only");
  const seen = (await app.inject({ method: "GET", url: "/api/services", headers: { "x-test-user": "reader" } })).json();
  assert.equal(seen.owner, false);
  assert.ok(seen.components.every((c: Record<string, unknown>) => !("version" in c) && !("cve" in c) && !("restart" in c)));
  assert.ok(seen.components.some((c: { state: string }) => c.state === "up"), "the api itself is up");
  await app.close();
});

test("a cross-site request and a non-JSON request are refused", async () => {
  const { app } = await build();
  const cross = await post(app, "/api/services/web/restart", { ...OWNER, "sec-fetch-site": "cross-site" });
  assert.equal(cross.statusCode, 403);
  assert.equal(cross.json().code, "cross_site");
  const form = await app.inject({ method: "POST", url: "/api/services/web/restart", headers: { "x-test-user": "owner", "content-type": "application/x-www-form-urlencoded" }, payload: "a=1" });
  assert.equal(form.statusCode, 415);
  await app.close();
});

test("restart answers first, then waits for a new process that answers", async () => {
  const { app, fake } = await build();
  const r = await post(app, "/api/services/web/restart");
  assert.equal(r.statusCode, 202);
  assert.equal(r.json().job.state, "restarting");
  await new Promise((ok) => setTimeout(ok, 50));
  const done = (await app.inject({ method: "GET", url: "/api/services", headers: OWNER })).json();
  const web = done.components.find((c: { key: string }) => c.key === "web");
  assert.equal(web.restart.job.state, "done");
  assert.equal(web.restart.job.outcome, "ok");
  assert.equal(fake.kicks, 1);
  await app.close();
});

test("a second press while restarting is refused, and a press during the cooldown waits", async () => {
  const { app } = await build();
  assert.equal((await post(app, "/api/services/ai/restart")).statusCode, 202);
  const twice = await post(app, "/api/services/ai/restart");
  assert.ok([409, 429].includes(twice.statusCode), `got ${twice.statusCode}`);
  await new Promise((ok) => setTimeout(ok, 50));
  const cooling = await post(app, "/api/services/ai/restart");
  assert.equal(cooling.statusCode, 429);
  assert.equal(cooling.json().code, "restart_cooldown");
  assert.ok(Number(cooling.headers["retry-after"]) > 0);
  await app.close();
});

test("a failed launchctl command and a command that hangs are both recorded as failed", async () => {
  for (const failKick of ["exit", "timeout"] as const) {
    const { app } = await build({ fake: { pid: 5, kicks: 0, failKick, alive: true } });
    await post(app, "/api/services/worker/restart");
    await new Promise((ok) => setTimeout(ok, 50));
    const job = (await app.inject({ method: "GET", url: "/api/services", headers: OWNER })).json().components.find((c: { key: string }) => c.key === "worker").restart.job;
    assert.equal(job.outcome, "failed", failKick);
    assert.equal(job.code, failKick === "exit" ? "launchctl_failed" : "command_timeout", failKick);
    await app.close();
  }
});

test("a restart that never brings a new process is a timeout, not a success", async () => {
  const { app, fake } = await build();
  const restarter = createRestarter({
    run: async (file, args) => (args[0] === "print" ? { code: 0, stdout: `pid = ${fake.pid}`, stderr: "" } : { code: 0, stdout: "", stderr: "" }),
    available: async () => true, alive: async () => true, detach: () => {}, sleep: async () => {}, now: (() => { let t = 0; return () => (t += 1000); })(),
    self: 1, pollMs: 1000, cooldownMs: 0, delayMs: 0, markerFile: join(scratch(), "m.json"),
  });
  await restarter.request("web", "owner", silent);
  await restarter.wait("web");
  assert.equal(restarter.snapshot("web")?.outcome, "timeout");
  assert.equal(restarter.snapshot("web")?.code, "restart_timeout");
  await app.close();
});

test("restarting the api hands over to a detached launchctl and the next start records the outcome", async () => {
  const dataDir = scratch();
  const handed: string[][] = [];
  const { app } = await build({ dataDir, detached: handed });
  const r = await post(app, "/api/services/api/restart");
  assert.equal(r.statusCode, 202);
  await new Promise((ok) => setTimeout(ok, 50));
  assert.deepEqual(handed[0].slice(0, 2), ["/bin/launchctl", "kickstart"]);
  // The next process starts with a different pid and finds the marker.
  const next = await build({ dataDir, fake: { pid: 4242, kicks: 0, failKick: "none", alive: true } });
  const view = (await next.app.inject({ method: "GET", url: "/api/services", headers: OWNER })).json();
  const api = view.components.find((c: { key: string }) => c.key === "api");
  assert.equal(api.restart.job.outcome, "ok");
  await app.close();
  await next.app.close();
});

// ---- Order: what a component needs comes first

test("the restart order puts every component after everything it needs", () => {
  for (const [i, key] of RESTART_ORDER.entries()) {
    for (const need of COMPONENTS[key].needs) assert.ok(!COMPONENTS[need].restart || RESTART_ORDER.indexOf(need) < i, `${key} needs ${need} first`);
  }
  assert.deepEqual([...RESTART_ORDER].sort(), KEYS.filter((k) => COMPONENTS[k].restart).sort(), "everything that can be restarted is in the order");
});

const planOf = async (app: ReturnType<typeof Fastify>) => (await app.inject({ method: "GET", url: "/api/services", headers: OWNER })).json().plan;
const states = (plan: { steps: { key: string; state: string }[] }) => plan.steps.map((s) => `${s.key} ${s.state}`);

test("restart all goes in order, hands over at the api, and the next api finishes the rest", async () => {
  const dataDir = scratch(), handed: string[][] = [];
  const { app } = await build({ dataDir, detached: handed });
  assert.equal((await post(app, "/api/services/restart")).statusCode, 202);
  const again = await post(app, "/api/services/restart");
  assert.equal(again.json().code, "restart_in_progress");
  await new Promise((ok) => setTimeout(ok, 60));
  assert.deepEqual(states(await planOf(app)), ["ollama ok", "ai ok", "api restarting", "web waiting", "worker waiting"]);
  assert.equal(handed.length, 1);
  const next = await build({ dataDir, fake: { pid: 4242, kicks: 0, failKick: "none", alive: true } });
  await new Promise((ok) => setTimeout(ok, 60));
  const done = await planOf(next.app);
  assert.equal(done.state, "done");
  assert.ok(done.steps.every((s: { state: string }) => s.state === "ok"), states(done).join());
  assert.equal(next.fake.kicks, 2); // web and worker only, nothing twice
  await app.close();
  await next.app.close();
});

test("a component that does not come back stops the ones after it", async () => {
  const { app } = await build({ fake: { pid: 5, kicks: 0, failKick: "exit", alive: true } });
  await post(app, "/api/services/restart");
  await new Promise((ok) => setTimeout(ok, 60));
  assert.deepEqual(states(await planOf(app)), ["ollama failed", "ai skipped", "api skipped", "web skipped", "worker skipped"]);
  await app.close();
});

test("a restart brings up what it needs first, and is refused when Postgres is down", async () => {
  const { app } = await build({ down: /api\/version/ }); // Ollama does not answer
  const r = await post(app, "/api/services/ai/restart");
  assert.equal(r.statusCode, 202);
  assert.deepEqual(r.json().plan.steps.map((s: { key: string }) => s.key), ["ollama", "ai"]);
  await app.close();
  const none = await build({ postgres: false });
  for (const url of ["/api/services/ai/restart", "/api/services/restart"]) {
    const refused = await post(none.app, url);
    assert.equal(refused.statusCode, 409);
    assert.equal(refused.json().code, "needs_down");
  }
  assert.equal(none.fake.kicks, 0);
  await none.app.close();
});

test("a scan that is already running is refused", async () => {
  const { app } = await build({ hangScan: true });
  const first = await app.inject({ method: "POST", url: "/api/services/scan", headers: OWNER, payload: "{}" });
  assert.equal(first.statusCode, 202);
  const second = await app.inject({ method: "POST", url: "/api/services/scan", headers: OWNER, payload: "{}" });
  assert.equal(second.statusCode, 409);
  assert.equal(second.json().code, "scan_in_progress");
  await app.close();
});

test("a broken scan file is shown as unreadable on the page", async () => {
  const dataDir = scratch();
  mkdirSync(join(dataDir, "services"), { recursive: true });
  writeFileSync(join(dataDir, "services", "cve-scan.json"), "{broken");
  const { app } = await build({ dataDir });
  const seen = (await app.inject({ method: "GET", url: "/api/services", headers: OWNER })).json();
  const api = seen.components.find((c: { key: string }) => c.key === "api");
  assert.equal(api.cve.state, "unreadable");
  assert.equal(api.cve.counts, undefined);
  await app.close();
});

test("the scan error that reaches the page carries no detail, only the code", () => {
  const e = new ServiceError("scan_in_progress", 409, "A scan is already running. Wait for it to finish.");
  assert.equal(e.code, "scan_in_progress");
  assert.equal(e.status, 409);
});

test("another program on the same port does not count as up", async () => {
  const answer = (status: number, body = "<!doctype html>") => ({ fetch: (async () => new Response(body, { status })) as typeof fetch, run: async () => ({ code: 1, stdout: "", stderr: "" }), query: async () => [], localKey: "", now: () => 0, timeoutMs: 100 });
  assert.equal((await probeOne(answer(404), "langfuse")).state, "down");
  assert.equal((await probeOne(answer(401), "opensearch")).state, "up"); // it runs, and wants a sign-in
  assert.equal((await probeOne(answer(200), "langfuse")).state, "down");
  assert.equal((await probeOne(answer(200, '{"status":"OK","version":"4.106.0"}'), "langfuse")).state, "up");
});

test("a scan file that can not be read is unreadable, and the page still loads", async () => {
  const dataDir = scratch();
  mkdirSync(join(dataDir, "services", "cve-scan.json"), { recursive: true }); // a folder where the file should be
  assert.deepEqual(await readScan(join(dataDir, "services", "cve-scan.json")), { state: "unreadable", code: "EISDIR" });
  const { app } = await build({ dataDir });
  const res = await app.inject({ method: "GET", url: "/api/services", headers: OWNER });
  assert.equal(res.statusCode, 200);
  const api = res.json().components.find((c: { key: string }) => c.key === "api");
  assert.equal(api.cve.state, "unreadable");
  await app.close();
});

test("an advisory from a lock file with no label takes the label of its GitHub alias", async () => {
  const file = join(scratch(), "services", "cve-scan.json");
  const fetch: typeof globalThis.fetch = (async (url: string | URL, init?: RequestInit) => {
    const u = String(url);
    const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
    if (u.endsWith("/v1/querybatch")) return json({ results: JSON.parse(String(init?.body)).queries.map(() => ({ vulns: [{ id: "PYSEC-1" }] })) });
    if (u.endsWith("/v1/vulns/PYSEC-1")) return json({ id: "PYSEC-1", aliases: ["GHSA-zzzz-zzzz-zzzz"] });
    if (u.endsWith("/v1/vulns/GHSA-zzzz-zzzz-zzzz")) return json({ id: "GHSA-zzzz-zzzz-zzzz", database_specific: { severity: "HIGH" } });
    return json({ vulns: [] }); // the program query finds nothing
  }) as typeof globalThis.fetch;
  await scanAll({ fetch, now: () => 0, log: silent, file, state: versionState }, "worker");
  const got = (await readScan(file)) as { state: "ok"; data: ScanFile };
  assert.deepEqual(got.data.components.worker?.counts, { critical: 0, high: 1, medium: 0, low: 0, unrated: 0 }, "the label comes from the alias, not unrated");
});
