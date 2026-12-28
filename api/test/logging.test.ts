// The logs and the errors of the api, checked against a fake Python service and a port where nothing listens.
// No database is needed: the routes used here answer before sign-in, or fail before they reach it.
import assert from "node:assert/strict";
import { type ChildProcess, spawn } from "node:child_process";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { after, before, test } from "node:test";
import Fastify from "fastify";
import { acceptId, loggerOptions, scrub, userRef } from "../src/log.ts";

const LOGIN = "someone.private@example.test";

test("scrub removes URLs with their queries, mail, host names, addresses and tokens, as the Python copy does", () => {
  assert.equal(scrub("GET https://x.example/search?q=secret+words done"), "GET [url] done");
  assert.equal(scrub("mail someone@example.com"), "mail [email]");
  assert.equal(scrub("host mini.example.ts.net port 9201 at 127.0.0.1:9201"), "host [host] port 9201 at [address]");
  assert.equal(scrub("token abcDEF1234567890abcDEF1234567890 ok"), "token [token] ok");
  assert.equal(scrub("request 3f9a1c0be247 fine"), "request 3f9a1c0be247 fine");
});

test("scrub removes paths and quoted text, but keeps a plain name", () => {
  assert.equal(scrub("open /Users/someone/Books/Private Title.pdf"), "open [path]"); // a space in the name does not leak the rest
  assert.equal(scrub("Question: 'what is my secret'"), "Question: '...'");
  assert.equal(scrub("TypeError: 'NoneType' object has no attribute"), "TypeError: 'NoneType' object has no attribute");
  assert.equal(scrub("x".repeat(500)).length, 300);
});

test("a login is written as the same short hash as in Python", () => {
  assert.equal(userRef("local"), "25bf8e1a2393"); // sha256("local") as the Python service computes it, first 12 characters
  assert.equal(userRef(""), "");
  assert.ok(!userRef(LOGIN).includes("example"));
});

test("a request id is accepted only with a safe shape", () => {
  assert.equal(acceptId("abc12345-XYZ_9"), "abc12345-XYZ_9");
  assert.equal(acceptId("short"), undefined);
  assert.equal(acceptId("has spaces and \n newlines"), undefined);
  assert.equal(acceptId("a".repeat(65)), undefined);
  assert.equal(acceptId(undefined), undefined);
});

// ---- a running api, with a fake Python service that records what it is sent

let fake: Server, fakeUrl = "", seen: { path: string; id?: string; user?: string }[] = [];
const proc: ChildProcess[] = [];
const lines: string[] = [];

async function startApi(env: Record<string, string>): Promise<{ base: string; child: ChildProcess; logs: () => any[] }> {
  const port = await freePort();
  const child = spawn(process.execPath, ["src/server.ts"], {
    cwd: new URL("../", import.meta.url).pathname, stdio: ["ignore", "pipe", "pipe"],
    env: { ...process.env, DATABASE_URL: "postgresql://bookhound:none@127.0.0.1:1/none", LOCAL_KEY: "", DEV_USER: "", ALLOWED_USERS: LOGIN,
      API_PORT: String(port), LOG_LEVEL: "info", AI_URL: fakeUrl, NATS_URL: "", ...env },
  });
  proc.push(child);
  const out: string[] = [];
  child.stdout!.on("data", (d) => out.push(...String(d).split("\n").filter(Boolean)));
  child.stderr!.on("data", (d) => out.push(...String(d).split("\n").filter(Boolean)));
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) {
    if (await fetch(`${base}/api/me`).then(() => true, () => false)) break;
    await new Promise((ok) => setTimeout(ok, 100));
  }
  return { base, child, logs: () => out.map((l) => { try { return JSON.parse(l); } catch { return { raw: l }; } }) };
}

async function freePort(): Promise<number> {
  return new Promise((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as AddressInfo; s.close(() => ok(port)); }); });
}

before(async () => {
  fake = createServer((req, res) => {
    seen.push({ path: req.url ?? "", id: req.headers["x-request-id"] as string, user: req.headers["x-user"] as string });
    if (req.url?.startsWith("/search")) { res.writeHead(500, { "content-type": "application/json" }); res.end(JSON.stringify({ detail: "boom", request_id: req.headers["x-request-id"] })); return; }
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({ waiting: 0, paused: false, worker: "idle", active: [], folders: [], counts: {}, total: 0 }));
  });
  await new Promise<void>((ok) => fake.listen(0, "127.0.0.1", () => ok()));
  fakeUrl = `http://127.0.0.1:${(fake.address() as AddressInfo).port}`;
});

after(() => { for (const p of proc) p.kill("SIGKILL"); fake.close(); });

