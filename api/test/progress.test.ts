// The search progress route: every run oldest first, with its codes and numbers, and nothing that names a question or a book. Runs the real api against the test database.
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
const root = join(import.meta.dirname, "../.."), db = new pg.Pool({ connectionString: url, max: 2 });
const tag = randomUUID().slice(0, 8), ann = `ann-${tag}@example.com`;
const secret = `Secret term ${tag}`, title = `Secret title ${tag}`;
let api: ChildProcess, base = "";
const ids: number[] = [];

before(async () => {
  await db.query(readFileSync(join(root, "db/schema.sql"), "utf8"));
  const port = await new Promise<number>((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as { port: number }; s.close(() => ok(port)); }); });
  base = `http://127.0.0.1:${port}/api`;
  api = spawn(process.execPath, ["src/server.ts"], { cwd: join(root, "api"), stdio: "ignore",
    env: { ...process.env, LOCAL_KEY: "", DEV_USER: "", ALLOWED_USERS: ann, API_PORT: String(port), NATS_URL: "", AI_URL: "http://127.0.0.1:9" } });
  for (let i = 0; ; i++) { if ((await fetch(base + "/me", { headers: { "tailscale-user-login": ann } }).catch(() => null))?.status === 200) break; assert.ok(i < 150, "The api took too long"); await new Promise((ok) => setTimeout(ok, 100)); }

  const stored = (at: string, n: number) => db.query(
    `INSERT INTO eval_runs (suite, config, metrics, failures, cases, created_at) VALUES ('progress', $1, $2, '[]', $3, $4) RETURNING id`,
    [
      JSON.stringify({ app: "0.12.0", commit: "abc1234", embedding: "model", library: "x".repeat(12), set: { hash: "h".repeat(16), books: 2, questions: 4, rule: { terms: 15 } },
        run: { books_present: 2, missing: 0, questions_run: 4, comparable: true, comparable_with: { first: null, previous: null } }, search: { k: 10 }, passages: { books: 2, chunks: n, hash: "p" }, halves: { held_out: 2 }, method: { unit: "page" },
        terms: [secret], titles: [title] }),
      JSON.stringify({ held_out: { hybrid: { "ndcg@10": { mean: 0.5, low: 0.4, high: 0.6 } } } }),
      JSON.stringify([{ n: 1, book: 1, half: "held_out", v: { hybrid: [1, 1, 1] }, term: secret }]),
      at,
    ]);
  ids.push(Number((await stored("2026-12-02T10:00:00Z", 10)).rows[0].id));
  ids.push(Number((await stored("2026-12-01T10:00:00Z", 9)).rows[0].id));
});

after(async () => {
  await db.query(`DELETE FROM eval_runs WHERE id = ANY($1::bigint[])`, [ids]);
  api?.kill();
  await db.end();
});

test("the progress runs come oldest first, and only codes and numbers leave the server", async () => {
  const res = await fetch(base + "/quality/progress", { headers: { "tailscale-user-login": ann } });
  assert.equal(res.status, 200);
  const text = await res.text();
  assert.ok(!text.includes(secret), "a term of a question is never sent");
  assert.ok(!text.includes(title), "a title is never sent");
  assert.ok(!text.includes('"cases"') && !text.includes('"failures"'), "no question-by-question data is sent");
  const runs = JSON.parse(text).runs.filter((r: { id: number }) => ids.includes(r.id));
  assert.equal(runs.length, 2);
  assert.ok(runs[0].at <= runs[1].at, "the oldest run comes first");
  assert.deepEqual(Object.keys(runs[0].config).sort(), ["app", "commit", "embedding", "halves", "library", "method", "passages", "run", "search", "set"], "only the named keys of the config");
  assert.equal(runs[0].metrics.held_out.hybrid["ndcg@10"].mean, 0.5);
});
