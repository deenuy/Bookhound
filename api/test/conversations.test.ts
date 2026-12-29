import assert from "node:assert/strict";
import { test } from "node:test";

process.env.LANGFUSE_LINK = "http://localhost:3100/project/bookhound/";
const { total, trace } = await import("../src/conversations.ts");
type Answer = Parameters<typeof total>[0][number];
const answer = (over: Partial<Answer>): Answer => ({ id: "a", question: "q", at: "", ms: 1000, tokens_in: 10, tokens_out: 1, calls: 1, calls_failed: 0, claims: 4, supported: 4, failure: "none", outcome: "answered", outlier: "none",
  measured: {}, vote: 0, reasons: [], reviewed: null, personal: false, version: null, ...over });

test("a row adds up, and one bad answer is not averaged away", () => {
  const row = total([answer({ claims: 20, supported: 20, vote: 1 }), answer({ claims: 1, supported: 0, failure: "unsupported", vote: -1, ms: 5000 }), answer({ claims: null, supported: null, ms: null })]);
  assert.deepEqual(row, { answers: 3, tokens_in: 30, tokens_out: 3, claims: 21, supported: 20, slowest: 5000, up: 1, down: 1, failures: ["unsupported"] });
  assert.equal(total([answer({ ms: null })]).slowest, null);
});

test("a trace has the id of the answer without dashes", () => {
  assert.equal(trace("e7ffe747-8119-46b8-ab06-65fc50193514"), "http://localhost:3100/project/bookhound/traces/e7ffe747811946b8ab0665fc50193514");
});
