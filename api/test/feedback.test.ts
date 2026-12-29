// Thumbs under an answer. Runs the real api against the test database that `make test` has just made.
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
const vote = (user: string, run: string, body: object) => call(user, `/runs/${run}/feedback`, "POST", { page: "ask", ...body });
const answer = async () => { const id = randomUUID(); await q(`INSERT INTO agent_runs (id, user_id, question, answer) VALUES ($1, $2, 'Why?', 'Because.')`, [id, ann]); return id; };
const row = async (run: string) => (await q(`SELECT user_id, page, workflow, good, reasons, comment FROM answer_feedback WHERE run_id = $1`, [run]))[0];
const onRun = async (run: string) => (await q(`SELECT feedback FROM agent_runs WHERE id = $1`, [run]))[0].feedback;

before(async () => {
  await q(readFileSync(join(root, "db/schema.sql"), "utf8"));
  const port = await new Promise<number>((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as { port: number }; s.close(() => ok(port)); }); });
  base = `http://127.0.0.1:${port}/api`;
  // Port 9 answers nobody: a verdict needs neither the AI service nor Langfuse.
  api = spawn(process.execPath, ["src/server.ts"], { cwd: join(root, "api"), stdio: ["ignore", "pipe", "pipe"],
    env: { ...process.env, LOCAL_KEY: "", DEV_USER: "", ALLOWED_USERS: `${ann},${ben}`, API_PORT: String(port), LOG_LEVEL: "info", NATS_URL: "", AI_URL: "http://127.0.0.1:9" } });
  api.stdout!.on("data", (d) => { log += d; }); api.stderr!.on("data", (d) => { log += d; });
  for (let i = 0; ; i++) { if ((await call(ann, "/me").catch(() => null))?.status === 200) return; assert.ok(i < 150, "The api took too long"); await new Promise((ok) => setTimeout(ok, 100)); }
});
after(async () => { await q(`DELETE FROM agent_runs WHERE user_id = $1`, [ann]); api.kill("SIGKILL"); await db.end(); });

test("a thumb is saved with its page and workflow, and shows in the conversation", async () => {
  const run = await answer();
  assert.deepEqual(await vote(ann, run, { good: true, page: "reader" }), { status: 200, data: { ok: true } });
  assert.deepEqual(await row(run), { user_id: ann, page: "reader", workflow: "ask", good: true, reasons: [], comment: "" });
  assert.equal((await call(ann, `/threads/${run}`)).data[0].feedback, 1);
});

test("only the reader who got the answer can judge it", async () => {
  const run = await answer();
  for (const good of [false, null]) assert.equal((await vote(ben, run, { good })).status, 404);
  assert.equal((await vote(ann, randomUUID(), { good: true })).status, 404);
  assert.deepEqual([await row(run), await onRun(run)], [undefined, null]);
});

test("reasons and comment are each optional, and a changed mind replaces everything", async () => {
  const run = await answer();
  await vote(ann, run, { good: false }); // the press, before anything is chosen
  assert.deepEqual([(await row(run)).reasons, await onRun(run)], [[], -1]);
  await vote(ann, run, { good: false, reasons: ["too_long", "inaccurate"] });
  assert.deepEqual([(await row(run)).reasons, (await row(run)).comment], [["too_long", "inaccurate"], ""]);
  await vote(ann, run, { good: false, comment: "  the marmalade edition  " });
  assert.deepEqual([(await row(run)).reasons, (await row(run)).comment], [[], "the marmalade edition"]);
  await vote(ann, run, { good: true, reasons: ["too_long"], comment: "left over" });
  assert.deepEqual([await row(run), await onRun(run)], [{ user_id: ann, page: "ask", workflow: "ask", good: true, reasons: [], comment: "" }, 1]);
  assert.equal((await q(`SELECT 1 FROM answer_feedback WHERE run_id = $1`, [run])).length, 1);
  const outbox = () => q(`SELECT value FROM score_outbox WHERE run_id = $1 ORDER BY name DESC`, [run]).then((r) => r.map((x: any) => x.value));
  assert.deepEqual(await outbox(), ["up", "nothing"]);
  await vote(ann, run, { good: false, reasons: ["too_long", "inaccurate"], comment: "marmalade" });
  assert.deepEqual(await outbox(), ["down", "inaccurate, too_long"], "codes only, never the comment");
  await vote(ann, run, { good: null });
  assert.deepEqual(await outbox(), ["taken back", "nothing"]);
  assert.deepEqual([await row(run), await onRun(run)], [undefined, null]);
  assert.ok(log.includes("request.done") && !log.includes("marmalade")); // the reader's words are not logged
});

test("a correction is kept apart from the answer, is not sent or logged, and goes when the vote turns", async () => {
  const run = await answer(), said = async () => (await q(`SELECT correction FROM answer_feedback WHERE run_id = $1`, [run]))[0].correction;
  await vote(ann, run, { good: false, correction: "  Because of the quince.  " });
  assert.equal(await said(), "Because of the quince.");
  assert.equal((await q(`SELECT answer FROM agent_runs WHERE id = $1`, [run]))[0].answer, "Because.");
  assert.ok(!JSON.stringify(await q(`SELECT * FROM score_outbox WHERE run_id = $1`, [run])).includes("quince") && !log.includes("quince"));
  await vote(ann, run, { good: true, correction: "left over" });
  assert.equal(await said(), "");
  assert.equal((await vote(ann, run, { good: false, correction: "x".repeat(4001) })).status, 400);
});

