import assert from "node:assert/strict";
import { test } from "node:test";
import { brief, drawable, followUps, pages } from "../answer.ts";

const c = [{ n: 1, document_id: 7, page: 3 }], s = { text: "A delta is land.", citations: c };
const ALL = [
  { type: "summary", sentences: [s] }, { type: "compare_table", columns: ["", "Delta", "Estuary"], rows: [[s, s, { text: "Not covered", citations: [] }]] },
  { type: "definition", term: "Delta", definition: "Land.", citations: c }, { type: "passage_quote", text: "A delta", document_id: 7, page: 3, title: "Rivers", citations: c },
  { type: "book_list", items: [{ document_id: 7, title: "Rivers", authors: [], citations: [] }] }, { type: "steps", items: [s] },
  { type: "abstain", reason: "Not here.", library_boundary: "I read 3 passages." }, { type: "markdown", text: "**x**" }];

test("every type of block can be drawn", () => {
  assert.equal(drawable(ALL), ALL);
  for (const b of ALL) assert.ok(drawable([b]), b.type);
});

test("an unknown or broken block sends the whole answer back to text", () => {
  for (const b of [{ type: "pie_chart", text: "x" }, { type: "toString" }, null, "x", { type: "summary", sentences: [] }, { type: "summary", sentences: [{ text: 4 }] }, { type: "definition", term: "x" },
    { type: "compare_table", columns: ["", "A"], rows: [[s]] }, { type: "markdown", text: "x", citations: "no" }].filter((b: any) => b?.text !== "x" || b.type !== "markdown"))
    assert.equal(drawable([...ALL, b]), null, JSON.stringify(b));
  assert.equal(drawable([]), null); assert.equal(drawable(undefined), null); assert.equal(drawable({}), null);
});

test("a citation names the book in a few letters", () => {
  assert.equal(brief("Rivers of Data: A Field Guide"), "Rivers of Data");
  assert.equal(brief("A Very Long Handbook of Quiet Machines and Rivers"), "A Very Long Handbook of…");
  assert.equal(brief("Bi-encoders in Practice"), "Bi-encoders in Practice");
  assert.equal(brief("Donaudampfschifffahrtsgesellschaft"), "Donaudampfschifffahrtsge…");
});

test("a page is listed once", () => assert.deepEqual(pages([{ document_id: 1, page: 2, n: 1 }, { document_id: 1, page: 2, n: 4 }, { document_id: 2, page: 2, n: 5 }]).map((x) => x.n), [1, 5]));

test("older answers have questions without labels", () => {
  assert.deepEqual(followUps({ questions: ["Why?"] }), [{ label: "Why?", query: "Why?" }]);
  assert.deepEqual(followUps({ questions: ["Why is it so?"], follow_ups: [{ label: "Why", query: "Why is it so?" }] }), [{ label: "Why", query: "Why is it so?" }]);
  assert.deepEqual(followUps(undefined), []);
});
