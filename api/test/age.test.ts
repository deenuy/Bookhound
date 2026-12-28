// How long ago something was, in one unit. It lives in web/, which has no test runner of its own, and needs no database.
import assert from "node:assert/strict";
import { test } from "node:test";
import { age } from "../../web/age.ts";

const NOW = Date.parse("2026-12-28T12:00:00Z"), M = 60, H = 60 * M, D = 24 * H;
const ago = (seconds: number) => age(new Date(NOW - seconds * 1000).toISOString(), NOW);

test("an age has one unit and is rounded down", () => {
  const borders: [number, string][] = [[1, "1s"], [59, "59s"], [M, "1m"], [H - 1, "59m"], [H, "1h"], [D - 1, "23h"], [D, "1d"], [7 * D - 1, "6d"], [7 * D, "1w"], [35 * D, "5w"], [60 * D, "8w"],
    [61 * D, "2mo"], [130 * D, "4mo"], [365 * D - 1, "11mo"], [365 * D, "1y"], [800 * D, "2y"]];
  for (const [seconds, short] of borders) assert.equal(ago(seconds).short, short);
});

test("just now, a clock that is ahead, and the words for a screen reader", () => {
  assert.deepEqual([ago(0.4), ago(-90)].map((a) => a.short), ["now", "now"]);
  assert.deepEqual([ago(0).long, ago(D).long, ago(2 * D).long, ago(130 * D).long], ["just now", "1 day ago", "2 days ago", "4 months ago"]);
});
