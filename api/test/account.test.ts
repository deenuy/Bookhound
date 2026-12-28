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
const tag = randomUUID().slice(0, 8), ann = `ann-${tag}@example.com`, ben = `ben-${tag}@example.com`, cal = `cal-${tag}@example.com`, dot = `dot-${tag}@example.com`;
const CHROME_MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36";
const SAFARI_PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1";
let api: ChildProcess, base = "";
const made: { documents: number[]; collections: string[] } = { documents: [], collections: [] };

/** A request as one reader. A cookie is sent when given, and the cookie a response sets is returned. */
async function as(user: string, path: string, opts: { method?: string; body?: unknown; cookie?: string; agent?: string } = {}) {
  const headers: Record<string, string> = { "tailscale-user-login": user, "tailscale-user-name": "From Tailscale" };
  if (opts.body) headers["content-type"] = "application/json";
  if (opts.cookie) headers.cookie = `bh_session=${opts.cookie}`;
  if (opts.agent) headers["user-agent"] = opts.agent;
  const res = await fetch(base + path, { method: opts.method ?? "GET", headers, body: opts.body ? JSON.stringify(opts.body) : undefined });
  return { status: res.status, data: (await res.json().catch(() => null)) as any, cookie: /bh_session=([\w-]+)/.exec(res.headers.get("set-cookie") ?? "")?.[1] ?? "" };
}
const call = (user: string, path: string, method = "GET", body?: unknown) => as(user, path, { method, body });

before(async () => {
  await q(readFileSync(join(root, "db/schema.sql"), "utf8"));
  const port = await new Promise<number>((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as { port: number }; s.close(() => ok(port)); }); });
  base = `http://127.0.0.1:${port}/api`;
  api = spawn(process.execPath, ["src/server.ts"], { cwd: join(root, "api"), stdio: "ignore",
    env: { ...process.env, LOCAL_KEY: "", DEV_USER: "", ALLOWED_USERS: `${ann},${ben},${cal},${dot}`, HOST_LABEL: "Test mini", API_PORT: String(port), NATS_URL: "", AI_URL: "http://127.0.0.1:9" } });
  for (let i = 0; ; i++) { if ((await call(ann, "/me").catch(() => null))?.status === 200) return; assert.ok(i < 150, "The api took too long"); await new Promise((ok) => setTimeout(ok, 100)); }
});
after(async () => {
  for (const t of ["agent_runs", "searches", "accounts", "notification_prefs"]) await q(`DELETE FROM ${t} WHERE user_id = ANY($1)`, [[ann, ben, cal, dot]]);
  if (made.documents.length) await q(`DELETE FROM documents WHERE id = ANY($1)`, [made.documents]);
  if (made.collections.length) await q(`DELETE FROM collections WHERE name = ANY($1)`, [made.collections]);
  api.kill("SIGKILL"); await db.end();
});

test("a reader without a profile has the name of the sign-in, no location and the computer's name", async () => {
  const { data } = await call(ann, "/me");
  assert.deepEqual([data.name, data.location, data.photo, data.owner], ["From Tailscale", "", false, true]);
  assert.equal((await call(ann, "/account")).data.computer, "Test mini");
});

test("name and location are kept apart, and one can change without the other", async () => {
  await call(ann, "/account/profile", "POST", { location: "  Lagos,\n Nigeria " });
  assert.deepEqual([(await call(ann, "/me")).data.name, (await call(ann, "/me")).data.location], ["From Tailscale", "Lagos, Nigeria"]);
  await call(ann, "/account/profile", "POST", { name: "Ann Obi" });
  assert.deepEqual([(await call(ann, "/me")).data.name, (await call(ann, "/me")).data.location], ["Ann Obi", "Lagos, Nigeria"]);
  await call(ann, "/account/profile", "POST", { location: "" });
  assert.deepEqual([(await call(ann, "/me")).data.name, (await call(ann, "/me")).data.location], ["Ann Obi", ""]);
  assert.equal((await call(ann, "/account/profile", "POST", { name: "  " })).status, 400);
  assert.equal((await call(ben, "/me")).data.name, "From Tailscale");
});

test("the profile counts only the reader's own history", async () => {
  await q(`INSERT INTO agent_runs (id, user_id, question, created_at) VALUES ($1, $2, 'Why?', '2020-05-01')`, [randomUUID(), ann]);
  await q(`INSERT INTO searches (id, user_id, query, mode, results, latency_ms) VALUES ($1, $2, 'ink', 'hybrid', 1, 1)`, [randomUUID(), ann]);
  const { data } = await call(ann, "/account");
  assert.deepEqual([data.questions, data.searches, data.books, data.since.slice(0, 4)], [1, 1, 0, "2020"]);
  const b = (await call(ben, "/account")).data;
  assert.deepEqual([b.questions, b.searches, b.books, b.since], [0, 0, 0, null]);
});

test("the collections counted are those the reader may see", async () => {
  const open = `count-open-${process.pid}`, shut = `count-shut-${process.pid}`;
  const count = async (who: string) => (await call(who, "/account")).data.collections as number;
  const before = { ann: await count(ann), ben: await count(ben) };
  await q(`INSERT INTO collections (name, members) VALUES ($1, '{}'), ($2, $3)`, [open, shut, [ben]]);
  made.collections.push(open, shut);
  assert.equal(await count(ann), before.ann + 1);
  assert.equal(await count(ben), before.ben + 2);
});

