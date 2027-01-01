// The rules behind the Quality page: which problems are listed, how a share is shown, and what each figure is called.
import assert from "node:assert/strict";
import { test } from "node:test";
import { TABS, VIEWS, viewOf, amount, atDepth, attention, backed, cases, figure, passed, range, shortId, kindName, leftOut, namedAs, measure, result, faults, inUnit, target, millis, mixedMissed, of, queryState, rate, readiness, retrievalColumns, share, tabOf, type Goal, type Quality, type Suite } from "../app/quality/model.ts";

const run = (suite: string, metrics: object, config: object = {}, failures: Suite["failures"] = []): Suite => ({ suite, created_at: "2026-12-01T10:00:00Z", config, metrics: metrics as Record<string, any>, failures });
const empty = (over: Partial<Quality> = {}): Quality => ({
  search: { searches: 0, zero: 0, clicks: 0, zero_rate: null, click_rate: null, click_mrr: null, p50: null, p95: null, left_out: 0 },
  queries: [], missed: [], evals: [], stages: [], decisions: [], failed: [], reports: [], examples: {}, checked_at: null, ...over,
});

test("a share is shown with its name and never without the count behind it", () => {
  assert.equal(share(3, 50), "6%");
  assert.equal(of(3, 50), "3 of 50");
  assert.equal(share(0, 0), "none yet", "no searches is not a 0%");
  assert.equal(rate(null), "none yet");
  assert.equal(rate(0.16), "16%");
});

test("times read as milliseconds below a second and seconds above", () => {
  assert.equal(millis(null), "none yet");
  assert.equal(millis(412.4), "412 ms");
  assert.equal(millis(1300), "1.3 s");
});

test("an unknown tab opens the overview, so a wrong link never shows an empty page", () => {
  assert.equal(tabOf("search"), "search");
  assert.equal(tabOf("traces"), "overview");
  assert.equal(tabOf("constructor"), "overview", "a name that every object has is no tab");
  assert.equal(tabOf(null), "overview");
});

test("there are four tabs, and a link to one of the seven from before still leads to its content", () => {
  assert.deepEqual(TABS.map(([key]) => key), ["overview", "answers", "search", "library"]);
  assert.deepEqual(["conversations", "evaluations", "scorecard", "catalogue", "pipeline"].map(tabOf), ["answers", "answers", "overview", "library", "library"]);
});

test("with nothing wrong, Needs attention lists nothing", () => {
  assert.deepEqual(attention(empty()), []);
});

test("failed documents are counted once, with the most common reason", () => {
  const items = attention(empty({
    stages: [{ stage: "failed", n: 3 }],
    failed: [{ id: 1, title: "A", error: "No text was found", failed_stage: "extracted", attempts: 3, updated_at: "2026-12-01T10:00:00Z" },
      { id: 2, title: "B", error: "No text was found", failed_stage: "extracted", attempts: 3, updated_at: "2026-12-01T10:00:00Z" },
      { id: 3, title: "C", error: "Timed out", failed_stage: "identified", attempts: 3, updated_at: "2026-12-01T10:00:00Z" }],
  }));
  assert.equal(items[0].key, "failed");
  assert.equal(items[0].count, 3);
  assert.equal(`${items[0].label} ${amount(items[0])}`, "Failed documents 3");
  assert.match(items[0].detail, /No text was found/);
  assert.equal(items[0].problem, true, "a failure is the only item in red");
});

test("the catalogue faults are one item, and it never adds them up", () => {
  const q = empty({ evals: [run("identification", { entries: 1060, faults: { "no author": 412, "no summary": 37, "summary is not about the subject": 222 }, "with a known fault": 600 })] });
  const items = attention(q);
  const group = items.filter((i) => i.key === "catalogue");
  assert.equal(group.length, 1, "one item for all the faults");
  assert.equal(amount(group[0]), "600", "an exact count has no plus");
  assert.match(group[0].detail, /no author \(412\)/);
  assert.match(group[0].detail, /can have more than one fault/);
  assert.equal(faults(q, 1060)[0].name, "No author");
});

test("the worst problems come first, and failed documents lead", () => {
  const q = empty({
    evals: [run("answers", { "failure causes": { retrieval: 2 } }), run("identification", { entries: 1060, faults: { "no author": 412 } })],
    stages: [{ stage: "failed", n: 1 }],
    reports: [{ cause: "not processed", reported: 4, fixed: 1 }],
    failed: [{ id: 1, title: "Broken", error: "could not open", failed_stage: "identify", attempts: 1, updated_at: "2026-12-28T10:00:00Z" }],
  });
  assert.deepEqual(attention(q).map((i) => i.key), ["failed", "answers", "reports", "catalogue"]);
});

