import assert from "node:assert/strict";
import { test } from "node:test";
import { EMPTY, fitting, type Story, storyText } from "../stories.ts";

const story = (id: number, title: string, more = {}): Story => ({ id, title, story: { ...EMPTY, ...more }, updated_at: "" });
const late = story(1, "The late index", { situation: "We were going to miss a deadline.", action: "I cut the scope." }), quarrel = story(2, "Two teams disagreed", { result: "They agreed on one format." });

test("the stories that share words with the question are offered, the closest first", () => {
  assert.deepEqual(fitting("Tell me about a time you missed a deadline", [quarrel, late]), [late]);
  assert.deepEqual(fitting("Describe a situation where teams disagreed about a deadline", [late, quarrel]).map((s) => s.id), [2, 1]);
  assert.deepEqual(fitting("Tell me about a time when you were wrong", [late, quarrel]), [], "words that every such question has fit nothing");
});

test("a copy has the words of the reader and only the parts that were written", () => {
  assert.equal(storyText(late), "The late index\n\nSituation\nWe were going to miss a deadline.\n\nAction\nI cut the scope.");
});
