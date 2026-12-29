// What a reader keeps for interviews. Runs the real api against the test database that `make test` has just made.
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
const tag = randomUUID().slice(0, 8), ann = `ann-${tag}`, ben = `ben-${tag}`;
let api: ChildProcess, base = "", log = "";

async function call(user: string, path: string, method = "GET", body?: unknown) {
  const res = await fetch(base + path, { method, headers: { "tailscale-user-login": user, ...(body ? { "content-type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  return { status: res.status, data: (await res.json().catch(() => null)) as any };
}

before(async () => {
  await q(readFileSync(join(root, "db/schema.sql"), "utf8"));
  const port = await new Promise<number>((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as { port: number }; s.close(() => ok(port)); }); });
  base = `http://127.0.0.1:${port}/api`;
  // Port 9 answers nobody: nothing here needs the AI service, which shows that no model is asked.
  api = spawn(process.execPath, ["src/server.ts"], { cwd: join(root, "api"), stdio: ["ignore", "pipe", "pipe"],
    env: { ...process.env, LOCAL_KEY: "", DEV_USER: "", ALLOWED_USERS: `${ann},${ben}`, API_PORT: String(port), LOG_LEVEL: "info", NATS_URL: "", AI_URL: "http://127.0.0.1:9", FEATURE_PERSONA_AGENTS: "on" } });
  api.stdout!.on("data", (d) => { log += d; }); api.stderr!.on("data", (d) => { log += d; });
  for (let i = 0; ; i++) { if ((await call(ann, "/me").catch(() => null))?.status === 200) return; assert.ok(i < 150, "The api took too long"); await new Promise((ok) => setTimeout(ok, 100)); }
});
after(async () => { await q(`DELETE FROM reader_stories WHERE user_id = ANY($1)`, [[ann, ben]]); api.kill("SIGKILL"); await db.end(); });

const PARTS = { situation: "We were late.", task: "", action: "I cut the scope.\n\nThen I told everyone.", result: "" };

test("a story is kept as it was typed, changed and really deleted", async () => {
  const made = await call(ann, "/stories", "POST", { title: "  The late   index ", ...PARTS });
  assert.equal(made.status, 200); assert.equal(made.data.title, "The late index"); assert.deepEqual(made.data.story, PARTS);
  const now = await call(ann, `/stories/${made.data.id}`, "PUT", { title: "The index", ...PARTS, result: "It worked." });
  assert.deepEqual([now.data.title, now.data.story.result], ["The index", "It worked."]);
  assert.deepEqual(await call(ann, `/stories/${made.data.id}`, "DELETE"), { status: 200, data: { ok: true } });
  assert.equal((await q(`SELECT 1 FROM reader_stories WHERE id = $1`, [made.data.id])).length, 0);
});

test("another reader can not see, change or delete a story", async () => {
  const { data } = await call(ann, "/stories", "POST", { title: "Mine", ...PARTS });
  assert.deepEqual((await call(ben, "/stories")).data, { on: true, stories: [] });
  assert.equal((await call(ben, `/stories/${data.id}`, "PUT", { title: "Yours", ...PARTS })).status, 404);
  assert.equal((await call(ben, `/stories/${data.id}`, "DELETE")).status, 404);
  assert.deepEqual((await call(ann, "/stories")).data.stories.map((s: { title: string }) => s.title), ["Mine"]);
});

test("a story without a title or a word, or one that is too long, is refused", async () => {
  for (const body of [{ ...PARTS }, { title: "Empty" }, { title: "x".repeat(121), ...PARTS }, { title: "Long", action: "x".repeat(2501) }, { title: "Odd", action: { a: 1 } }]) assert.equal((await call(ann, "/stories", "POST", body)).status, 400);
  await assert.rejects(q(`INSERT INTO reader_stories (user_id, title, story) VALUES ($1, 'Big', jsonb_build_object('action', repeat('x', 13000)))`, [ann]), /check constraint/);
});
