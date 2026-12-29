// From a vote to a test question. Runs the real api against the test database that `make test` has just made.
import assert from "node:assert/strict";
import { type ChildProcess, spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { createServer } from "node:net";
import { join } from "node:path";
import { after, before, beforeEach, test } from "node:test";
import pg from "pg";

const url = process.env.DATABASE_URL ?? "";
assert.match(url, /\/bookhound_test$/, "Only the test database may be used here. Run: make test");
const root = join(import.meta.dirname, "../.."), db = new pg.Pool({ connectionString: url, max: 3 });
const q = async (sql: string, params: unknown[] = []) => (await db.query(sql, params)).rows;
const tag = randomUUID().slice(0, 8), ann = `ann-${tag}`, ben = `ben-${tag}`;
let api: ChildProcess, base = "", book: any, secret: any;

async function call(user: string, path: string, method = "GET", body?: unknown) {
  const res = await fetch(base + path, { method, headers: { "tailscale-user-login": user, ...(body ? { "content-type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  return { status: res.status, data: (await res.json().catch(() => null)) as any };
}
const answer = async (question = "Why?", extra: { sources?: object[]; checks?: object; thread?: string } = {}) => {
  const id = randomUUID();
  await q(`INSERT INTO agent_runs (id, user_id, question, answer, sources, checks, thread_id) VALUES ($1, $2, $3, 'Because.', $4, $5, $6)`, [id, ann, question, JSON.stringify(extra.sources ?? []), JSON.stringify(extra.checks ?? {}), extra.thread ?? null]);
  return id;
};
const vote = (run: string, good: boolean | null, more = {}) => call(ann, `/runs/${run}/feedback`, "POST", { page: "ask", good, ...more });
const decide = (run: string, body: object, user = ann) => call(user, `/examples/${run}`, "PUT", body);
const list = async (user = ann) => (await call(user, "/examples")).data;

before(async () => {
  [book] = await q(`SELECT d.id::int AS id, d.sha256, d.page_count FROM documents d JOIN collections c ON c.name = d.collection WHERE c.members = '{}' ORDER BY d.id LIMIT 1`);
  [secret] = await q(`SELECT d.id::int AS id FROM documents d JOIN collections c ON c.name = d.collection WHERE c.members <> '{}' LIMIT 1`);
  const port = await new Promise<number>((done) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as { port: number }; s.close(() => done(port)); }); });
  base = `http://127.0.0.1:${port}/api`;
  api = spawn(process.execPath, ["src/server.ts"], { cwd: join(root, "api"), stdio: "ignore",
    env: { ...process.env, LOCAL_KEY: "", DEV_USER: "", LANGFUSE_LINK: "http://traces.test/project/books/", ALLOWED_USERS: `${ann},${ben}`, API_PORT: String(port), NATS_URL: "", AI_URL: "http://127.0.0.1:9" } }); // the first of ALLOWED_USERS is the owner
  for (let i = 0; i < 100; i++) { try { if ((await fetch(base + "/me", { headers: { "tailscale-user-login": ann } })).ok) return; } catch {} await new Promise((r) => setTimeout(r, 100)); }
  throw new Error("The api did not start");
});
beforeEach(async () => { await q(`DELETE FROM examples WHERE user_id = ANY($1)`, [[ann, ben]]); await q(`DELETE FROM agent_runs WHERE user_id = $1`, [ann]); });
after(async () => { await q(`DELETE FROM examples WHERE user_id = $1`, [ann]); await q(`DELETE FROM agent_runs WHERE user_id = $1`, [ann]); api.kill("SIGKILL"); await db.end(); });

test("a vote makes one candidate and no test question, and taking it back takes the candidate away", async () => {
  const run = await answer("What is a delta?"), again = await answer("what is a  DELTA"), other = await answer("What is C++?");
  assert.equal((await list()).total, 0, "an answer that nobody judged is no candidate");
  await Promise.all([vote(run, true), vote(run, true), vote(again, false), vote(other, true)]);
  const { candidates, total, decided } = await list();
  assert.deepEqual([total, decided], [2, []]);
  assert.deepEqual([candidates[0].id, candidates[0].up, candidates[0].down, candidates[0].answers], [again, 1, 1, 2], "the disliked one first, with the history of its question");
  assert.equal((await q(`SELECT count(*)::int AS n FROM examples`))[0].n, 0);
  await vote(run, null); await vote(again, null);
  assert.deepEqual((await list()).candidates.map((c: any) => c.id), [other]);
});

test("approving needs a person, a judgement and pages that exist, and keeps the file and the passage", async () => {
  const run = await answer("What is a delta?", { sources: [{ n: 1, document_id: book.id, title: "x", page: 1, hash: "abc" }] });
  const good = { status: "approved", answerable: "yes", pages: [{ document_id: book.id, page: 1 }], answer: "Land at a mouth." };
  assert.equal((await decide(run, good)).status, 404, "nobody has judged it yet");
  await vote(run, true);
  for (const body of [{ status: "approved" }, { status: "approved", answerable: "yes" }, { ...good, answerable: "no" }, { ...good, pages: [{ document_id: book.id, page: book.page_count + 1 }] }, { ...good, pages: [{ document_id: secret.id, page: 1 }] }, { status: "duplicate" }, { status: "duplicate", duplicate_of: 999999 }, { status: "golden" }, {}])
    assert.equal((await decide(run, body)).status, 400, JSON.stringify(body));
  assert.deepEqual((await list()).decided, []);
  assert.equal((await decide(run, good)).status, 200);
  const once = (await list()).decided; assert.equal((await decide(run, good)).data.id, once[0].id, "the same decision twice is one row");
  const [row] = await q(`SELECT question, status, pages, answer, reviewed_by, half FROM examples WHERE user_id = $1`, [ann]);
  assert.deepEqual([row.status, row.pages, row.answer, row.reviewed_by], ["approved", [{ file: book.sha256, page: 1, hash: "abc" }], "Land at a mouth.", ann]);
  assert.equal((await list()).total, 0);
  await assert.rejects(q(`UPDATE examples SET half = 'tune' WHERE user_id = $1`, [ann]), /only be updated to DEFAULT/);
});

test("a wrong credit needs a written answer, and a disliked newer answer only asks for another look", async () => {
  const run = await answer("What does she say?", { checks: { labels: { failure: "wrong_author" } } });
  await vote(run, false);
  assert.equal((await decide(run, { status: "approved", answerable: "no" })).status, 400);
  assert.equal((await decide(run, { status: "approved", answerable: "no", answer: "Nothing on it." })).status, 200);
  assert.equal((await list()).decided[0].again, false);
  await vote(await answer("What does she say?"), false);
  const { decided, total } = await list();
  assert.deepEqual([decided[0].again, decided[0].status, total], [true, "approved", 0]);
});

test("rejected, duplicate and archived questions are kept out of the tests, and a test question outlives its conversation", async () => {
  const [a, b, c] = [await answer("One?"), await answer("Two?"), await answer("Three?")];
  for (const run of [a, b, c]) await vote(run, true);
  const id = (await decide(a, { status: "approved", answerable: "no" })).data.id;
  assert.equal((await decide(a, { status: "duplicate", duplicate_of: id })).status, 400, "not of itself");
  assert.equal((await decide(b, { status: "duplicate", duplicate_of: id })).status, 200);
  assert.equal((await decide(c, { status: "rejected" })).status, 200);
  await call(ann, "/recent/remove", "POST", { kind: "ask", id: a });
  assert.deepEqual((await list()).decided.map((d: any) => d.status), ["rejected", "duplicate", "approved"]);
  assert.equal((await call(ann, `/examples/${id}/archive`, "POST")).status, 200);
  assert.equal((await q(`SELECT count(*)::int AS n FROM examples WHERE status = 'approved'`))[0].n, 0);
});

test("the same words in another conversation are another question, and other readers have no part in it", async () => {
  const [x, y] = [await answer("First?"), await answer("Second?")];
  const [p, r] = [await answer("Which are his?", { thread: x }), await answer("Which are his?", { thread: y })];
  await vote(p, true); await vote(r, true);
  assert.equal((await list()).total, 2);
  assert.equal((await call(ben, "/examples")).status, 403);
  assert.equal((await decide(p, { status: "rejected" }, ben)).status, 403);
  assert.equal((await call(ann, "/examples?offset=-1")).status, 400);
});

test("an answer links to its own trace inside the project, and not to the list of all traces", async () => {
  const run = await answer("What is a trace?");
  assert.equal((await call(ann, "/reviews")).data.next.trace, `http://traces.test/project/books/traces/${run.replaceAll("-", "")}`);
});
