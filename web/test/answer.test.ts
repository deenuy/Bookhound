import assert from "node:assert/strict";
import { test } from "node:test";
import { type Block, drawable, followUps, notes, numbered, once, sides, spoken } from "../answer.ts";

const c = [{ n: 1, document_id: 7, page: 3 }], s = { text: "A delta is land.", citations: c };
const ALL = [
  { type: "summary", sentences: [s] }, { type: "compare_table", columns: ["", "Delta", "Estuary"], rows: [[s, s, { text: "Not covered", citations: [] }]] },
  { type: "definition", term: "Delta", definition: "Land.", citations: c }, { type: "passage_quote", text: "A delta", document_id: 7, page: 3, title: "Rivers", citations: c },
  { type: "book_list", items: [{ document_id: 7, title: "Rivers", authors: [], citations: [] }] }, { type: "steps", items: [s] }, { type: "script", sentences: [s, s], parts: [{ title: "Why", start: 1 }] },
  { type: "diagram", arrows: [{ ...s, source: "A", label: "feeds", target: "B" }] },
  { type: "illustration", label: "Not from your library", yours: ["12 shelves"], assumed: [], sums: [{ text: "Books in all", sum: "12 × 25 = 300" }] },
  { type: "aid", analogy: "Think of two maps.", mnemonic: "Two maps, one way" },
  { type: "marks", question: "Why?", points: [{ ...s, said: "yes" }], mistakes: [], better: s, worked: [], marks: [{ name: "correct", score: 4, reason: "Fine." }], total: 4, most: 4 },
  { type: "brief", mode: "decision", so_what: s, reasons: [s], pick: { option: "Buy", text: "Buy it." }, needs: ["the price"], numbers: [{ text: "40", citations: c, origin: "page" }], settled: true },
  { type: "brief", mode: "case", so_what: s, reasons: [{ ...s, side: "for" }], given: [{ text: "$40,000", origin: "yours" }], say: [s], pick: { option: "Small trial", text: "Try it.", first: "Ask.", measures: ["requests"], stop: "", look: "", opening: "I say so.", closing: "" }, needs: [], numbers: [], settled: true },
  { type: "diagram", own: true, arrows: [{ text: "A gives B.", citations: [], source: "A", label: "gives", target: "B" }] },
  { type: "abstain", reason: "Not here.", library_boundary: "I read 3 passages." }, { type: "markdown", text: "**x**" }];

test("every type of block can be drawn", () => {
  assert.equal(drawable(ALL), ALL);
  for (const b of ALL) assert.ok(drawable([b]), b.type);
});

test("an unknown or broken block sends the whole answer back to text", () => {
  for (const b of [{ type: "pie_chart", text: "x" }, { type: "toString" }, null, "x", { type: "summary", sentences: [] }, { type: "summary", sentences: [{ text: 4 }] }, { type: "definition", term: "x" }, { type: "brief", mode: "memo", reasons: [], needs: [], numbers: [] }, { type: "brief", mode: "case", reasons: [], needs: [], numbers: [], say: ["x"] },
    { type: "compare_table", columns: ["", "A"], rows: [[s]] }, { type: "markdown", text: "x", citations: "no" }].filter((b: any) => b?.text !== "x" || b.type !== "markdown"))
    assert.equal(drawable([...ALL, b]), null, JSON.stringify(b));
  assert.equal(drawable([]), null); assert.equal(drawable(undefined), null); assert.equal(drawable({}), null);
});

const src = (n: number, document_id: number, page: number) => ({ n, document_id, page, title: `Book ${document_id}` });
const FOUND = [src(1, 7, 3), src(2, 8, 10), src(7, 8, 12), src(9, 8, 12)];
const says = (...ns: number[]) => ({ text: "It is so.", citations: ns.map((n) => ({ n, document_id: 0, page: 0 })) });

test("notes are numbered in the order in which they are read, and a page has one", () => {
  const shown: Block[] = [{ type: "summary", sentences: [says(7), says(1, 9)] }, { type: "compare_table", columns: ["", "A"], rows: [[says(), says(2)]] }];
  const { of, list } = notes("", shown, FOUND);
  assert.deepEqual(list.map((s) => s.n), [7, 1, 2]);
  assert.deepEqual([7, 9, 1, 2].map((n) => of.get(n)), [1, 1, 2, 3], "7 and 9 are two passages of one page");
});

test("a number keeps its place while the answer goes on, and one without a source gets no note", () => {
  const first = notes("Deltas grow [7].", null, FOUND), more = notes("Deltas grow [7]. Seas move [2, 5].", null, FOUND);
  assert.equal(first.of.get(7), 1);
  assert.deepEqual([...more.of], [[7, 1], [2, 2]]);
});

test("numbers in code are no notes", () => {
  assert.deepEqual([...notes("Use `a[1]` here [2].\n```py\nx = y[7]\n```", null, FOUND).of], [[2, 1]]);
});

test("a copy has the numbers of the page and lists only what is cited", () => {
  const t = numbered({ answer: "Deltas grow [7][9]. Seas move [1, 7]. Use `a[7]`.", sources: FOUND });
  assert.equal(t.answer, "Deltas grow [1]. Seas move [2, 1]. Use `a[7]`.");
  assert.deepEqual(t.sources.map((s) => [s.n, s.title, s.page]), [[1, "Book 8", 12], [2, "Book 7", 3]]);
});

test("the text of a block in Markdown is read for its notes, and the words of the program are not", () => {
  const shown: Block[] = [{ type: "markdown", text: "- One [2]\n- Two [1]" }, { type: "markdown", text: "See [7]", own: true }];
  assert.deepEqual(notes("", shown, FOUND).list.map((s) => s.n), [2, 1]);
});

test("the notes of a briefing begin with what it means, and the suggestion has none", () => {
  const b: Block = { type: "brief", mode: "decision", so_what: says(2), reasons: [says(1), says(9)], pick: { option: "Buy", text: "Buy it [7]." }, needs: [], numbers: [], settled: true };
  assert.deepEqual(notes("", [b], FOUND).list.map((x) => x.n), [2, 1, 9]);
});

test("what speaks against a decision is read after what speaks for it, and the lines for the meeting come last", () => {
  const b: Block = { type: "brief", mode: "case", reasons: [{ ...says(2), side: "against" }, { ...says(1), side: "for" }], say: [says(9)], needs: [], numbers: [], settled: true };
  assert.deepEqual(sides(b).map((x) => x.length), [1, 1]); assert.deepEqual(notes("", [b], FOUND).list.map((x) => x.n), [1, 2, 9]);
});

test("older answers have questions without labels", () => {
  assert.deepEqual(followUps({ questions: ["Why?"] }), [{ label: "Why?", query: "Why?" }]);
  assert.deepEqual(followUps({ questions: ["Why is it so?"], follow_ups: [{ label: "Why", query: "Why is it so?" }] }), [{ label: "Why", query: "Why is it so?" }]);
  assert.deepEqual(followUps(undefined), []);
});

test("a script says how long it takes, and its notes are read like those of a summary", () => {
  assert.equal(spoken([{ text: "word ".repeat(66) }, { text: "Two words." }]), "68 words, about 30 seconds");
  assert.equal(spoken([{ text: "word ".repeat(270) }]), "270 words, about 2 minutes");
  assert.deepEqual(notes("", [{ type: "script", sentences: [says(2), says(1)] }], FOUND).list.map((x) => x.n), [2, 1]);
  assert.deepEqual(once([says(2, 1), says(1), says(9)]).map((c) => c.n), [2, 1, 9], "under the script each source stands once");
});
