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

async function start(flag: string) {
  const port = await new Promise<number>((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as { port: number }; s.close(() => ok(port)); }); });
  base = `http://127.0.0.1:${port}/api`;
  // Port 9 answers nobody: nothing here needs the AI service, which shows that no model is asked.
  api = spawn(process.execPath, ["src/server.ts"], { cwd: join(root, "api"), stdio: ["ignore", "pipe", "pipe"],
    env: { ...process.env, LOCAL_KEY: "", DEV_USER: "", ALLOWED_USERS: `${ann},${ben}`, API_PORT: String(port), LOG_LEVEL: "info", NATS_URL: "", AI_URL: "http://127.0.0.1:9", FEATURE_PERSONA_AGENTS: flag } });
  api.stdout!.on("data", (d) => { log += d; }); api.stderr!.on("data", (d) => { log += d; });
  for (let i = 0; ; i++) { if ((await call(ann, "/me").catch(() => null))?.status === 200) return; assert.ok(i < 150, `The api took too long. ${log.slice(-500)}`); await new Promise((ok) => setTimeout(ok, 100)); }
}
before(async () => { await q(readFileSync(join(root, "db/schema.sql"), "utf8")); await start("on"); });
after(async () => { for (const table of ["reader_stories", "practice_questions", "agent_runs"]) await q(`DELETE FROM ${table} WHERE user_id = ANY($1)`, [[ann, ben]]); await q(`DELETE FROM documents WHERE sha256 LIKE $1`, [`${tag}%`]); await q(`DELETE FROM collections WHERE name = $1`, [`Closed ${tag}`]); api.kill("SIGKILL"); await db.end(); });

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

// --- questions that come back

