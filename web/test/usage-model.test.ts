// The rules behind the AI usage page: how a cost reads, how a share reads, what a step is called and which figures are out of date.
import assert from "node:assert/strict";
import { test } from "node:test";
import { answersFor, cachedShare, cost, stepName, usd } from "../app/usage/model.ts";

test("a period with no calls costs nothing, and only calls without a price are no price", () => {
  assert.equal(cost({ calls: 0, cost: 0, unpriced: 0 }), "$0.00");
  assert.equal(cost({ calls: 3, cost: 0, unpriced: 3 }), "no price");
  assert.equal(cost({ calls: 3, cost: 1.5, unpriced: 1 }), "$1.50 and more");
  assert.equal(cost({ calls: 3, cost: 1.5, unpriced: 0 }), "$1.50");
});

test("a cost that is small but not nothing is not shown as zero", () => {
  assert.equal(usd(0.004), "under $0.01");
  assert.equal(usd(0), "$0.00");
});

test("a small share of cached input is under 1%, not 0%", () => {
  assert.equal(cachedShare({ input: 1000, cached: 3 }), "under 1% of input was cached");
  assert.equal(cachedShare({ input: 1000, cached: 250 }), "25% of input was cached");
  assert.equal(cachedShare({ input: 0, cached: 5 }), null);
  assert.equal(cachedShare({ input: 1000, cached: 0 }), null);
});

test("a step with no plain name is shown in words, never as its internal name", () => {
  assert.equal(stepName("guard"), "Checking the question is for the books");
  assert.equal(stepName("write_blocks"), "Writing an answer in parts");
  assert.equal(stepName("exercise_check"), "Checking a practice reply");
  assert.equal(stepName("pick_books"), "Pick books");
});

test("figures are current only for the period and feature now chosen", () => {
  const data = { days: 30, feature: "" };
  assert.equal(answersFor(data, 30, ""), true);
  assert.equal(answersFor(data, 7, ""), false);
  assert.equal(answersFor(data, 30, "ask"), false);
  assert.equal(answersFor(null, 30, ""), false);
});
