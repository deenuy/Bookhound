// When a question to practise comes back. No database is needed.
import assert from "node:assert/strict";
import { test } from "node:test";
import { next, type Turn } from "../src/spacing.ts";

test("each good result in a row brings the question back later, up to two months", () => {
  let turn: Turn | undefined;
  const days: number[] = [];
  for (let i = 0; i < 7; i++) { const today = turn?.due ?? "2026-12-30"; turn = next(16, 20, today, turn); days.push((Date.parse(turn.due) - Date.parse(today)) / 86_400_000); }
  assert.deepEqual(days, [3, 7, 14, 30, 60, 60, 60]);
});

test("a weak result comes back tomorrow and starts again", () => {
  assert.deepEqual(next(5, 20, "2026-12-31", { good: 4, due: "2026-12-31" }), { good: 0, due: "2027-01-01" });
  assert.deepEqual(next(11, 20, "2026-12-31"), { good: 0, due: "2027-01-01" }); assert.equal(next(12, 20, "2026-12-31").good, 1);
});

test("a good result before its day changes nothing, and one after it counts from today", () => {
  const last = { good: 2, due: "2027-01-10" };
  assert.deepEqual(next(20, 20, "2027-01-04", last), last); assert.deepEqual(next(20, 20, "2027-02-01", last), { good: 3, due: "2027-02-15" });
});