test("the searches without clicks mix no-result searches first, then the most repeated with results", () => {
  const missed = [
    { id: "x", query: "a", n: 1, results: 0 }, { id: "x", query: "b", n: 2, results: 0 }, { id: "x", query: "c", n: 3, results: 0 }, { id: "x", query: "d", n: 4, results: 0 }, { id: "x", query: "e", n: 5, results: 0 },
    { id: "x", query: "f", n: 2, results: 6 }, { id: "x", query: "g", n: 9, results: 3 }, { id: "x", query: "h", n: 4, results: 1 }, { id: "x", query: "i", n: 1, results: 2 },
  ];
  const list = mixedMissed(missed).map((m) => m.query);
  assert.deepEqual(list, ["a", "b", "c", "d", "g", "h", "f", "i"], "four with no results, then the most repeated with results, eight in all");
  const all = mixedMissed(missed, Infinity);
  assert.equal(all.length, missed.length);
  assert.ok(all.findLastIndex((m) => m.results === 0) < all.findIndex((m) => m.results > 0), "the full list keeps every search without results on top");
});

test("a fault the page does not know keeps its own name", () => {
  const q = empty({ evals: [run("identification", { entries: 10, faults: { "new check": 2 } })] });
  assert.equal(faults(q, 10)[0].name, "new check");
});

test("reports that are not fixed count as documents people could not find", () => {
  const items = attention(empty({ reports: [{ cause: "not processed", reported: 4, fixed: 1 }, { cause: "shown", reported: 2, fixed: 2 }] }));
  assert.equal(items.find((i) => i.key === "reports")?.count, 3);
  assert.equal(items.find((i) => i.key === "reports")?.label, "Documents users couldn\u2019t find");
});

test("answers that went wrong are counted by the first step that broke", () => {
  const items = attention(empty({ evals: [run("answers", { "failure causes": { retrieval: 2, writing: 1 } })] }));
  assert.equal(items.find((i) => i.key === "answers")?.count, 3);
});

test("readiness says a result used unreviewed questions, and never calls a missing record reviewed", () => {
  const rows = readiness(empty({ evals: [run("retrieval", {}, { questions: 24, unreviewed: true }), run("answers", {}, { questions: 24 })] }));
  assert.equal(rows[0].status, "Unreviewed questions");
  assert.equal(rows[0].ready, false);
  assert.equal(rows[1].status, "Review not recorded", "a run from before the flag was kept is not called reviewed");
  assert.equal(rows[2].status, "Not run");
  assert.equal(rows[3].status, "Not run");
  assert.equal(rows[3].ready, null, "not run is not the same as not reliable");
  assert.ok(rows.every((r) => r.why && r.next && r.href), "each row says why and what to do");
});

test("the checker and the decision model quote their own note as the target", () => {
  const note = "Too few labels to trust these rates. Aim for 30 good and 30 bad claims in the held out half.";
  const rows = readiness(empty({ evals: [run("checker", { "labels held out": 17, note }), run("decisions", { labels: 40, note: "Too few labels to trust these thresholds." })] }));
  assert.equal(rows[2].status, "Insufficient labels");
  assert.equal(rows[2].why, note, "the stored note is quoted, so the target lives in one place");
  assert.equal(rows[2].size, "17 labels held out");
  assert.equal(rows[2].ready, false);
  assert.equal(rows[3].ready, false);
});

test("a query with no results is named apart from one that had results and no click", () => {
  assert.equal(queryState({ results: 0, clicks: 0 }), "No results");
  assert.equal(queryState({ results: 12, clicks: 0 }), "Results, no click");
  assert.equal(queryState({ results: 3, clicks: 1 }), "Clicked");
});

test("retrieval measures take their names from the stored k", () => {
  const cols = retrievalColumns(run("retrieval", { hybrid: { "recall@1": 0.5, "recall@5": 0.7, "recall@3": 0.6, mrr: 0.6, "ndcg@3": 0.62, p50_ms: 4, p95_ms: 9 } }));
  assert.deepEqual(cols.map((c) => c.name), ["Right page first", "Right page in top 5", "Right page in top 3", "MRR", "nDCG@3", "Typical time", "Slowest 5%"]);
  assert.match(cols[2].note, /top 3/);
});

test("a target reads as a target, and a value keeps the decimal that decides", () => {
  const goal = (over: Partial<Goal>): Goal => ({ dimension: "", name: "", goal: 0.98, more: true, unit: "share", value: null, part: null, range: null, n: 0, source: null, at: null, needs: null, state: "missing", ...over });
  assert.equal(cases(goal({})), "", "nothing measured has no cases");
  assert.equal(cases(goal({ value: 0.9, part: 18, n: 20 })), "18 of 20");
  assert.equal(cases(goal({ value: 0.826, n: 167 })), "over 167");
  assert.equal(cases(goal({ value: 900, unit: "ms", n: 1 })), "1 case");
  assert.equal(target(goal({})), "≥ 98%");
  assert.equal(target(goal({ goal: 0.02, more: false })), "≤ 2%");
  assert.equal(target(goal({ goal: 1 })), "100%");
  assert.equal(target(goal({ goal: 3000, more: false, unit: "ms" })), "≤ 3 s");
  assert.equal(target(goal({ goal: null })), "Not set yet");
  assert.equal(inUnit(0.976, "share"), "97.6%");
  assert.equal(inUnit(null, "share"), "-", "not measured is never a zero");
});

