// Runs the real api against the test database that `make test` has just made. The stream test needs a NATS server:
// NATS_SERVER=/path/to/nats-server, or nats-server on the PATH. Without one it is skipped, and says so.
import assert from "node:assert/strict";
import { type ChildProcess, spawn, spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { mkdtempSync, readFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";
import pg from "pg";

const url = process.env.DATABASE_URL ?? "";
assert.match(url, /\/bookhound_test$/, "Only the test database may be used here. Run: make test");
const root = join(import.meta.dirname, "../.."), db = new pg.Pool({ connectionString: url, max: 3 });
const q = async (sql: string, params: unknown[] = []) => (await db.query(sql, params)).rows;
const running: ChildProcess[] = [], tag = randomUUID().slice(0, 8), ann = `ann-${tag}`, ben = `ben-${tag}`;
const nats = process.env.NATS_SERVER || spawnSync("which", ["nats-server"], { encoding: "utf8" }).stdout.trim();
let open = 0, secret = 0, direct = ""; // a document for everyone, one only ann may open, and an api with a broker address where nothing listens

const freePort = () => new Promise<number>((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as { port: number }; s.close(() => ok(port)); }); });
const until = async (what: string, ready: () => Promise<unknown>) => { for (let i = 0; i < 150; i++) { if (await ready().catch(() => false)) return; await new Promise((ok) => setTimeout(ok, 100)); } assert.fail(`${what} took too long`); };

