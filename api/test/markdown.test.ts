// The answer on the Ask page. It lives in web/, which has no test runner of its own, and needs no database.
import assert from "node:assert/strict";
import { test } from "node:test";
import { blocks, inline } from "../../web/markdown.ts";

test("an answer with every kind of layout", () => {
  const b = blocks("A race needs **two** threads [1].\nIt is a bug.\n\n## How to find one\n1. Compile with it [2]\n   and link it\n2. Run it\n   - read the report\n\n| Tool | Cost |\n|---|---:|\n| TSan | slow [3] |\n| Helgrind |\n\n```cpp\nint a[2];\n\n// | not | a table |\n```\nDone.");
  assert.deepEqual(b.map((x) => x.kind), ["text", "heading", "list", "table", "code", "text"]);
  assert.deepEqual(b[0], { kind: "text", text: "A race needs **two** threads [1]. It is a bug." });
  assert.deepEqual(b[2], { kind: "list", ordered: true, start: 1, items: [{ text: "Compile with it [2] and link it", depth: 0 }, { text: "Run it", depth: 0 }, { text: "read the report", depth: 1 }] });
  assert.deepEqual(b[3], { kind: "table", head: ["Tool", "Cost"], rows: [["TSan", "slow [3]"], ["Helgrind", ""]] });
  assert.deepEqual(b[4], { kind: "code", lang: "cpp", text: "int a[2];\n\n// | not | a table |" });
});

test("half an answer never fails, whatever it stops in", () => {
  const whole = "Text **bold [1\n\n1. one\n\n2. two [2]\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```py\nx = [0]\n```\n";
  for (let n = 0; n <= whole.length; n++) for (const b of blocks(whole.slice(0, n))) if ("text" in b) inline(b.text);
  assert.deepEqual(blocks("```py\nx = 1"), [{ kind: "code", lang: "py", text: "x = 1" }]);
  assert.equal(blocks("1. one\n\n2. two").length, 1); // a blank line between items does not start a new list
});

test("citations, code and what a book may not do", () => {
  assert.deepEqual(inline("Use `a[0]` here [2][3, 4]."), [{ kind: "text", text: "Use " }, { kind: "code", text: "a[0]" }, { kind: "text", text: " here " }, { kind: "cite", refs: [2] }, { kind: "cite", refs: [3, 4] }, { kind: "text", text: "." }]);
  assert.deepEqual(inline("[press](https://example.org) <b>x</b> 2 * 3 * 4"), [{ kind: "text", text: "[press](https://example.org) <b>x</b> 2 * 3 * 4" }]);
});