const X = { label: "Made-up data for practice", setting: "Two sizes were tried.", columns: ["Size", "Recall"], rows: [["256", "0.81"], ["1024", "0.62"]], question: "Which size would you ship, and why?", measure: "", uses: [], reading: "The small one finds more.", points: [] };
async function book(name: string, closed = false) {
  if (closed) await q(`INSERT INTO collections (name, members) VALUES ($1, $2) ON CONFLICT DO NOTHING`, [`Closed ${tag}`, [ben]]);
  const [d] = await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title) VALUES ($1, $1, coalesce($2, (SELECT name FROM collections WHERE members = '{}' LIMIT 1)), 'pdf', 1, 0, $3) RETURNING id`, [`${tag}-${name}`, closed ? `Closed ${tag}` : null, name]);
  return Number(d.id);
}
/** A conversation of ann: an answer that asked X, and a marked reply to it `hours` ago. */
async function reply(total: number | null, documents: number[] = [], hours = 0, question = X.question) {
  const [first, run] = [randomUUID(), randomUUID()];
  await q(`INSERT INTO agent_runs (id, user_id, question, answer, steps) VALUES ($1, $2, 'How large should a chunk be?', 'It depends.', $3)`, [first, ann, JSON.stringify([{ type: "step", name: "suggest", exercise: X }])]);
  const marks = { type: "marks", question, about: "How large should a chunk be?", points: documents.map((d) => ({ text: `Point of ${d}.`, about: "what", said: "yes", citations: [{ n: 1, document_id: d, page: 3, passage: "a" }] })), mistakes: [], worked: [], marks: [{ name: "correct", score: 4, reason: "Yes." }], total, most: total == null ? null : 20 };
  await q(`INSERT INTO agent_runs (id, user_id, question, answer, thread_id, made_with, answer_blocks, created_at) VALUES ($1, $2, 'The small one.', 'Marked.', $3, '{"persona": "interviewer"}', $4, now() - make_interval(hours => $5))`, [run, ann, first, JSON.stringify([marks]), hours]);
  return run;
}
const keep = (user: string, run: string) => call(user, "/practice", "POST", { run });
const clear = () => call(ann, "/practice", "DELETE");

test("a marked reply brings its question back, once for each reply, with its data and without the answer", async () => {
  await clear();
  const older = await reply(5, [], 5), newer = await reply(18, [], 1);
  const a = await keep(ann, older);
  assert.equal(a.status, 200); assert.deepEqual([a.data.times, a.data.good, a.data.marks], [1, 0, { total: 5, most: 20, by: { correct: 4 } }]);
  await keep(ann, older);
  assert.equal((await call(ann, "/practice")).data.questions[0].times, 1, "a second press counts nothing");
  await q(`UPDATE practice_questions SET due = current_date - 1 WHERE user_id = $1`, [ann]);
  const b = await keep(ann, newer);
  assert.deepEqual([b.data.times, b.data.good], [2, 1]);
  await keep(ann, older);
  const { data } = await call(ann, "/practice");
  assert.deepEqual([data.questions.length, data.questions[0].times, data.questions[0].marks.total], [1, 2, 18], "an older reply replaces nothing");
  assert.ok(data.questions[0].due > data.today); assert.deepEqual(data.questions[0].exercise.rows, X.rows); assert.equal(JSON.stringify(data).includes(X.reading), false);
});

test("a point goes when its document does, and the question stays", async () => {
  await clear();
  const [open, gone, closed] = [await book("Open"), await book("Gone"), await book("Closed", true)];
  assert.equal((await keep(ann, await reply(18, [open, gone, closed]))).status, 200);
  await q(`DELETE FROM documents WHERE id = $1`, [gone]);
  const [kept] = (await call(ann, "/practice")).data.questions;
  assert.deepEqual(kept.points, [{ text: `Point of ${open}.`, pages: [{ document_id: open, page: 3, title: "Open" }] }]);
});

test("another reader can not see, keep or delete a question", async () => {
  await clear();
  const run = await reply(18), { data } = await keep(ann, run);
  assert.equal((await keep(ben, run)).status, 400); assert.deepEqual((await call(ben, "/practice")).data.questions, []);
  assert.equal((await call(ben, `/practice/${data.id}`, "DELETE")).status, 404); assert.deepEqual((await call(ben, "/practice", "DELETE")).data, { deleted: 0 });
  assert.equal((await call(ann, "/practice")).data.questions.length, 1);
  assert.equal((await call(ann, `/practice/${data.id}`, "DELETE")).status, 200);
  assert.equal((await q(`SELECT 1 FROM practice_questions WHERE user_id = $1`, [ann])).length, 0);
});

test("only a reply with marks can be kept", async () => {
  await clear();
  const plain = randomUUID();
  await q(`INSERT INTO agent_runs (id, user_id, question, answer) VALUES ($1, $2, 'Why?', 'Because.')`, [plain, ann]);
  for (const run of [plain, await reply(null), await reply(18, [], 0, "Can you explain this diagram in your own words?"), randomUUID(), "x", "-".repeat(36)]) assert.equal((await keep(ann, run)).status, 400, run);
  assert.equal((await q(`SELECT 1 FROM practice_questions WHERE user_id = $1`, [ann])).length, 0);
  assert.ok(readFileSync(join(root, "ai/bookhound/agent/questions.py"), "utf8").includes('DIAGRAM = "Can you explain this diagram in your own words?"'), "the interviewer asks it in the same words");
});

test("a reply to the CFO is named after who asked, and is not kept for the interview coach", async () => {
  await clear();
  const run = await reply(18);
  await q(`UPDATE agent_runs SET made_with = '{"persona": "interviewer", "asked_by": "cfo"}' WHERE id = $1`, [run]);
  assert.equal((await keep(ann, run)).status, 400);
  assert.equal((await call(ann, `/threads/${run}`)).data[0].persona, "cfo");
});

test("a practice stands in the list of conversations under the question and not under the reply", async () => {
  const run = randomUUID();
  await q(`INSERT INTO agent_runs (id, user_id, question, answer, made_with, steps) VALUES ($1, $2, 'The small one.', 'Marked.', '{"persona": "interviewer"}', $3)`, [run, ann, JSON.stringify([{ type: "step", name: "hear", reply_to: X.question }])]);
  assert.equal((await call(ann, "/recent?limit=300")).data.find((r: { id: string }) => r.id === run).text, X.question);
});

test("when the owner has turned it off nothing new is kept, and what was kept can be read and deleted", async () => {
  await clear();
  const story = (await call(ann, "/stories", "POST", { title: "Before", ...PARTS })).data.id, run = await reply(18), q1 = (await keep(ann, run)).data.id;
  api.kill("SIGKILL");
  await start("off");
  assert.equal((await call(ann, "/stories", "POST", { title: "After", ...PARTS })).status, 404); assert.equal((await call(ann, `/stories/${story}`, "PUT", { title: "After", ...PARTS })).status, 404); assert.equal((await keep(ann, run)).status, 404);
  assert.equal((await call(ann, "/stories")).data.on, false); assert.equal((await call(ann, "/practice")).data.questions.length, 1);
  assert.equal((await call(ann, `/stories/${story}`, "DELETE")).status, 200); assert.equal((await call(ann, `/practice/${q1}`, "DELETE")).status, 200);
});
