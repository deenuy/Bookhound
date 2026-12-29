// The search test over time: where points go, where a line breaks, what a change says, and the sentence that states the result.
// The numbers in these fixtures are invented to test the rules. They are never shown on the page.
import assert from "node:assert/strict";
import { test } from "node:test";
import { BESIDE, BOX, changes, dateText, dodge, letter, rows, series, ticksOf, tip, timeScale, valueScale, verdict, type Change, type Measure, type Method, type Paired, type ProgressRun } from "../app/quality/progress-model.ts";

const cell = (mean: number) => ({ mean, low: mean - 0.05, high: mean + 0.05 });
const methods = (mean: number) => {
  const measures = { "ndcg@10": cell(mean), "recall@10": cell(mean), "mrr@10": cell(mean) };
  return { keyword: measures, meaning: measures, hybrid: measures };
};
const change = (difference: number | null, low: number | null, high: number | null, verdict: string): Change => ({ difference, low, high, verdict });
const paired = (c: Change): Paired => {
  const one = { "ndcg@10": c, "recall@10": c, "mrr@10": c };
  return { held_out: { keyword: one, meaning: one, hybrid: one }, development: { keyword: one, meaning: one, hybrid: one } };
};
function run(id: number, at: string, over: Partial<{ app: string; set: string; comparable: boolean; missing: number; passages: string; search: Record<string, unknown>; mean: number; paired: { first?: Paired; previous?: Paired }; first: number | null }> = {}): ProgressRun {
  return {
    id, at,
    config: {
      app: over.app ?? "0.12.0", commit: "", embedding: "model", library: "lib",
      set: { hash: over.set ?? "set-a", books: 12, questions: 40 },
      run: { books_present: 12 - (over.missing ?? 0), missing: over.missing ?? 0, questions_run: 40, comparable: over.comparable ?? true, comparable_with: { first: over.first ?? null, previous: null } },
      passages: { books: 12, chunks: 900, hash: over.passages ?? "p1" },
      halves: { held_out: 20, development: 20 }, search: over.search ?? { k: 10 }, method: {},
    },
    metrics: { held_out: methods(over.mean ?? 0.5), development: methods(over.mean ?? 0.5), ...(over.paired ? { paired: over.paired } : {}) },
  };
}

test("a date is written day, month and year, from the date of the run", () => {
  assert.equal(dateText("2026-12-29T10:00:00Z"), "29 Dec 2026");
  assert.equal(dateText("2026-01-05T23:30:00Z"), "5 Jan 2026");
});

test("points sit at their real dates, and the scale is fixed from 0 to 1", () => {
  const runs = [run(1, "2026-12-01T00:00:00Z"), run(2, "2026-12-11T00:00:00Z")];
  const x = timeScale(runs);
  const first = x("2026-12-01T00:00:00Z"), last = x("2026-12-11T00:00:00Z");
  assert.ok(first > BOX.left && last < BOX.right && first - BOX.left === BOX.right - last, "the ends keep the same room to the axis");
  assert.equal(x("2026-12-06T00:00:00Z"), (BOX.left + BOX.right) / 2, "halfway in time is halfway across");
  assert.equal(valueScale(0), BOX.bottom);
  assert.equal(valueScale(1), BOX.top);
  assert.equal(valueScale(1.4), BOX.top, "a value above 1 is drawn at the top, never beyond the axis");
});

test("one run sits in the middle, so a single point is not pushed to an edge", () => {
  const x = timeScale([run(1, "2026-12-01T00:00:00Z")]);
  assert.equal(x("2026-12-01T00:00:00Z"), (BOX.left + BOX.right) / 2);
});

test("a single run draws points and no line", () => {
  const s = series([run(1, "2026-12-01T00:00:00Z")], "hybrid", "ndcg@10");
  assert.equal(s.points.length, 1);
  assert.deepEqual(s.lines, []);
});

test("a line joins runs of one test set and breaks where the set changes or a run is not compared", () => {
  const runs = [
    run(1, "2026-12-01T00:00:00Z"), run(2, "2026-12-02T00:00:00Z"),
    run(3, "2026-12-03T00:00:00Z", { set: "set-b" }), run(4, "2026-12-04T00:00:00Z", { set: "set-b" }),
    run(5, "2026-12-05T00:00:00Z", { set: "set-b", comparable: false, missing: 1 }),
  ];
  const s = series(runs, "hybrid", "ndcg@10");
  assert.deepEqual(s.lines.map((l) => l.map((p) => p.run.id)), [[1, 2], [3, 4]]);
  assert.equal(s.points.length, 5, "every run has a point, including the one that is not compared");
  assert.equal(s.points[4].comparable, false, "it is drawn hollow");
});

test("a point whose range is missing is drawn without one", () => {
  const r = run(1, "2026-12-01T00:00:00Z");
  r.metrics.held_out.hybrid["ndcg@10"] = { mean: 0.5, low: null, high: null };
  const s = series([r], "hybrid", "ndcg@10");
  assert.equal(s.points[0].yLow, null);
  assert.equal(s.points[0].yHigh, null);
});

