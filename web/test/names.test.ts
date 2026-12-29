import assert from "node:assert/strict";
import test from "node:test";
import { open, type Spelling, use, worth } from "../names.ts";

const s: Spelling = { from: "Penhalow", to: "Penhallow", kind: "person" };

test("only the typed words are replaced, and only once", () => {
  assert.equal(use("What does Penhalow say? Penhalow is good.", s), "What does Penhallow say? Penhalow is good.");
  assert.equal(use("Something else", s), "Something else");
  assert.equal(use("What does Penhalow say?", { ...s, to: "$& Penhallow" }), "What does $& Penhallow say?"); // a title may hold any sign
});

test("a suggestion that was turned down or no longer fits is not shown", () => {
  assert.equal(open([s], "What does Penhalow say?", []), s);
  assert.equal(open([s], "What does Penhalow say?", ["Penhalow"]), undefined);
  assert.equal(open([s], "What does she say?", []), undefined);
});

test("a single word and a very long text are not checked", () => {
  assert.equal(worth("Penhalow"), false);
  assert.equal(worth("does Penhalow"), true);
  assert.equal(worth("a ".repeat(1500)), false);
});