test("the caller's request id is kept, passed to the Python service and returned", async () => {
  const api = await startApi({});
  const id = "req-test-0001";
  const res = await fetch(`${api.base}/api/ready`, { headers: { "x-request-id": id, "tailscale-user-login": LOGIN } });
  assert.equal(res.headers.get("x-request-id"), id);
  assert.equal(seen.at(-1)?.id, id, "the Python service received the same id");
  assert.equal(seen.at(-1)?.user, LOGIN, "the verified login still goes to Python, in the header and nowhere in the log");
  api.child.kill("SIGTERM");
});

test("a malformed id is replaced, and an id is given when none is sent", async () => {
  const api = await startApi({});
  const res = await fetch(`${api.base}/api/ready`, { headers: { "x-request-id": "bad id!!", "tailscale-user-login": LOGIN } });
  const got = res.headers.get("x-request-id") ?? "";
  assert.match(got, /^[a-f0-9]{12}$/);
  assert.notEqual(got, "bad id!!");
  api.child.kill("SIGTERM");
});

test("an unreachable Python service is a 503 with a code and one warning, and the login is not logged", async () => {
  const api = await startApi({ AI_URL: "http://127.0.0.1:1" });
  const res = await fetch(`${api.base}/api/ready`, { headers: { "tailscale-user-login": LOGIN } });
  assert.equal(res.status, 503);
  const warned = (await res.json()) as { ok: boolean };
  assert.equal(warned.ok, false);
  await new Promise((ok) => setTimeout(ok, 300));
  const logs = api.logs();
  assert.ok(logs.some((l) => l.event === "upstream.unreachable" && l.component === "ai" && l.code === "AI_UNREACHABLE"), "upstream line");
  assert.ok(!JSON.stringify(logs).includes(LOGIN), "the login is not in the log");
  api.child.kill("SIGTERM");
});

test("a 5xx from the library hides the cause from the caller and logs it once with the reference", async () => {
  const api = await startApi({ DATABASE_URL: "postgresql://bookhound:none@127.0.0.1:1/none" });
  const id = "ref-test-0002";
  const res = await fetch(`${api.base}/api/library`, { headers: { "x-request-id": id, "tailscale-user-login": LOGIN } });
  const body = (await res.json()) as { error: string; code: string; request_id: string };
  assert.equal(res.status, 500);
  assert.equal(body.code, "INTERNAL");
  assert.equal(body.request_id, id);
  assert.ok(!/ECONNREFUSED|127\.0\.0\.1|postgresql/.test(JSON.stringify(body)), "no internals in the reply");
  await new Promise((ok) => setTimeout(ok, 300));
  const failed = api.logs().filter((l) => l.event === "request.failed" && l.request_id === id);
  assert.equal(failed.length, 1, "logged once");
  assert.equal(failed[0].level, "error");
  api.child.kill("SIGTERM");
});

test("SIGTERM stops the api cleanly with exit code 0 and says so", async () => {
  const api = await startApi({});
  const exit = new Promise<number | null>((ok) => api.child.once("exit", (code) => ok(code)));
  api.child.kill("SIGTERM");
  assert.equal(await exit, 0);
  assert.ok(api.logs().some((l) => l.event === "service.stopping" && l.signal === "SIGTERM"));
});

test("a stream may run for longer than the time limit, which is only for its start", async () => {
  const slow = createServer((req, res) => {
    if (req.url === "/late") return void setTimeout(() => res.end("{}"), 900);
    res.writeHead(200, { "content-type": "text/event-stream" });
    res.write("data: first\n\n");
    setTimeout(() => res.end("data: last\n\n"), 900);
  });
  await new Promise<void>((ok) => slow.listen(0, "127.0.0.1", () => ok()));
  process.env.AI_URL = `http://127.0.0.1:${(slow.address() as AddressInfo).port}`; // read when ai.ts is first loaded
  const { forward } = await import("../src/ai.ts");
  const app = Fastify();
  app.get("/ask", forward(() => "/ask", { timeout: 300 }));
  app.get("/late", forward(() => "/late", { timeout: 300 }));
  const base = await app.listen({ host: "127.0.0.1", port: 0 });
  assert.equal(await (await fetch(`${base}/ask`)).text(), "data: first\n\ndata: last\n\n");
  const late = await fetch(`${base}/late`);
  assert.equal(late.status, 504);
  assert.equal(((await late.json()) as { code: string }).code, "AI_TIMEOUT");
  await app.close();
  slow.closeAllConnections();
  slow.close();
});

test("an error's stack keeps the code locations and never repeats the message", () => {
  const { stack, message } = loggerOptions().serializers.err(new Error("invalid title Private Memoirs\nof a second line"));
  assert.match(stack, /^\s+at /);
  assert.ok(!stack.includes("Memoirs") && !stack.includes("second line"));
  assert.ok(message.length <= 300);
});