test("a missed question shows at which depth its page was found", () => {
  assert.deepEqual(atDepth(30), { hits: [0, 0, 0, 1], reciprocal: "0.033" });
  assert.deepEqual(atDepth(null), { hits: [0, 0, 0, 0], reciprocal: "0" });
});

test("a conversation says what it could not check, and never a share of nothing", () => {
  assert.equal(backed({ claims: 7, supported: 6, withdrawn: 0 }), "6 of 7");
  assert.equal(backed({ claims: 7, supported: 7, withdrawn: 3 }), "7 of 10, 3 taken out", "an answer does not look better the more was removed");
  assert.equal(backed({ claims: null, supported: null, withdrawn: 0 }), "None to check");
  assert.equal(measure(true), "yes");
  assert.equal(measure(8), "8");
  assert.equal(result("none").tone, "none", "that no fault was detected is not a pass, so it is not green");
  assert.equal(result("something_new").words, "something new", "a code that this page does not know is still shown");
  assert.equal(result("outside").words, "Declined", "a question that was declined is not shown as no fault found");
});

test("what was understood is said in words, and an older answer says that it was not recorded", () => {
  assert.equal(kindName("spoken_long"), "An answer to say aloud");
  assert.equal(kindName(null), "not recorded");
  assert.equal(kindName("a_new_kind"), "a new kind");
  assert.equal(namedAs({ named: "known", names: ["Ann Gardener", "Tom Baker"] }), "Ann Gardener, Tom Baker");
  assert.equal(namedAs({ named: "none", names: [] }), "nobody named");
  assert.equal(namedAs({ named: null, names: [] }), "not recorded");
  assert.equal(leftOut(0), undefined);
  assert.equal(leftOut(32), "32 test searches left out");
});

test("with few cases the counts are the figure, and not a percentage of them", () => {
  assert.deepEqual(figure(3, 21, "led to a click"), { value: "3 of 21", sub: "led to a click" });
  assert.deepEqual(figure(30, 100, "led to a click"), { value: "30%", sub: "30 of 100 led to a click" });
  assert.equal(figure(0, 0, "led to a click").value, "none yet");
});

test("the catalogue shows the share that passed, also for a run that kept no count", () => {
  assert.equal(passed({ entries: 1060, "without a known fault": 0.642 }).value, "64%", "and not the share that failed");
  assert.deepEqual(passed({ entries: 1000, "with a known fault": 400, "without a known fault": 0.6 }), { value: "60%", sub: "600 of 1,000 with no fault the checks can see" });
  const old = attention(empty({ evals: [run("identification", { entries: 1060, faults: { "no author": 53, "summary is not about the subject": 222 }, "without a known fault": 0.642 })] }));
  assert.equal(amount(old[0]), "222+", "the largest fault is not the number of entries with one");
});

test("a value has its 95% range in its own unit, and a run without one says so", () => {
  const goal = (over: Partial<Goal>) => ({ dimension: "A", name: "", goal: 0.97, more: true, unit: "share", value: 0.99, part: null, range: [0.964, 0.997], n: 200, source: null, at: null, needs: null, state: "open", ...over }) as Goal;
  assert.equal(range(goal({})), "95% range 96.4% to 99.7%");
  assert.equal(range(goal({ unit: "score" })), "95% range 0.96 to 1.00");
  assert.equal(range(goal({ range: null })), "range not kept");
  assert.equal(range(goal({ value: null })) + range(goal({ unit: "ms" })), "");
  assert.equal(shortId("db747202-1111-4222-8333-444455556666"), "db747202");
});

test("a link to a section opens the part of the tab that holds it, and an unknown one opens the first part", () => {
  assert.equal(viewOf("answers", null, "#checker"), "tests");
  assert.equal(viewOf("answers", "understanding", "#checker"), "understanding", "a part that is named wins");
  assert.equal(viewOf("search", null, "#reports"), "queries");
  assert.equal(viewOf("library", "tests", ""), "catalogue");
  assert.equal(viewOf("overview", "tests", ""), "");
  for (const parts of Object.values(VIEWS)) assert.equal(new Set(parts.flatMap(([, , ids]) => ids)).size, parts.flatMap(([, , ids]) => ids).length, "a section is in one part of its tab");
});
