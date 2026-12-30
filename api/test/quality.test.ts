// The Quality page: the numbers it shows for one reader, and what it must not send. Runs the real api against the test database.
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
const openC = `open-${tag}`, annC = `annonly-${tag}`, benC = `benonly-${tag}`;
const secretTitle = `Secret title ${tag}`, secretAnswer = `Secret answer ${tag}`;
const htmlQuery = `<b>node.js</b> server ${tag}`;
let api: ChildProcess, base = "";
const runs: number[] = [], docs: number[] = [];

async function call(user: string, path: string) {
  const res = await fetch(base + path, { headers: { "tailscale-user-login": user } });
  return { status: res.status, data: (await res.json().catch(() => null)) as any };
}

before(async () => {
  await q(readFileSync(join(root, "db/schema.sql"), "utf8"));
  const port = await new Promise<number>((ok) => { const s = createServer().listen(0, "127.0.0.1", () => { const { port } = s.address() as { port: number }; s.close(() => ok(port)); }); });
  base = `http://127.0.0.1:${port}/api`;
  api = spawn(process.execPath, ["src/server.ts"], { cwd: join(root, "api"), stdio: "ignore",
    env: { ...process.env, LOCAL_KEY: "", DEV_USER: "", ALLOWED_USERS: `${ann},${ben}`, API_PORT: String(port), NATS_URL: "", AI_URL: "http://127.0.0.1:9", QUALITY_LEAVE_OUT: "nonsense, 2020-01-01T00:00Z/2020-01-02T00:00Z," + ["26", "24"].map((h) => new Date(Date.now() - Number(h) * 3_600_000).toISOString()).join("/") } });
  for (let i = 0; ; i++) { if ((await call(ann, "/me").catch(() => null))?.status === 200) break; assert.ok(i < 150, "The api took too long"); await new Promise((ok) => setTimeout(ok, 100)); }

  await q(`INSERT INTO collections (name, members) VALUES ($1, '{}'), ($2, ARRAY[$3]::text[]), ($4, ARRAY[$5]::text[])`, [openC, annC, ann, benC, ben]);
  const doc = async (title: string, collection: string, stage: string, error: string | null, n: number) => {
    const [{ id }] = await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage, failed_stage, error, attempts, updated_at)
      VALUES ($1, $2, $3, 'pdf', 1, 0, $4, $5, $6, $7, $8, now() - make_interval(hours => $9)) RETURNING id`,
      [`${tag}-${n}`, `/library/${tag}-${n}.pdf`, collection, title, stage, stage === "failed" ? "extracted" : null, error, n, n]);
    docs.push(Number(id));
    return Number(id);
  };
  const open = await doc(`Open book ${tag}`, openC, "failed", "No text was found", 1);
  const annDoc = await doc(`Ann book ${tag}`, annC, "ready", null, 2);
  const benDoc = await doc(secretTitle, benC, "failed", "Hidden failure", 3);
  const search = (user: string, query: string, results: number, clicked: number | null) =>
    q(`INSERT INTO searches (id, user_id, query, mode, results, latency_ms, clicked_rank) VALUES ($1, $2, $3, 'hybrid', $4, 100, $5)`, [randomUUID(), user, query, results, clicked]);
  await search(ann, htmlQuery, 0, null);
  await search(ann, htmlQuery, 0, null);
  await search(ann, `found ${tag}`, 3, 1);
  await search(ann, `unclicked ${tag}`, 2, null);
  await search(ben, `ben only ${tag}`, 0, null);
  await search(ann, `tried ${tag}`, 0, null);
  await q(`UPDATE searches SET created_at = now() - interval '25 hours' WHERE query = $1`, [`tried ${tag}`]);
  await q(`INSERT INTO search_reports (user_id, query, looking_for, cause) VALUES ($1, $2, 'a book', 'not processed'), ($3, $4, 'a book', 'not in the library')`,
    [ann, `ann report ${tag}`, ben, `ben report ${tag}`]);

  const run = async (suite: string, config: object, metrics: object, failures: object[]) => {
    const [{ id }] = await q(`INSERT INTO eval_runs (suite, config, metrics, failures) VALUES ($1, $2, $3, $4) RETURNING id`, [suite, JSON.stringify(config), JSON.stringify(metrics), JSON.stringify(failures)]);
    runs.push(id);
  };
  await run("identification", { documents: { "no author": [open, benDoc, annDoc] }, embed: "x" }, { entries: 3, "without a known fault": 0.333, faults: { "no author": 2 }, labelled: 0 },
    [{ title: secretTitle, actual: "book", predicted: "paper" }]);
  await run("retrieval", { questions: 1, helped: 0, hurt: [] }, { hybrid: { mrr: 1 } }, [{ question: `Q ${tag}`, rank: 25, expected: secretTitle, got: [secretTitle] }]);
  await run("answers", { questions: 1 }, { "failure causes": { retrieval: 1 } }, [{ question: `A ${tag}`, cause: "retrieval", run: "r", answer: secretAnswer }]);
});

after(async () => {
  await q(`DELETE FROM eval_runs WHERE id = ANY($1::bigint[])`, [runs]);
  await q(`DELETE FROM search_reports WHERE query LIKE $1`, [`%${tag}%`]);
  await q(`DELETE FROM searches WHERE query LIKE $1 OR query LIKE $2`, [`%${tag}%`, `%${tag}%`]);
  await q(`DELETE FROM documents WHERE id = ANY($1::bigint[])`, [docs]);
  await q(`DELETE FROM collections WHERE name = ANY($1)`, [[openC, annC, benC]]);
  api.kill("SIGKILL"); await db.end();
});

test("the reader sees only their own searches and reports, and the rates come with their counts", async () => {
  const { status, data } = await call(ann, "/quality");
  assert.equal(status, 200);
  assert.equal(data.search.searches, 4, "Ben's search is not counted for Ann");
  assert.equal(data.search.zero, 2);
  assert.equal(data.search.left_out, 1, "a test search is left out and counted");
  assert.ok(![...data.queries, ...data.missed].some((x: any) => x.query === `tried ${tag}`));
  assert.equal(data.search.clicks, 1);
  assert.equal(data.search.click_rate, 0.25);
  assert.equal(data.search.zero_rate, 0.5);
  assert.deepEqual(data.reports, [{ cause: "not processed", reported: 1, fixed: 0 }], "only Ann's report");
  const mine = data.queries.find((x: any) => x.query === htmlQuery);
  assert.deepEqual(mine && { n: mine.n, clicks: mine.clicks, results: mine.results }, { n: 2, clicks: 0, results: 0 }, "the HTML-like query is kept as typed");
  const [{ id: last }] = await q(`SELECT id FROM searches WHERE user_id = $1 AND query = $2 ORDER BY created_at DESC LIMIT 1`, [ann, htmlQuery]);
  assert.equal(mine.id, last, "a query is shown with the id of its last search");
  assert.equal(data.missed.find((x: any) => x.query === htmlQuery)?.id, last);
});

test("documents are counted and listed only when the reader may see them", async () => {
  const { data } = await call(ann, "/quality");
  const [{ n }] = await q(`SELECT count(*)::int AS n FROM documents d WHERE d.collection IN (SELECT name FROM collections WHERE members = '{}' OR $1 = ANY(members)) AND d.stage = 'failed'`, [ann]);
  const failedNow = data.stages.find((s: any) => s.stage === "failed")?.n ?? 0;
  assert.equal(failedNow, n, "stage counts follow the same rule as the list");
  assert.ok(!data.failed.some((f: any) => f.title === secretTitle), "a failed book in a collection Ann can not open is not listed");
  assert.ok(data.failed.some((f: any) => f.title === `Open book ${tag}`));
  const row = data.failed.find((f: any) => f.title === `Open book ${tag}`);
  assert.equal(row.failed_stage, "extracted");
  assert.equal(row.attempts, 1);
  assert.ok(row.updated_at);
});

test("the catalogue examples are only the documents the reader may open", async () => {
  const { data } = await call(ann, "/quality");
  const titles = (data.examples["no author"] ?? []).map((d: any) => d.title);
  assert.deepEqual(titles.sort(), [`Ann book ${tag}`, `Open book ${tag}`].sort());
  assert.equal(data.checked_at !== null, true);
});

test("the run data sent to the browser holds no titles, answers or document lists from others", async () => {
  const { data } = await call(ann, "/quality");
  const text = JSON.stringify(data);
  assert.ok(!text.includes(secretTitle), "a title from a collection Ann can not open is not sent");
  assert.ok(!text.includes(secretAnswer), "answer text is not sent");
  for (const run of data.evals) assert.equal("documents" in run.config, false, "the document lists of the check are not sent");
  const retrieval = data.evals.find((e: any) => e.suite === "retrieval");
  assert.deepEqual(retrieval.failures, [{ question: `Q ${tag}`, cause: null, rank: 25 }], "the question is kept, the expected title is not");
  const answers = data.evals.find((e: any) => e.suite === "answers");
  assert.deepEqual(answers.failures, [{ question: `A ${tag}`, cause: "retrieval", rank: null }]);
});

test("a conversation is one row with its own answers, and nobody else sees it", async () => {
  const first = randomUUID(), second = randomUUID(), other = randomUUID(), checks = (supported: number) => JSON.stringify({ claims: 4, supported, complete: true, unsupported: supported < 4 ? [{ text: secretAnswer, reason: "x" }] : [] });
  const ask = (id: string, user: string, thread: string | null, supported: number, vote: number | null) => q(`INSERT INTO agent_runs (id, user_id, question, answer, thread_id, checks, latency_ms, feedback) VALUES ($1, $2, $3, $4, $5, $6, 1000, $7)`, [id, user, `Talk ${tag}`, secretAnswer, thread, checks(supported), vote]);
  try {
    await ask(first, ann, null, 4, 1); await ask(second, ann, first, 3, -1); await ask(other, ben, null, 4, null);
    await q(`INSERT INTO model_calls (run_id, purpose, model, input_tokens, output_tokens, latency_ms) VALUES ($1, 'write', 'm', 100, 10, 1), ($2, 'write', 'm', 50, 5, 1), ($2, 'judge', 'm', 9000, 900, 1)`, [first, second]);
    const { data } = await call(ann, `/quality/conversations?run=${second}`), [row] = data.conversations;
    assert.equal(data.conversations.length, 1);
    assert.deepEqual([row.id, row.answers, row.tokens_in, row.tokens_out, row.claims, row.supported, row.up, row.down, row.failures], [first, 2, 150, 15, 8, 7, 1, 1, ["unsupported"]], "a judge is not a part of the cost");
    assert.ok(!JSON.stringify(data).includes(secretAnswer), "neither the answer nor the statement is sent");
    assert.equal((await call(ann, `/quality/conversations?run=${other}`)).data.conversations.length, 0);
    assert.ok((await call(ann, "/quality/conversations?show=down")).data.conversations.some((c: any) => c.id === first));
    assert.equal((await call(ann, "/quality/conversations?show=everything")).status, 400);
  } finally {
    await q("DELETE FROM model_calls WHERE run_id = ANY($1::uuid[])", [[first, second]]);
    await q("DELETE FROM agent_runs WHERE id = ANY($1::uuid[])", [[second, first, other]]);
  }
});

test("a question turned away is named as such and is not in Needs a look, and a page past the end still counts", async () => {
  const turned = randomUUID();
  try {
    await q(`INSERT INTO agent_runs (id, user_id, question, answer, checks, latency_ms) VALUES ($1, $2, $3, $4, $5, 1000)`, [turned, ann, `Price ${tag}`, secretAnswer,
      JSON.stringify({ answered: false, outside: "live", claims: 0, unsupported: [], labels: { outcome: "outside", failure: "none" } })]);
    assert.ok(!(await call(ann, "/quality/conversations?show=look")).data.conversations.some((c: any) => c.id === turned));
    assert.deepEqual((await call(ann, `/quality/conversations?run=${turned}`)).data.conversations[0].failures, ["outside"]);
    const past = await call(ann, "/quality/conversations?offset=100000");
    assert.equal(past.data.conversations.length, 0);
    assert.ok(past.data.total >= 1, "a page past the end still says how many conversations there are");
  } finally {
    await q("DELETE FROM agent_runs WHERE id = $1", [turned]);
  }
});

test("a label is kept, stays when the mistake gets its name later, and is not shown beforehand", async () => {
  const run = randomUUID(), reply = randomUUID(), put = (body: object) => fetch(`${base}/reviews/${run}`, { method: "PUT", headers: { "tailscale-user-login": ann, "content-type": "application/json" }, body: JSON.stringify(body) });
  try {
    await q(`INSERT INTO agent_runs (id, user_id, question, answer, checks, latency_ms, made_with) VALUES ($1, $2, $3, 'a', $4, 1000, '{"persona": "coach"}')`, [run, ann, `Label ${tag}`,
      JSON.stringify({ answered: true, claims: 3, supported: 3, complete: true, unsupported: [], withdrawn: [{ text: secretAnswer }], authors: ["Ann Gardener"], labels: { answer_kind: "spoken_long", named: "known", outcome: "answered", failure: "none" } })]);
    const { next } = (await call(ann, "/reviews")).data;
    assert.equal(next.persona, "coach");
    await q(`INSERT INTO agent_runs (id, user_id, question, answer, thread_id, checks, latency_ms, made_with) VALUES ($1, $2, $3, 'a', $4, $5, 1000, '{"persona": "interviewer"}')`, [reply, ann, `Reply ${tag}`, run,
      JSON.stringify({ answered: true, marked: "mark", claims: 2, supported: 2, complete: true, unsupported: [], withdrawn: [{ text: "x" }], labels: { outcome: "marked", failure: "none" } })]);
    const saved: any = await (await put({ good: false, step: "write", note: "n", kind: "spoken", named: " Gardener " })).json();
    assert.deepEqual(saved.taken, { kind: "spoken_long", named: ["Ann Gardener"] });
    assert.equal((await put({ good: false, step: "write", note: "n", mode: "too long" })).status, 200);
    assert.deepEqual(await q("SELECT kind, named, mode FROM reviews WHERE run_id = $1", [run]), [{ kind: "spoken", named: "Gardener", mode: "too long" }]);
    assert.equal((await put({ good: true, kind: "something" })).status, 400);
    const { data } = await call(ann, `/quality/conversations?run=${run}`), [a] = data.conversations[0].list;
    assert.deepEqual([a.kind, a.named, a.names, a.withdrawn, a.persona, a.meant, a.follows, data.flow], ["spoken_long", "known", ["Ann Gardener"], 1, "coach", "spoken", "first", null]);
    const [row] = data.conversations;
    assert.deepEqual([row.answers, row.claims, row.supported, row.withdrawn, row.list[1].withdrawn], [2, 3, 3, 1, 0], "what was taken out of the marks for a reply is no statement of an answer");
    assert.ok(!JSON.stringify(data).includes(secretAnswer), "a statement that was taken out is counted, and not sent");
    assert.ok((await call(ann, "/quality/conversations")).data.flow.questions >= 1);
  } finally {
    await q("DELETE FROM agent_runs WHERE id = ANY($1::uuid[])", [[reply, run]]);
  }
});
