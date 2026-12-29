import assert from "node:assert/strict";
import { test } from "node:test";
import { CHOICES, EMPTY, isEmpty, left, same, WARMTH } from "../preferences.ts";

test("what the server tidied does not look like a change", () => {
  assert.ok(same({ ...EMPTY, about: "I build\n search " }, { ...EMPTY, about: "I build search" }));
  assert.ok(!same({ ...EMPTY, length: "short" }, EMPTY));
  assert.ok(isEmpty({ ...EMPTY, about: "  \n" }));
  assert.ok(same({ ...EMPTY, call_me: " Ada " }, { ...EMPTY, call_me: "Ada" }));
  for (const part of [{ warmth: "off" }, { use_name: false }, { call_me: "Ada" }]) assert.ok(!isEmpty({ ...EMPTY, ...part }));
  assert.ok(WARMTH.some(([value]) => value === EMPTY.warmth));
});

test("the space that is left is said only near the limit", () => {
  assert.equal(left("a".repeat(100), 600), "");
  assert.equal(left("a".repeat(590), 600), "10 characters left");
});

test("every choice can be taken back", () => {
  for (const c of Object.values(CHOICES)) assert.equal(c.options[0][0], null);
});