test("the time zone is one the system knows, and it is kept with the notification settings", async () => {
  assert.equal((await call(ann, "/account/profile", "POST", { zone: "europe/london" })).status, 200);
  assert.equal((await call(ann, "/account/profile")).data.zone, "Europe/London");
  assert.equal((await call(ann, "/notices/settings")).data.zone, "Europe/London");
  for (const bad of ["+05:00", "Mars/Olympus", ""]) {
    assert.equal((await call(ann, "/account/profile", "POST", { name: "Ann Other", zone: bad })).status, 400, bad);
  }
  assert.equal((await call(ann, "/me")).data.name, "Ann Obi", "a refused zone changes nothing else");
  assert.equal((await call(ann, "/account/profile")).data.zone, "Europe/London");
  assert.equal((await call(ben, "/account/profile")).data.zone, null, "another reader has not chosen one");
});

test("a browser's zone is only a first guess for notifications, and a zone chosen on the account page is kept", async () => {
  assert.equal((await call(ann, "/notices/settings", "PUT", { zone_guess: "Asia/Tokyo" })).data.zone, "Europe/London");
  assert.equal((await call(ben, "/notices/settings", "PUT", { zone_guess: "Asia/Tokyo" })).data.zone, "Asia/Tokyo");
  assert.equal((await call(ben, "/notices/settings", "PUT", { zone_guess: "Pacific/Auckland" })).data.zone, "Asia/Tokyo");
  assert.equal((await call(ben, "/notices/settings")).data.zone, "Asia/Tokyo");
});

test("the devices that are signed in are the reader's own, and signing out the others keeps this one", async () => {
  const mac = await as(cal, "/account/password", { method: "POST", body: { password: "correct horse" }, agent: CHROME_MAC });
  assert.equal(mac.status, 200);
  assert.ok(mac.cookie, "setting a password signs this device in");
  const phone = await as(cal, "/signin", { method: "POST", body: { password: "correct horse" }, agent: SAFARI_PHONE });
  assert.equal(phone.status, 200);
  assert.equal((await as(cal, "/account")).status, 401, "without a cookie the account is locked");

  const seen = (await as(cal, "/account/sessions", { cookie: mac.cookie })).data.sessions;
  assert.deepEqual(Object.keys(seen[0]).sort(), ["current", "device", "started"], "a token never leaves the server");
  assert.deepEqual(seen.map((s: any) => [s.device, s.current]).sort(), [["Chrome on Mac", true], ["Safari on iPhone", false]]);
  assert.deepEqual((await as(ann, "/account/sessions")).data.sessions, [], "another reader sees no devices");
  assert.deepEqual((await as(ben, "/account/sessions")).data.sessions, []);

  assert.deepEqual((await as(ann, "/account/sessions", { method: "DELETE" })).data, { ok: true, signed_out: 0 }, "another reader can not sign out these devices");
  assert.equal((await as(cal, "/account", { cookie: phone.cookie })).status, 200);

  assert.deepEqual((await as(cal, "/account/sessions", { method: "DELETE", cookie: phone.cookie })).data, { ok: true, signed_out: 1 });
  assert.equal((await as(cal, "/account", { cookie: mac.cookie })).status, 401, "the other device is signed out");
  assert.equal((await as(cal, "/account", { cookie: phone.cookie })).status, 200, "this device stays signed in");
  assert.deepEqual((await as(cal, "/account/sessions", { cookie: phone.cookie })).data.sessions.map((s: any) => [s.device, s.current]), [["Safari on iPhone", true]]);
});

test("another sign-in service leads to the same account, once", async () => {
  await call(ann, "/account/profile", "POST", { name: "Ann Obi" });
  const add = () => q(`INSERT INTO identities (provider, subject, user_id, email) VALUES ('google', $1, $2, $2)`, [`g-${tag}`, ann]);
  await add();
  await assert.rejects(add(), /identities_pkey/);
  await assert.rejects(q(`INSERT INTO identities (provider, subject, user_id) VALUES ('google', $1, 'nobody')`, [`x-${tag}`]), /identities_user_id_fkey/);
});

test("the profile is read and saved in one place, and saving answers with what is stored", async () => {
  const jpeg = Buffer.from([0xff, 0xd8, 0xff, 0xd9]).toString("base64");
  assert.deepEqual((await call(dot, "/account/profile")).data, { login: dot, name: "From Tailscale", location: "", zone: null, photo: false });
  const saved = await call(dot, "/account/profile", "POST", { name: "Cal Day", location: "Oslo", zone: "Europe/Oslo", jpeg });
  assert.deepEqual(saved.data, { login: dot, name: "Cal Day", location: "Oslo", zone: "Europe/Oslo", photo: true });
  assert.equal((await call(dot, "/account/profile", "POST", { location: "Bergen" })).data.photo, true, "a picture that is left out stays");
  assert.equal((await call(dot, "/account/profile", "POST", { name: "Nobody", jpeg: "bm90IGEgcGljdHVyZQ==" })).status, 400);
  assert.equal((await call(dot, "/account/profile", "POST", { name: "Nobody", zone: "Mars/Base" })).status, 400);
  assert.equal((await call(dot, "/account/profile", "POST", { jpeg: null })).data.photo, false);
  assert.deepEqual((await call(dot, "/account/profile")).data, { login: dot, name: "Cal Day", location: "Bergen", zone: "Europe/Oslo", photo: false });
});
