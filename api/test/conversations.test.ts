import assert from "node:assert/strict";
import { test } from "node:test";

process.env.LANGFUSE_LINK = "http://localhost:3100/project/bookhound/";
const { alike, flow, follows, total, trace } = await import("../src/conversations.ts");
type Answer = Parameters<typeof total>[0][number];
const answer = (over: Partial<Answer>): Answer => ({ id: "a", question: "q", at: "", ms: 1000, tokens_in: 10, tokens_out: 1, calls: 1, calls_failed: 0, claims: 4, supported: 4, failure: "none", outcome: "answered", outlier: "none",
  measured: {}, vote: 0, reasons: [], reviewed: null, personal: false, version: null, kind: "topical", named: "none", names: [], withdrawn: 0, persona: "", meant: null, ...over });

test("a row adds up, and one bad answer is not averaged away", () => {
  const row = total([answer({ claims: 20, supported: 20, vote: 1 }), answer({ claims: 1, supported: 0, failure: "unsupported", vote: -1, ms: 5000 }), answer({ claims: null, supported: null, ms: null })]);
  assert.deepEqual(row, { answers: 3, tokens_in: 30, tokens_out: 3, claims: 21, supported: 20, withdrawn: 0, slowest: 5000, up: 1, down: 1, failures: ["unsupported"] });
  assert.equal(total([answer({ ms: null })]).slowest, null);
});

const turn = (question: string, persona = "", outcome: string | null = "answered") => ({ question, persona, outcome });

test("the same question in other words is told from the next question", () => {
  assert.ok(alike("What is rank fusion?", "Explain rank fusion") && alike("How do I evaluate agents?", "how to evaluate an agent"));
  assert.ok(!alike("How do I evaluate agents?", "How do I evaluate retrieval?") && !alike("why?", "how?"), "no words left is no likeness");
});

test("each question is told by how it follows the ones before it", () => {
  assert.deepEqual(follows([turn("What is rank fusion?"), turn("Explain rank fusion"), turn("Who invented it?"), turn("What is rank fusion?", "coach"), turn("What is rank fusion?", "coach"), turn("It joins two lists", "interviewer", "marked"), turn("And its limits?", "coach")]),
    ["first", "again", "next", "handed", "next", "reply", "next"], "the other length of a spoken answer is no second try, and a reply is no question");
});

test("only a question that is not the first one can be asked again", () => {
  const f = flow([{ ...turn("What is fusion?"), conversation: "a" }, { ...turn("Explain fusion"), conversation: "a" }, { ...turn("What is fusion?"), conversation: "b" }, { ...turn("By Baker?", "", "asked_back"), conversation: "c" }]);
  assert.deepEqual(f, { questions: 4, later: 1, again: 1, handed: 0, asked_back: 1 }, "the same question in another conversation is a new start");
});

test("a trace has the id of the answer without dashes", () => {
  assert.equal(trace("e7ffe747-8119-46b8-ab06-65fc50193514"), "http://localhost:3100/project/bookhound/traces/e7ffe747811946b8ab0665fc50193514");
});
