// The order of the library, for the shelf "Recently added": the books that became ready last come first, as the notifications tell it. Runs the real api against the test database.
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
const tag = randomUUID().slice(0, 8), ann = `ann-${tag}@example.com`, shelf = `order-${tag}`;
let api: ChildProcess, base = "";

const get = async (path: string) => (await (await fetch(base + path, { headers: { "tailscale-user-login": ann } })).json()) as { items: { id: number; title: string }[]; total?: number };

before(async () => {
  await db.query(readFileSync(join(root, "db/schema.sql"), "utf8"));
  await db.query("INSERT INTO collections (name) VALUES ($1)", [shelf]);
  // Found in this order. The first one found took longest to read, and the last two are not ready.
  const books: [string, string, string | null][] = [["Slow", "ready", "2026-12-03"], ["Quick", "ready", "2026-12-01"], ["Middle", "ready", "2026-12-02"], ["Waiting", "identified", null], ["Newest", "identified", null]];
  for (const [title, stage, at] of books) {
    await db.query(`INSERT INTO documents (sha256, path, file_ext, file_size, mtime, title, collection, stage, ready_at) VALUES ($1, $2, '.pdf', 1, 0, $3, $4, $5, $6)`, [randomUUID(), `/tmp/${tag}/${title}.pdf`, title, shelf, stage, at]);
  }
  const port = await new Promise<number>((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as { port: number }; s.close(() => ok(port)); }); });
  base = `http://127.0.0.1:${port}/api`;
  api = spawn(process.execPath, ["src/server.ts"], { cwd: join(root, "api"), stdio: "ignore",
    env: { ...process.env, LOCAL_KEY: "", DEV_USER: "", ALLOWED_USERS: ann, API_PORT: String(port), NATS_URL: "", AI_URL: "http://127.0.0.1:9" } });
  for (let i = 0; ; i++) { if ((await fetch(base + "/me", { headers: { "tailscale-user-login": ann } }).catch(() => null))?.status === 200) break; assert.ok(i < 150, "The api took too long"); await new Promise((ok) => setTimeout(ok, 100)); }
});

after(async () => {
  await db.query("DELETE FROM documents WHERE collection = $1", [shelf]);
  await db.query("DELETE FROM collections WHERE name = $1", [shelf]);
  api?.kill();
  await db.end();
});

test("books that became ready last come first, and those still being read come after them", async () => {
  const { items, total } = await get(`/library?sort=ready&collection=${shelf}`);
  assert.deepEqual(items.map((d) => d.title), ["Slow", "Middle", "Quick", "Newest", "Waiting"]);
  assert.equal(total, 5);
});

test("the next page goes on where the last one ended, also among books that are not ready", async () => {
  const all = (await get(`/library?sort=ready&collection=${shelf}`)).items;
  for (let i = 0; i < all.length; i++) {
    const rest = (await get(`/library?sort=ready&collection=${shelf}&after=${all[i].id}`)).items;
    assert.deepEqual(rest.map((d) => d.title), all.slice(i + 1).map((d) => d.title));
  }
});

test("newest first is still the order in which books were found", async () => {
  assert.deepEqual((await get(`/library?collection=${shelf}`)).items.map((d) => d.title), ["Newest", "Waiting", "Middle", "Quick", "Slow"]);
});
