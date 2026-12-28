// The profile. Runs the real api against the test database that `make test` has just made.
import assert from "node:assert/strict";
import { type ChildProcess, spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { createServer } from "node:net";
import { join } from "node:path";
import { after, before, test } from "node:test";
import pg from "pg";

const url = process.env.DATABASE_URL ?? "";
assert.match(url, /\/bookhound_test$/, "Only the test database may be used here. Run: make test");
const root = join(import.meta.dirname, "../.."), db = new pg.Pool({ connectionString: url, max: 3 });
const q = async (sql: string, params: unknown[] = []) => (await db.query(sql, params)).rows;
const tag = randomUUID().slice(0, 8), ann = `ann-${tag}@example.com`, ben = `ben-${tag}@example.com`;
let api: ChildProcess, base = "";

async function call(user: string, path: string, method = "GET", body?: unknown) {
  const res = await fetch(base + path, { method, headers: { "tailscale-user-login": user, "tailscale-user-name": "From Tailscale", ...(body ? { "content-type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  return { status: res.status, data: (await res.json().catch(() => null)) as any };
}

before(async () => {
  await q(readFileSync(join(root, "db/schema.sql"), "utf8"));
  const port = await new Promise<number>((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as { port: number }; s.close(() => ok(port)); }); });
  base = `http://127.0.0.1:${port}/api`;
  api = spawn(process.execPath, ["src/server.ts"], { cwd: join(root, "api"), stdio: "ignore",
    env: { ...process.env, LOCAL_KEY: "", DEV_USER: "", ALLOWED_USERS: `${ann},${ben}`, API_PORT: String(port), NATS_URL: "", AI_URL: "http://127.0.0.1:9" } });
  for (let i = 0; ; i++) { if ((await call(ann, "/me").catch(() => null))?.status === 200) return; assert.ok(i < 150, "The api took too long"); await new Promise((ok) => setTimeout(ok, 100)); }
});
after(async () => {
  for (const t of ["agent_runs", "searches", "accounts"]) await q(`DELETE FROM ${t} WHERE user_id = ANY($1)`, [[ann, ben]]);
  api.kill("SIGKILL"); await db.end();
});

test("a reader without a profile has the name of the sign-in, and no location", async () => {
  const { data } = await call(ann, "/me");
  assert.deepEqual([data.name, data.location, data.photo, data.owner], ["From Tailscale", "", false, true]);
});

test("name and location are kept apart, and one can change without the other", async () => {
  await call(ann, "/account", "PATCH", { location: "  Lagos,\n Nigeria " });
  assert.deepEqual([(await call(ann, "/me")).data.name, (await call(ann, "/me")).data.location], ["From Tailscale", "Lagos, Nigeria"]);
  await call(ann, "/account", "PATCH", { name: "Ann Obi" });
  assert.deepEqual([(await call(ann, "/me")).data.name, (await call(ann, "/me")).data.location], ["Ann Obi", "Lagos, Nigeria"]);
  await call(ann, "/account", "PATCH", { location: "" });
  assert.deepEqual([(await call(ann, "/me")).data.name, (await call(ann, "/me")).data.location], ["Ann Obi", ""]);
  assert.equal((await call(ann, "/account", "PATCH", { name: "  " })).status, 400);
  assert.equal((await call(ben, "/me")).data.name, "From Tailscale");
});

test("the profile counts only the reader's own history", async () => {
  await q(`INSERT INTO agent_runs (id, user_id, question, created_at) VALUES ($1, $2, 'Why?', '2020-05-01')`, [randomUUID(), ann]);
  await q(`INSERT INTO searches (id, user_id, query, mode, results, latency_ms) VALUES ($1, $2, 'ink', 'hybrid', 1, 1)`, [randomUUID(), ann]);
  const { data } = await call(ann, "/account");
  assert.deepEqual([data.questions, data.searches, data.books, data.since.slice(0, 4)], [1, 1, 0, "2020"]);
  assert.deepEqual((await call(ben, "/account")).data, { questions: 0, searches: 0, books: 0, since: null });
});

test("another sign-in service leads to the same account, once", async () => {
  await call(ann, "/account", "PATCH", { name: "Ann Obi" });
  const add = () => q(`INSERT INTO identities (provider, subject, user_id, email) VALUES ('google', $1, $2, $2)`, [`g-${tag}`, ann]);
  await add();
  await assert.rejects(add(), /identities_pkey/);
  await assert.rejects(q(`INSERT INTO identities (provider, subject, user_id) VALUES ('google', $1, 'nobody')`, [`x-${tag}`]), /identities_user_id_fkey/);
});
