// The finding at the top of the Quality page, and the list of metrics below it. Both only repeat the verdicts of the server.
import assert from "node:assert/strict";
import { test } from "node:test";
import { VERDICTS, type Goal, type Quality, type Readiness } from "../app/quality/model.ts";
import { ABOUT, bullet, filtered, filterOf, findings, gap, headline, label, madeWith, nextSort, nextStep, noFinding, sorted, sortOf, tally, verdictOf } from "../app/quality/metrics-model.ts";

const goal = (over: Partial<Goal> = {}): Goal => ({ dimension: "A", name: "Typo recovery rate", goal: 0.95, more: true, unit: "share", value: 0.8, part: null, range: [0.7, 0.88], n: 100, source: null, at: null, needs: null, state: "missed", ...over });
const states: Goal["state"][] = ["met", "missed", "open", "few", "unproven", "clean", "baseline", "missing"];
const weak: Readiness = { area: "Search tests", ran: null, size: "", status: "Not run", why: "", next: "", href: "", ready: null };

test("a value above its target has no verdict when the server gave none", () => {
  const g = goal({ goal: 0.97, value: 0.99, range: [0.964, 0.997], state: "open" });
  assert.equal(VERDICTS[verdictOf(g)].words, "No verdict");
  assert.deepEqual(findings([g]), []);
});

test("only a target that was missed is a finding, and too little evidence is none", () => {
  assert.deepEqual(findings(states.map((state) => goal({ state }))).map((g) => g.state), ["missed"]);
  assert.equal(headline(goal()), "Typo recovery rate is below target");
  assert.equal(headline(goal({ name: "False refusal rate", value: 0.1, goal: 0.05, more: false })), "False refusal rate is above target");
});

test("the finding does not change with the order of its size, because units can not be compared", () => {
  const list = [goal({ name: "a", value: 0.94 }), goal({ name: "b", unit: "ms", value: 90000, goal: 3000, more: false }), goal({ name: "c", value: 0.1 })];
  assert.deepEqual(findings(list).map((g) => g.name), ["a", "b", "c"]);
});

test("a gap is said in the unit of its metric", () => {
  assert.equal(gap(goal({ value: 0.826 })), "12.4 percentage points below target");
  assert.equal(gap(goal({ unit: "score", value: 0.75, goal: 0.85 })), "0.10 below target");
  assert.equal(gap(goal({ unit: "ms", value: 5500, goal: 3000 })), "2.5 s above target");
  assert.equal(gap(goal({ value: null })) + gap(goal({ goal: null })), "", "nothing measured is no distance");
});

test("without a finding the page says what is not known, and never that all is well", () => {
  assert.equal(noFinding([goal({ state: "missing", value: null })], [weak]).title, "Nothing has been measured yet");
  const some = noFinding([goal({ state: "met" }), goal({ state: "open" })], [weak]);
  assert.equal(some.title, "Evaluation coverage is incomplete");
  assert.match(some.detail, /1 met, 1 without a verdict, 0 not measured. 1 of 1 evaluations can not be relied on yet/);
  assert.equal(noFinding([goal({ state: "met" })], [{ ...weak, ready: true }]).title, "No metric missed its target");
});

test("every metric is under exactly one filter, and the counts add up", () => {
  const goals = states.map((state) => goal({ state, value: state === "missing" ? null : 0.8 })), n = tally(goals);
  assert.deepEqual(n, { all: 8, met: 1, missed: 1, none: 5, missing: 1 });
  assert.equal(n.met + n.missed + n.none + n.missing, n.all);
  for (const key of ["met", "missed", "none", "missing"] as const) assert.equal(filtered(goals, key).length, n[key]);
  assert.equal(filterOf("constructor"), "all"); assert.equal(filterOf(null), "all"); assert.equal(filterOf("missed"), "missed");
});

test("sorting keeps units apart, and what was not measured comes last in both directions", () => {
  const list = [goal({ name: "none", value: null }), goal({ name: "slow", unit: "ms", value: 5000 }), goal({ name: "high", value: 0.9 }), goal({ name: "low", value: 0.1 })];
  assert.deepEqual(sorted(list, sortOf("value")).map((g) => g.name), ["low", "high", "slow", "none"]);
  assert.deepEqual(sorted(list, sortOf("-value")).map((g) => g.name), ["high", "low", "slow", "none"]);
  assert.deepEqual(sorted(list, null), list, "without a sort the order of the server stays");
  assert.equal(sortOf("-constructor"), null);
  assert.deepEqual([nextSort(null, "n"), nextSort(sortOf("n"), "n"), nextSort(sortOf("-n"), "n")], ["n", "-n", null]);
});

test("the bar shows the result, the target and the range on one scale, and a time has room to the right", () => {
  const b = bullet(goal({ value: 0.826, range: [0.762, 0.876] }))!;
  assert.deepEqual([b.value, b.goal, ...b.range!].map((x) => Number(x.toFixed(1))), [82.6, 95, 76.2, 87.6]);
  const t = bullet(goal({ unit: "ms", value: 6000, goal: 3000 }))!;
  assert.ok(t.value < 100 && t.goal < t.value); assert.equal(t.range, null);
  assert.equal(bullet(goal({ goal: null })), null); assert.equal(bullet(goal({ value: null })), null);
});

test("each state has a next step, and a metric without a description is still listed", () => {
  for (const state of states) assert.ok(nextStep(goal({ name: "A new metric", state, needs: "a test" })).text);
  assert.equal(label(goal({ name: "A new metric" })), "A new metric");
  assert.equal(label(goal({ name: "Statements backed by a source" })), "Supported claims");
  assert.ok(Object.values(ABOUT).every((a) => a.what && a.how));
});

test("the models behind a figure come from its own test, and a figure from daily use names none", () => {
  const q = { evals: [{ suite: "lookups", created_at: "2026-12-01T10:00:00Z", config: { chat: "chat-a", embed: "embed-a", rerank: "", made_with: { app: "0.1.0" } }, metrics: {}, failures: [] }] } as unknown as Quality;
  assert.deepEqual(madeWith(q, goal({ at: "2026-12-01T10:00:00Z" })), [["Bookhound", "0.1.0"], ["Chat model", "chat-a"], ["Embeddings", "embed-a"]]);
  assert.deepEqual(madeWith(q, goal({ name: "Format compliance" })), []);
});
