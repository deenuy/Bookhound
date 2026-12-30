import assert from "node:assert/strict";
import { test } from "node:test";
import { inMarks, notes, numbered } from "../answer.ts";
import { another, asker, choices, exerciseText, marked, openQuestion, otherLength, returns, withPractice } from "../coach.ts";
import { toMarkdown } from "../markdown.ts";

const LABEL = "Made-up data for practice";
const x = { label: LABEL, setting: "Two sizes were tried.", columns: ["Size (tokens)", "Recall"], rows: [["256", "0.81"], ["1024", "0.62 | [1]"]], question: "Which size would you ship, and why?" };
const why = { about: "why", question: "Why does size matter?" }, limits = { about: "limits", question: "Where does it fail?" };
const answer = (over: object = {}) => ({ done: true, answer: "Small chunks are found more often [2].", sources: [{ n: 2, page: 3, document_id: 7, title: "Rivers" }], steps: [{ name: "suggest", text: "", exercise: x, interview: [why, limits], ...over }], blocks: null });
const reply = (read: "question" | "explanation", blocks: any = null, more: any[] = []) => ({ done: true, steps: [{ name: "hear", read, reply_to: x.question }, ...more], blocks });

test("the practical question is open first, and marks bring the next one", () => {
  assert.equal(openQuestion([answer()]), x.question);
  assert.equal(openQuestion([answer(), reply("explanation", [{ type: "marks", next: "What does it cost?" }])]), "What does it cost?");
  assert.equal(openQuestion([answer(), reply("explanation", [{ type: "marks", next: null }])]), undefined);
  assert.equal(openQuestion([]), undefined);
});

test("a question of the reader leaves the one of the interviewer open, and so does a reply without marks", () => {
  assert.equal(openQuestion([answer(), reply("question", null, [{ name: "suggest", interview: [limits] }])]), x.question);
  assert.equal(openQuestion([answer(), reply("explanation", [{ type: "abstain" }])]), x.question);
  assert.equal(openQuestion([answer(), { ...answer({ exercise: undefined, interview: [limits] }) }]), limits.question, "a new answer without a reply brings its own");
});

test("without a practical question the first plain one is asked, and is no choice", () => {
  const plain = answer({ exercise: undefined });
  assert.equal(openQuestion([plain]), why.question);
  assert.deepEqual(choices(plain), [limits]); assert.deepEqual(choices(answer()), [why, limits]); assert.deepEqual(choices({ steps: [] }), []);
});

test("an answer can be had in its other length once, and the question of the interviewer stays open", () => {
  const said = (question: string, ...parts: string[]) => ({ ...answer(), question, blocks: [{ type: "script", parts: parts.map((title) => ({ title })) }] });
  const short = said("Why?"), long = { ...said("Why?", "Idea", "Costs"), steps: [{ name: "plan", again: true }] };
  assert.equal(otherLength([short]), "long"); assert.equal(otherLength([long]), "short"); assert.equal(otherLength([short, long]), undefined);
  assert.equal(otherLength([said("Design a cache", "Requirements", "Estimates")]), undefined); assert.equal(otherLength([said("Why, in two minutes?", "Idea")]), undefined);
  assert.equal(otherLength([answer()]), undefined); assert.equal(otherLength([]), undefined);
  assert.equal(openQuestion([short, long]), x.question);
});

test("a question belongs to the turn that asked it last", () => {
  const first = { ...answer(), persona: "coach" }, brief = { ...answer({ exercise: undefined, interview: [limits, why] }), persona: "exec" }, marks = { ...reply("explanation", [{ type: "marks", next: "What does it cost?" }]), persona: "cfo" };
  assert.equal(asker([first, brief, marks], x.question), first); assert.equal(asker([first, brief, marks], limits.question), brief); assert.equal(asker([first, brief, marks], "What does it cost?"), marks);
  assert.equal(asker([first], "Who?"), undefined);
  assert.equal(another(brief, limits.question), why.question); assert.equal(another(brief, why.question), limits.question);
  assert.equal(another(answer({ exercise: undefined, interview: [why] }), why.question), undefined); assert.equal(another(undefined), undefined);
});

test("a copy and an export say that the data is made up, and give it no number of a source", () => {
  const copy = withPractice(numbered(answer())), file = toMarkdown([{ question: "Q", checks: { unsupported: [] }, ...copy }]);
  for (const text of [copy.answer, file]) {
    assert.ok(text.indexOf(LABEL) > 0 && text.indexOf(LABEL) < text.indexOf("| 256 |"), "the words stand above the table");
    assert.ok(text.includes("found more often [1]") && text.includes("0.62 \\| (1)"), text);
  }
  assert.equal(copy.sources.length, 1);
  assert.ok(exerciseText({ ...x, label: "" }).startsWith(`**${LABEL}**`), "also when the label got lost");
  assert.equal(withPractice({ answer: "x" }).answer, "x");
});

test("the notes in marks follow the order of the page", () => {
  const p = (n: number, said: any) => ({ text: `P${n}`, said, citations: [{ n, document_id: n, page: 1 }] });
  const b = { type: "marks" as const, question: "Q", points: [p(1, "no"), p(2, "yes"), p(3, "opposite")], mistakes: [], better: p(4, ""), worked: [], marks: [] };
  assert.deepEqual(inMarks(b).map((g) => g.map((s) => s.text)), [["P2"], ["P1"], ["P3"], ["P4"], []]);
  assert.deepEqual(notes("", [b], [1, 2, 3, 4].map((n) => ({ n, document_id: n, page: 1 }))).list.map((s) => s.n), [2, 1, 3, 4]);
});

test("only a reply with marks can come back, and the page says when", () => {
  assert.ok(marked([{ type: "marks", most: 20 }]));
  for (const b of [null, undefined, [], [{ type: "abstain" }], [{ type: "marks", most: null }]]) assert.equal(marked(b), false);
  assert.match(returns("2027-01-03", "en-GB"), /^It comes back on Sunday,? 3 January\.$/);
});
