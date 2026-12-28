// The answer on the Ask page. It lives in web/, which has no test runner of its own, and needs no database.
import assert from "node:assert/strict";
import { test } from "node:test";
import { blocks, fileName, inline, toMarkdown, tokens } from "../../web/markdown.ts";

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

test("formulas, and dollars that are not", () => {
  assert.deepEqual(blocks("The loss is [2]:\n$$\nL = \\sum_i x_i\n$$ [3]\nDone."), [{ kind: "text", text: "The loss is [2]:" }, { kind: "math", text: "L = \\sum_i x_i", whole: true }, { kind: "text", text: "[3] Done." }]);
  assert.deepEqual(blocks("\\[ a + b \\]"), [{ kind: "math", text: "a + b", whole: true }]);
  assert.deepEqual(blocks("$$\n\\frac{1"), [{ kind: "math", text: "\\frac{1", whole: false }]);
  const formulas = (s: string) => inline(s).filter((x) => x.kind === "math").map((x) => ("text" in x ? x.text : ""));
  assert.deepEqual(formulas("Both $x[1]$ and \\(y_*\\) and $a*b*c$, $q$."), ["x[1]", "y_*", "a*b*c", "q"]);
  assert.deepEqual(formulas("It costs $5 and $10, or $5-$10, and US$3 $ 4 $."), []);
  assert.deepEqual(blocks("| a | b |\n|---|---|\n| $|x|$ | `a|b` |\n| | 2 |\n|$5|$10|"), [{ kind: "table", head: ["a", "b"], rows: [["$|x|$", "`a|b`"], ["", "2"], ["$5", "$10"]] }]);
  const whole = "So $x$ is \\(y\\)\n\n$$\na = b\n$$\n\n\\[c\\] [1]\n";
  for (let n = 0; n <= whole.length; n++) for (const b of blocks(whole.slice(0, n))) if ("text" in b) inline(b.text);
});

test("the colours of code never change its text", () => {
  const kinds = (code: string, lang: string) => tokens(code, lang).filter((t) => t.kind).map((t) => `${t.kind}:${t.text}`);
  assert.deepEqual(kinds('def f(x):  # "not" a string\n    return "a # b" + 0.5', "python"), ["word:def", 'comment:# "not" a string', "word:return", 'string:"a # b"', "number:0.5"]);
  assert.deepEqual(kinds("SELECT a FROM t -- why\nWHERE b = 'it'", "sql"), ["word:SELECT", "word:FROM", "comment:-- why", "word:WHERE", "string:'it'"]);
  assert.deepEqual(kinds("#include <a>\nint x = 1; // one", "cpp"), ["word:include", "word:int", "number:1", "comment:// one"]);
  assert.deepEqual(tokens("if x", "brainfog"), [{ kind: "", text: "if x" }]);
  for (const [code, lang] of [["s = '''open\n# no", "py"], ['x = "never closed\ny', "js"], ["/* open", "c"], ["`a ${b}` 'c", "ts"]]) assert.equal(tokens(code, lang).map((t) => t.text).join(""), code);
});

test("a conversation as a Markdown file", () => {
  const answer = "It is $x$ [2].\n\n```py\nx = 1\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |";
  const file = toMarkdown([{ question: "What  is\nit?", answer, sources: [{ n: 1, title: "Unused", page: 3 }, { n: 2, title: "A Book", page: 7, cited: true }], checks: { unsupported: [{ text: "1, 2", reason: "not there" }] } }, { question: "And now?", answer: "Nothing.", sources: [] }]);
  assert.equal(file, `# What is it?\n\n${answer}\n\n> **Not backed by the passages cited**\n>\n> - 1, 2: not there\n\n**Sources**\n\n- [2] A Book, page 7\n\n---\n\n# And now?\n\nNothing.\n`);
  const signs = toMarkdown([{ question: "q", answer: "A \\( x \\) and `\\(y\\)`\n\\[\nz\n\\]\n```tex\n\\[ kept \\]\n```\n\\[w\\]", sources: [] }]);
  assert.equal(signs, "# q\n\nA $x$ and `\\(y\\)`\n$$\nz\n$$\n```tex\n\\[ kept \\]\n```\n$$w$$\n");
  assert.equal(fileName("How do C++ & C# differ?"), "how-do-c-c-differ");
  assert.equal(fileName("???"), "answer");
});