async function api(env: Record<string, string>) {
  const port = await freePort(), base = `http://127.0.0.1:${port}/api`;
  running.push(spawn(process.execPath, ["src/server.ts"], { cwd: join(root, "api"), stdio: ["ignore", "ignore", "inherit"],
    env: { ...process.env, LOCAL_KEY: "", DEV_USER: "", ALLOWED_USERS: `${ann},${ben},cat-${tag}`, API_PORT: String(port), LOG_LEVEL: "fatal", NATS_TOKEN: "", ...env } }));
  await until("The api", async () => (await call(base, ann, "/me")).status === 200);
  return base;
}
async function call(base: string, user: string, path: string, method = "GET", body?: unknown) {
  const res = await fetch(base + path, { method, headers: { "tailscale-user-login": user, ...(body ? { "content-type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  return { status: res.status, data: (await res.json().catch(() => null)) as any };
}
const click = (more: object = {}) => ({ id: randomUUID(), session_id: randomUUID(), seq: 0, ago: 100, name: "document.click", surface: "library", document_id: open, position: 2, ...more });
const send = (base: string, user: string, ...events: object[]) => call(base, user, "/clicks", "POST", { v: 1, events });
const kept = async (user: string) => Number((await q(`SELECT count(*) AS n FROM clicks WHERE user_id = $1`, [user]))[0].n);

/** Collects what one reader's live view receives. */
function watch(base: string, user: string) {
  const stop = new AbortController(), lines: any[] = [];
  const joined = fetch(`${base}/activity/live`, { headers: { "tailscale-user-login": user }, signal: stop.signal }).then((res) => {
    void (async () => { let text = ""; for await (const part of res.body!.pipeThrough(new TextDecoderStream())) { text += part; const all = text.split("\n\n"); text = all.pop()!; for (const m of all) { const d = /^data: (.*)$/m.exec(m); if (d) lines.push(JSON.parse(d[1])); } } })().catch(() => {});
  });
  return { joined, lines, stop: () => stop.abort() };
}

before(async () => {
  await q(readFileSync(join(root, "db/schema.sql"), "utf8"));
  await q(`INSERT INTO collections (name, members) VALUES ($1, '{}'), ($2, $3)`, [`Open ${tag}`, `Ann ${tag}`, [ann]]);
  const add = async (collection: string) => (await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title) VALUES ($1, '/none', $2, '.pdf', 1, 0, $3) RETURNING id`, [randomUUID(), collection, `In ${collection}`]))[0].id;
  open = Number(await add(`Open ${tag}`)); secret = Number(await add(`Ann ${tag}`));
  direct = await api({ NATS_URL: `nats://127.0.0.1:${await freePort()}` });
});
const ends: (() => Promise<unknown>)[] = [];
after(async () => { for (const end of ends) await end(); for (const p of running) p.kill("SIGKILL"); await db.end(); });

test("a click that arrives twice is stored once", async () => {
  const c = click();
  assert.equal((await send(direct, ann, c, c)).status, 202);
  assert.equal((await send(direct, ann, c)).status, 202);
  assert.equal(await kept(ann), 1);
  await send(direct, ben, c); // the same id from someone else is another click, so nobody can block one of ann's
  assert.equal(await kept(ben), 1);
});

test("a broker that is away neither loses a click nor slows one down", async () => {
  const n = await kept(ann), start = performance.now();
  assert.deepEqual((await send(direct, ann, click())).data, { recording: true });
  assert.ok(performance.now() - start < 500);
  assert.equal(await kept(ann), n + 1);
  assert.equal((await call(direct, ann, "/activity")).data.streaming, false);
});

test("a typed query can not get in", async () => {
  const n = await kept(ann);
  assert.equal((await send(direct, ann, click({ surface: "what is my rash" }))).status, 400);
  assert.equal((await send(direct, ann, click({ target: "/search?q=rash" }))).status, 400);
  assert.equal(await kept(ann), n);
  await send(direct, ann, click({ query: "rash" })); // an unknown field is dropped
  assert.equal(await kept(ann), n + 1);
});

test("one reader never sees another, in totals or live", async () => {
  const a = watch(direct, ann), b = watch(direct, ben);
  await Promise.all([a.joined, b.joined]);
  await q(`DELETE FROM clicks WHERE user_id = $1`, [ben]);
  await send(direct, ann, click(), click({ document_id: secret }));
  await until("The live view", async () => a.lines.length === 2);
  assert.deepEqual(b.lines, []);
  const his = (await call(direct, ben, "/activity")).data;
  assert.deepEqual([his.trending, his.recent, his.surfaces, his.days.reduce((n: number, d: any) => n + d.clicks, 0)], [[], [], [], 0]);
  await send(direct, ben, click({ document_id: secret })); // he may not open it, so guessing its number records nothing
  assert.equal(await kept(ben), 0);
  a.stop(); b.stop();
});

test("a document the reader can no longer open leaves their own activity too", async () => {
  const ids = async () => { const d = (await call(direct, ann, "/activity")).data; return [...d.trending.map((x: any) => x.id), ...d.recent.map((x: any) => x.document_id), ...(await call(direct, ann, "/activity/export")).data.map((x: any) => x.document_id)]; };
  assert.ok((await ids()).includes(secret));
  await q(`UPDATE collections SET members = '{somebody}' WHERE name = $1`, [`Ann ${tag}`]);
  assert.ok(!(await ids()).includes(secret));
  await q(`UPDATE collections SET members = $2 WHERE name = $1`, [`Ann ${tag}`, [ann]]);
});

test("the first click after a search is what the Quality page counts", async () => {
  const search = randomUUID(), row = async () => (await q(`SELECT clicked_rank, clicked_document_id FROM searches WHERE id = $1`, [search]))[0];
  await q(`INSERT INTO searches (id, user_id, query, mode, results, latency_ms) VALUES ($1, $2, 'x', 'hybrid', 9, 1)`, [search, ann]);
  await send(direct, ben, click({ search_id: search, position: 7 }));
  assert.equal((await row()).clicked_rank, null);
  const session_id = randomUUID();
  await send(direct, ann, click({ session_id, seq: 5, search_id: search, position: 4 }), click({ session_id, seq: 2, search_id: search, position: 3 }));
  await send(direct, ann, click({ search_id: search, position: 1 }));
  assert.deepEqual(await row(), { clicked_rank: 3, clicked_document_id: String(open) });
});

test("off means nothing is stored, and deleting removes everything but the place in the book", async () => {
  await call(direct, ann, "/activity/recording", "PUT", { on: false });
  const n = await kept(ann);
  assert.deepEqual((await send(direct, ann, click())).data, { recording: false });
  assert.equal(await kept(ann), n);
  await call(direct, ann, "/activity/recording", "PUT", { on: true });
  for (const kind of ["open", "read"]) await call(direct, ann, "/events", "POST", { document_id: open, kind, page_no: 4 });
  await send(direct, ben, click());
  const his = await kept(ben);
  assert.equal((await call(direct, ann, "/activity", "DELETE")).data.clicks, n);
  assert.equal(await kept(ann), 0);
  assert.equal(await kept(ben), his);
  assert.deepEqual((await q(`SELECT kind FROM events WHERE user_id = $1`, [ann])).map((e) => e.kind), ["read"]);
  await call(direct, ann, "/activity?reading=1", "DELETE");
  assert.equal((await q(`SELECT 1 FROM events WHERE user_id = $1`, [ann])).length, 0);
});

test("recently opened shows each book once, newest first, with the search that led to it, and to nobody else", async () => {
  const cat = `cat-${tag}`, opened = async (user = cat) => (await call(direct, user, "/activity/opened")).data, ids = async () => (await opened()).items.map((x: any) => x.id);
  const many: number[] = [];
  for (let i = 0; i < 12; i++) many.push(Number((await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title) VALUES ($1, '/none', $2, '.pdf', 1, 0, $3) RETURNING id`, [randomUUID(), `Open ${tag}`, `Book ${i}`]))[0].id));
  assert.deepEqual(await opened(), { recording: true, items: [] });

  await send(direct, cat, ...many.map((document_id, i) => click({ document_id, seq: i, ago: 60_000 - i * 1000 })));
  assert.deepEqual(await ids(), [...many].reverse().slice(0, 10)); // ten, and the two oldest drop off
  await send(direct, cat, click({ document_id: many[0], ago: 0 }), click({ name: "button.click", document_id: many[1], ago: 0 })); // a button inside a book does not open it
  assert.deepEqual((await ids()).slice(0, 2), [many[0], many[11]]);
  assert.equal(new Set(await ids()).size, 10);

  // The result opens the book's page with the search on it. Read, pressed there, does not carry the search any more.
  const search = randomUUID(), session_id = randomUUID();
  await q(`INSERT INTO searches (id, user_id, query, mode, results, latency_ms) VALUES ($1, $2, 'raft consensus', 'hybrid', 9, 1)`, [search, cat]);
  await send(direct, cat, click({ session_id, seq: 1, ago: 0, document_id: many[3], search_id: search }));
  await send(direct, cat, click({ session_id, seq: 2, ago: 0, document_id: many[3], name: "page.click", surface: "doc" }));
  const [first, second] = (await opened()).items;
  assert.deepEqual([first.id, first.query, second.query], [many[3], "raft consensus", null]);
  await q(`DELETE FROM searches WHERE id = $1`, [search]); // taken out of Recent
  assert.deepEqual((({ id, query }) => [id, query])((await opened()).items[0]), [many[3], null]);

  assert.ok(!(await opened(ben)).items.some((x: any) => many.includes(x.id)));
  await q(`UPDATE documents SET collection = $2 WHERE id = $1`, [many[3], `Ann ${tag}`]); // moved to where this reader may not look
  assert.ok(!(await ids()).includes(many[3]));
  await call(direct, cat, "/activity/recording", "PUT", { on: false });
  assert.equal((await opened()).recording, false);
  await call(direct, cat, "/activity", "DELETE");
  assert.deepEqual((await opened()).items, []);
});

const broker = { skip: nats ? false : "no nats-server here" };
async function start(port: number, folder: string) {
  const p = spawn(nats, ["-c", join(root, "infra/nats.conf"), "-p", String(port), "-sd", folder], { stdio: "ignore", env: { ...process.env, NATS_TOKEN: "bhtest" } });
  running.push(p);
  await until("The broker", () => new Promise((ok) => { const s = createServer().once("error", () => ok(true)).listen(port, "127.0.0.1", () => s.close(() => ok(false))); }));
  return p;
}

test("clicks go through the stream, survive the broker stopping, and do not come back after a deletion", broker, async () => {
  const port = await freePort(), folder = mkdtempSync(join(tmpdir(), "clicks-"));
  let server = await start(port, folder);
  const base = await api({ NATS_URL: `nats://127.0.0.1:${port}`, NATS_TOKEN: "bhtest" }), streams = async () => (await call(base, ann, "/activity")).data.streaming;
  await until("The stream", streams);
  const { connect } = await import("@nats-io/transport-node"), { jetstream, jetstreamManager } = await import("@nats-io/jetstream");
  const nc = await connect({ port, token: "bhtest", maxReconnectAttempts: -1, reconnectTimeWait: 200 }), jsm = await jetstreamManager(nc);
  ends.push(() => nc.close());

  const one = click();
  await send(base, ann, one); await send(base, ann, one);
  await until("The consumer", async () => (await kept(ann)) === 1);
  assert.equal((await jsm.streams.info("CLICKS")).state.messages, 1); // the broker dropped the repeat before Postgres had to

  server.kill("SIGKILL");
  await until("Noticing", async () => !(await streams()));
  await send(base, ann, click());
  assert.equal(await kept(ann), 2); // written directly
  server = await start(port, folder);
  await until("The stream again", streams);
  await send(base, ann, click());
  await until("The consumer again", async () => (await kept(ann)) === 3);

  // A second look at the same log: a new consumer from the start changes nothing, because every click has its id.
  const last = (await jsm.streams.getMessage("CLICKS", { last_by_subj: "clicks.v1.>" }))!, old = last.string(), hers = last.subject.replace(/document\.click$/, ">");
  await jsm.consumers.delete("CLICKS", "store");
  await until("The replay", async () => (await jsm.consumers.info("CLICKS", "store")).num_pending === 0 && (await streams()));
  assert.equal(await kept(ann), 3);

  await send(base, ben, click());
  await call(base, ann, "/activity", "DELETE");
  assert.equal(await kept(ann), 0);
  assert.deepEqual((await jsm.streams.info("CLICKS", { subjects_filter: hers })).state.subjects ?? {}, {}); // hers are gone from the log
  assert.equal((await jsm.streams.info("CLICKS")).state.messages, 1); // and his is not
  await jetstream(nc).publish(last.subject, old); // a copy that turns up late
  await until("The late copy", async () => { const i = await jsm.consumers.info("CLICKS", "store"); return i.num_pending === 0 && i.num_ack_pending === 0; });
  assert.equal(await kept(ann), 0);
});

test("A reader reviews their own answers, and only those", async () => {
  const run = randomUUID();
  await q(`INSERT INTO agent_runs (id, user_id, question, answer, steps) VALUES ($1, $2, 'Why?', 'Because.', '[{"name":"plan"},{"name":"act"},{"name":"write"}]')`, [run, ann]);
  assert.equal((await call(direct, ann, "/reviews")).data.next.id, run);
  assert.equal((await call(direct, ben, "/reviews")).data.next, null);
  const wrong = { good: false, step: "act", note: " Missed the table ", mode: "table  not found" };
  assert.equal((await call(direct, ben, `/reviews/${run}`, "PUT", wrong)).status, 404);
  assert.equal((await call(direct, ann, `/reviews/${run}`, "PUT", { ...wrong, step: "luck" })).status, 400);
  assert.equal((await call(direct, ann, `/reviews/${run}`, "PUT", wrong)).status, 200);
  const { data } = await call(direct, ann, "/reviews");
  assert.deepEqual([data.next, data.waiting, data.done, data.good, data.paths, data.modes], [null, 0, 1, 0, [{ name: "plan > act", n: 1 }], [{ name: "table not found", n: 1 }]]);
  await call(direct, ann, `/reviews/${run}`, "PUT", { good: true, step: "act" }); // a changed mind leaves no trace of the mistake
  assert.deepEqual((await call(direct, ann, "/reviews")).data.paths, []);
  // The verdict is on its way to Langfuse in the newest state only, without the note.
  assert.deepEqual(await q(`SELECT name, value, kind FROM score_outbox WHERE run_id = $1 ORDER BY name`, [run]), [{ name: "reader: failed first", value: "nothing", kind: "CATEGORICAL" }, { name: "reader: good", value: "1", kind: "BOOLEAN" }]);
  await q(`DELETE FROM agent_runs WHERE id = $1`, [run]);
});

test("What the evaluators said is shown after the person has decided, and says why the answer was picked", async () => {
  // Outside the random share, which would be a reason by itself.
  const [plain, picked] = (await q(`SELECT x FROM (SELECT gen_random_uuid() AS x FROM generate_series(1, 200)) y WHERE NOT in_random_share(x) LIMIT 2`)).map((r: any) => r.x);
  for (const id of [plain, picked]) await q(`INSERT INTO agent_runs (id, user_id, question, answer) VALUES ($1, $2, 'Why?', 'Because.')`, [id, ann]);
  await q(`INSERT INTO evaluations (run_id, evaluator, version, status, verdicts, chosen, why) VALUES ($1, 'code', '1', 'done', '{"cited":"pass"}', 'disagreement', ''), ($1, 'judge', '1', 'done', '{"acceptable":"fail"}', NULL, 'OPINION')`, [picked]);
  const before = (await call(direct, ann, "/reviews")).data;
  assert.deepEqual([before.next.id, before.next.chosen], [picked, "disagreement"]);
  assert.ok(!JSON.stringify(before).includes("OPINION"), "an opinion seen first would lead the person");
  const { data } = await call(direct, ann, `/reviews/${picked}`, "PUT", { good: false, step: "write", note: "x" });
  assert.deepEqual(data.evaluators.map((e: any) => [e.evaluator, e.verdicts.acceptable, e.why]), [["judge", "fail", "OPINION"]]);
  assert.equal((await q(`SELECT chosen FROM reviews WHERE run_id = $1`, [picked]))[0].chosen, "disagreement");
  await call(direct, ann, `/reviews/${plain}`, "PUT", { good: true });
  assert.equal((await q(`SELECT chosen FROM reviews WHERE run_id = $1`, [plain]))[0].chosen, "reader");
  await q(`DELETE FROM agent_runs WHERE id = ANY($1::uuid[])`, [[plain, picked]]);
});