test("the review page shows the reader's own words and no link to a trace that has no address", async () => {
  await q(`DELETE FROM agent_runs WHERE user_id = $1`, [ann]);
  const run = await answer();
  await vote(ann, run, { good: false, reasons: ["inaccurate"], comment: "Not so", correction: "It rains" });
  const { next } = (await call(ann, "/reviews")).data;
  assert.deepEqual([next.id, next.reasons, next.comment, next.correction, next.trace], [run, ["inaccurate"], "Not so", "It rains", null]);
  assert.ok(["random", "thumb"].includes(next.chosen), "a person is asked for a reason also when the evaluators are off");
  assert.equal((await call(ben, "/reviews")).data.next, null);
});

test("codes that are not known, and a comment that is too long, are refused", async () => {
  const run = await answer();
  for (const body of [{ good: false, reasons: ["rude"] }, { good: false, reasons: ["too_long", "too_long"] }, { good: false, comment: "x".repeat(1001) }, { good: true, page: "home" }, { good: "maybe" }, {}])
    assert.equal((await vote(ann, run, body)).status, 400, JSON.stringify(body).slice(0, 60));
  assert.equal((await call(ann, "/runs/not-an-id/feedback", "POST", { good: true, page: "ask" })).status, 400);
  assert.deepEqual([await row(run), await onRun(run)], [undefined, null]);
  await assert.rejects(q(`INSERT INTO answer_feedback (run_id, user_id, page, workflow, good, reasons) VALUES ($1, $2, 'ask', 'ask', false, '{rude}')`, [run, ann]), /check constraint/);
});

test("a verdict stays when the activity is deleted, and goes with the conversation", async () => {
  const run = await answer();
  await vote(ann, run, { good: false, reasons: ["wrong_sources"] });
  await call(ann, "/activity", "DELETE");
  assert.deepEqual((await row(run)).reasons, ["wrong_sources"]);
  await call(ann, "/recent/remove", "POST", { kind: "ask", id: run });
  assert.equal(await row(run), undefined);
});

test("a question back to the reader is not up for review, and hides books that were withdrawn", async () => {
  const [book] = await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title) VALUES ($1, $1, (SELECT name FROM collections WHERE members = '{}' LIMIT 1), 'pdf', 1, 0, 'Quiet Machines') RETURNING id`, [`choice-${tag}`]);
  const run = await answer(), choices = [{ name: "Rohan Velde", question: "q", books: [{ id: Number(book.id), title: "Quiet Machines" }], count: 1 }];
  const waiting = async () => (await call(ann, "/reviews")).data.waiting;
  const all = await waiting();
  await q(`UPDATE agent_runs SET steps = $2, checks = '{"answered": false, "asked_back": true}' WHERE id = $1`, [run, JSON.stringify([{ name: "author", text: "", choices }])]);
  assert.equal(await waiting(), all - 1);
  const shown = async () => (await call(ann, `/threads/${run}`)).data[0].steps;
  assert.equal((await shown())[0].choices[0].books[0].title, "Quiet Machines");
  await q(`DELETE FROM documents WHERE id = $1`, [book.id]);
  assert.deepEqual(await shown(), []);
});

test("a reply to the interviewer is no answer: it is not up for review and no fault, and practice with a withdrawn book is hidden", async () => {
  const [book] = await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title) VALUES ($1, $1, (SELECT name FROM collections WHERE members = '{}' LIMIT 1), 'pdf', 1, 0, 'Quiet Machines') RETURNING id`, [`practice-${tag}`]);
  const run = await answer(), waiting = async () => (await call(ann, "/reviews")).data.waiting, all = await waiting();
  await q(`UPDATE agent_runs SET made_with = '{"persona": "interviewer"}', checks = '{"answered": false, "marked": true, "complete": true, "claims": 4, "supported": 2, "unsupported": [], "labels": {"outcome": "marked", "failure": "none"}}' WHERE id = $1`, [run]);
  assert.equal(await waiting(), all - 1);
  const [talk] = (await call(ann, `/quality/conversations?run=${run}`)).data.conversations;
  assert.deepEqual(talk.failures, ["marked"]);
  assert.ok(!talk.claims, "its points are no statements of an answer");
  assert.ok(!(await call(ann, "/quality/conversations?show=look")).data.conversations.some((c: any) => c.id === run));
  await q(`UPDATE agent_runs SET steps = $2 WHERE id = $1`, [run, JSON.stringify([{ name: "suggest", text: "", exercise: { question: "Q?", points: [{ text: "From the book", documents: [Number(book.id)] }] } }])]);
  assert.equal((await call(ann, `/threads/${run}`)).data[0].steps[0].exercise.question, "Q?");
  await q(`DELETE FROM documents WHERE id = $1`, [book.id]);
  assert.deepEqual((await call(ann, `/threads/${run}`)).data[0].steps, []);
});