test("the three methods of a run stand side by side, inside the plot", () => {
  const runs = [run(1, "2026-12-01T00:00:00Z"), run(2, "2026-12-11T00:00:00Z")];
  const xs = (["keyword", "hybrid", "meaning"] as Method[]).map((m) => series(runs, m, "ndcg@10").points.map((p) => p.x));
  assert.ok(xs[1][0] - xs[0][0] >= 6 && xs[2][0] - xs[1][0] >= 6, "their ranges do not cover each other");
  assert.ok(xs[0][0] - 4 > BOX.left && xs[2][1] + 4 < BOX.right);
  assert.equal(BESIDE.hybrid, 0, "hybrid stands at the date itself");
});

test("each run before which something changed has one letter, with everything that changed", () => {
  const runs = [
    run(1, "2026-12-01T00:00:00Z"),
    run(2, "2026-12-02T00:00:00Z", { passages: "p2" }),
    run(3, "2026-12-03T00:00:00Z", { passages: "p2" }),
    run(4, "2026-12-04T00:00:00Z", { app: "0.12.1", passages: "p2", search: { k: 20 } }),
    run(5, "2026-12-05T00:00:00Z", { app: "0.12.1", passages: "p3", search: { k: 20 }, set: "set-b" }),
  ];
  assert.deepEqual(changes(runs), [
    { index: 1, letter: "A", what: ["the text of the books"] },
    { index: 3, letter: "B", what: ["version 0.12.0 to 0.12.1", "the settings of search"] },
    { index: 4, letter: "C", what: ["a new test set, so a new line begins"] },
  ]);
  assert.deepEqual([0, 25, 26, 51, 52].map(letter), ["A", "Z", "AA", "AZ", "BA"]);
});

test("the first and the last run have a date under the axis, and one run has one", () => {
  const runs = [1, 2, 3].map((d) => run(d, `2026-12-0${d}T00:00:00Z`));
  assert.deepEqual(ticksOf([]), []);
  assert.deepEqual(ticksOf(runs.slice(0, 1)), [0]);
  assert.deepEqual(ticksOf(runs), [0, 2]);
});

test("labels at one height are pushed apart, and none leaves the plot", () => {
  assert.deepEqual(dodge([100, 102, 104], 15), [100, 115, 130]);
  assert.deepEqual(dodge([200, 50], 15), [200, 50]);
  assert.deepEqual(dodge([198, 200], 15, 200), [185, 200]);
});

test("nothing measured says so, and one run is the baseline", () => {
  assert.equal(verdict([]), "Nothing has been measured yet.");
  assert.match(verdict([run(1, "2026-12-01T00:00:00Z")]), /^This is the baseline\./);
});

test("a run with books missing is not compared, and the sentence says why", () => {
  const runs = [run(1, "2026-12-01T00:00:00Z"), run(2, "2026-12-02T00:00:00Z", { comparable: false, missing: 2 })];
  assert.equal(verdict(runs), "The latest run is not compared with others, because 2 books of its test set are missing.");
});

test("better is said only when the range of the change is above zero", () => {
  const first = run(1, "2026-12-01T00:00:00Z");
  const better = run(2, "2026-12-02T00:00:00Z", { first: 1, paired: { first: paired(change(0.031, 0.012, 0.05, "better")) } });
  assert.equal(verdict([first, better]), "Better since the baseline. Hybrid nDCG@10 changed by +0.031, 95% range 0.012 to 0.050.");
  const same = run(2, "2026-12-02T00:00:00Z", { first: 1, paired: { first: paired(change(0.004, -0.01, 0.018, "no clear difference")) } });
  assert.match(verdict([first, same]), /^No clear difference since the baseline\./);
  const worse = run(2, "2026-12-02T00:00:00Z", { first: 1, paired: { first: paired(change(-0.02, -0.04, -0.001, "worse")) } });
  assert.match(verdict([first, worse]), /^Worse since the baseline\./);
});

test("with too few books there is no verdict, and the sentence says so", () => {
  const first = run(1, "2026-12-01T00:00:00Z");
  const few = run(2, "2026-12-02T00:00:00Z", { first: 1, paired: { first: paired(change(0.02, null, null, "too few books to judge")) } });
  assert.equal(verdict([first, few]), "Too few books to judge a change since the baseline.");
});

test("the table has every run, both halves and every method, with the changes named", () => {
  const first = run(1, "2026-12-01T00:00:00Z");
  const second = run(2, "2026-12-02T00:00:00Z", { first: 1, paired: { first: paired(change(0.031, 0.012, 0.05, "better")), previous: paired(change(0.031, 0.012, 0.05, "better")) } });
  const table = rows([first, second]);
  assert.equal(table.length, 2 * 2 * 3);
  const last = table.find((r) => r.key === "2-held_out-hybrid");
  assert.ok(last);
  assert.equal(last.ndcg, "0.500 (0.450 to 0.550)");
  assert.equal(last.first, "+0.031, range 0.012 to 0.050, better");
  assert.equal(table.find((r) => r.key === "1-held_out-hybrid")?.first, "not compared", "the first run has nothing to compare with");
});

test("a tooltip says the method, the date, the version, the value and its range", () => {
  const s = series([run(1, "2026-12-01T00:00:00Z")], "keyword", "mrr@10").points[0];
  assert.equal(tip(s, "keyword" as Method, "mrr@10" as Measure), "Keyword, 1 Dec 2026, version 0.12.0: MRR@10 0.500, 95% range 0.450 to 0.550");
});
