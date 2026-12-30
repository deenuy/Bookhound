// The question box: when @ opens the list, what stands in it, and what is left of the text. A second agent is made up here, because the page may not assume that there is only one.
import assert from "node:assert/strict";
import { test } from "node:test";
import { type Agent, agentOf, called, matching, pressed, typed, without } from "../agents.ts";

const agent = (id: string, name: string, personas = [id]): Agent => ({ id, handle: id, name, about: "", personas });
const coach = agent("coach", "Interview coach", ["coach", "interviewer"]), other = agent("scribe", "Meeting scribe"), all = [coach, other];
const end = (text: string) => typed(text, text.length);

test("@ opens at the start or after a space, and nowhere else", () => {
  assert.deepEqual(end("@"), { at: 0, word: "" }); assert.deepEqual(end("@co"), { at: 0, word: "co" }); assert.deepEqual(end("Why? @co"), { at: 5, word: "co" }); assert.deepEqual(end("Why?\n@"), { at: 5, word: "" });
  for (const text of ["", "coach", "ann@example.org", "ann@", "@coach why", "@ ", "(@co", "@@"]) assert.equal(end(text), null, text);
  assert.deepEqual(typed("@co why", 3), { at: 0, word: "co" }, "what counts is the caret"); assert.equal(typed("@co why", 0), null);
});

test("the list is filtered by the handle and by each word of the name", () => {
  assert.deepEqual(matching(all, ""), all); assert.deepEqual(matching(all, "CO"), [coach]); assert.deepEqual(matching(all, "int"), [coach]); assert.deepEqual(matching(all, "meet"), [other]);
  assert.deepEqual(matching(all, "oach"), []); assert.deepEqual(matching([], ""), []);
  const adviser = { ...agent("exec", "Executive advisor"), also: ["cxo", "cfo"] };
  for (const word of ["exec", "CF", "cxo", "adv"]) assert.deepEqual(matching([coach, adviser], word), [adviser], word);
});

test("choosing takes the @ out and leaves the rest as it was", () => {
  assert.deepEqual(without("@co", 0, 3), { text: "", caret: 0 });
  assert.deepEqual(without("@co why does it work?", 0, 3), { text: "why does it work?", caret: 0 });
  assert.deepEqual(without("Why @co does it work?", 4, 7), { text: "Why does it work?", caret: 4 });
  assert.deepEqual(without("Why does it work? @co", 18, 21), { text: "Why does it work? ", caret: 18 });
});

test("the keys while a list is open", () => {
  assert.deepEqual(pressed("ArrowDown", 0, 2), { act: "move", to: 1 }); assert.deepEqual(pressed("ArrowDown", 1, 2), { act: "move", to: 0 }); assert.deepEqual(pressed("ArrowUp", 0, 2), { act: "move", to: 1 });
  for (const key of ["Enter", "Tab"]) assert.deepEqual(pressed(key, 0, 1), { act: "choose" });
  assert.deepEqual(pressed("Escape", 0, 1), { act: "close" });
  assert.equal(pressed("a", 0, 1), null); assert.equal(pressed("Enter", 0, 0), null, "without a list Enter sends");
});

test("a saved conversation goes on with the agent that wrote it", () => {
  assert.equal(agentOf(all, "interviewer"), coach); assert.equal(agentOf(all, "scribe"), other);
  for (const p of [null, undefined, "", "gone"]) assert.equal(agentOf(all, p), undefined);
});

test("a handle at the start of a text calls its agent", () => {
  const adviser = { ...agent("exec", "Executive advisor"), also: ["cxo", "cfo"] };
  assert.deepEqual(called([coach, adviser], "@coach  why does it work? "), { agent: "coach", text: "why does it work?" });
  assert.deepEqual(called([coach, adviser], "@CFO is it worth it?"), { agent: "exec", text: "is it worth it?" });
  for (const text of ["zero trust", "@nobody why?", "@coach", "@coach ", "ann@example.org writes", "why @coach?"]) assert.equal(called([coach, adviser], text), null, text);
  assert.equal(called([], "@coach why?"), null, "without agents it is a search like any other");
});
