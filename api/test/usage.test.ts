// AI usage: counting, prices and the budget. Runs the real api against the test database that `make test` has just made.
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
const paid = `paid-${tag}`, home = `home-${tag}`;

async function call(user: string, path: string, method = "GET", body?: unknown) {
  const res = await fetch(base + path, { method, headers: { "tailscale-user-login": user, ...(body ? { "content-type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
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
  await q(`DELETE FROM model_calls WHERE model LIKE $1`, [`%${tag}`]); await q(`DELETE FROM model_prices WHERE model LIKE $1`, [`%${tag}`]); await q(`DELETE FROM app_state WHERE key = 'ai_budget'`);
  api.kill("SIGKILL"); await db.end();
});

const add = (model: string, user: string | null, o: { own?: boolean; feature?: string; run?: string; ok?: boolean; days?: number; cost?: number | null } = {}) =>
  q(`INSERT INTO model_calls (purpose, model, input_tokens, cached_tokens, output_tokens, latency_ms, feature, user_id, own, cost_usd, run_id, ok, created_at)
     VALUES ('write', $1, 1000000, 500000, 100000, 5, $2, $3, $4, $5, $6, $7, now() - make_interval(days => $8))`, [model, o.feature ?? "ask", user, o.own ?? false, o.cost ?? null, o.run ?? null, o.ok ?? true, o.days ?? 0]);
const model = (data: any, name: string) => data.models.find((m: any) => m.name === name);
const holds = { model: paid, input: 2, cached: 1, output: 10, since: "2020-01-01" };

test("the owner sees all use, and a reader only their own", async () => {
  await add(home, ann, { own: true, cost: 0 }); await add(home, ben, { own: true, cost: 0, run: randomUUID() }); await add(home, null, { own: true, cost: 0, feature: "reading" }); await add(paid, ann, { days: 20, ok: false });
  const all = (await call(ann, "/usage")).data, own = (await call(ben, "/usage")).data;
  assert.equal(model(all, home).calls, 3);
  assert.equal(model(all, home).own, true);
  assert.deepEqual([model(own, home).calls, model(own, paid), own.readers, own.budget, own.month, own.questions.n], [1, undefined, [], undefined, undefined, 1]);
  assert.ok(all.readers.some((r: any) => r.name === ben));
});

test("the period, the feature and the days of the chart agree with the total", async () => {
  assert.equal(model((await call(ann, "/usage?days=7")).data, paid), undefined);
  assert.equal(model((await call(ann, "/usage?feature=reading")).data, home).calls, 1);
  for (const days of [7, 30, 90, 365]) {
    const { data } = await call(ben, `/usage?days=${days}`);
    assert.equal(data.buckets.reduce((a: number, b: any) => a + b.input + b.output, 0), data.total.input + data.total.output);
    assert.equal(data.buckets.length, days > 30 ? Math.ceil(days / 7) : days);
  }
  assert.equal((await call(ann, "/usage?days=5&feature=x'")).data.days, 30);
});

test("a price reaches the calls that had none, and the same day corrects it", async () => {
  assert.deepEqual([model((await call(ann, "/usage")).data, paid).unpriced, model((await call(ann, "/usage")).data, paid).cost], [1, 0]);
  assert.deepEqual((await call(ann, "/usage/prices", "POST", holds)).data, { ok: true, rated: 1 });
  assert.equal(model((await call(ann, "/usage")).data, paid).cost, 0.5 * 2 + 0.5 * 1 + 0.1 * 10);
  await call(ann, "/usage/prices", "POST", { ...holds, input: 4 });
  assert.equal(model((await call(ann, "/usage")).data, paid).cost, 0.5 * 4 + 0.5 * 1 + 0.1 * 10);
  // A later price leaves the older call as it was, and work at home stays free.
  await call(ann, "/usage/prices", "POST", { ...holds, input: 100, since: new Date(Date.now() - 86400e3).toISOString().slice(0, 10) });
  const { data } = await call(ann, "/usage");
  assert.deepEqual([model(data, paid).cost, model(data, home).cost], [3.5, 0]);
  assert.equal(data.prices.find((p: any) => p.model === paid).input_usd, 100);
  assert.ok(data.prices.find((p: any) => p.model === paid).would_cost >= 4 * (0.5 * 100 + 0.5 + 1));
});

test("only the owner sets prices and the budget, and nonsense is refused", async () => {
  assert.equal((await call(ben, "/usage/prices", "POST", holds)).status, 403);
  assert.equal((await call(ben, "/usage/budget", "PUT", { usd: 5 })).status, 403);
  for (const bad of [{ model: "" }, { input: -1 }, { input: "2" }, { output: null }, { since: "soon" }]) assert.equal((await call(ann, "/usage/prices", "POST", { ...holds, ...bad })).status, 400);
  assert.equal((await call(ann, "/usage/budget", "PUT", { usd: "many" })).status, 400);
  await call(ann, "/usage/budget", "PUT", { usd: 5, stop: true });
  assert.deepEqual((await call(ann, "/usage")).data.budget, { usd: 5, stop: true });
  await call(ann, "/usage/budget", "PUT", { usd: null });
  assert.equal((await call(ann, "/usage")).data.budget, null);
});
