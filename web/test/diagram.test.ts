// What our own code writes for Mermaid, and that a drawing holds nothing but shapes and words. Mermaid runs here without a browser.
import assert from "node:assert/strict";
import { test } from "node:test";
import { type Arrow, type Colours, draw, mermaidText, onlyShapes } from "../diagram.ts";

const a = (source: string, label: string, target: string): Arrow => ({ source, label, target });
const flow = [a("Keyword search", "gives ranks to", "Fusion"), a("Vector search", "gives ranks to", "Fusion"), a("Fusion", "sends its list to", "Reranker")];
const light: Colours = { dark: false, font: "sans-serif", part: "rgb(243, 246, 252)", edge: "rgb(128, 134, 139)", ink: "rgb(0, 0, 0)", line: "rgb(68, 71, 70)", page: "rgb(248, 249, 250)" };

test("arrows become Mermaid text with quoted words", () => {
  assert.equal(mermaidText(flow), `flowchart LR
  n0["Keyword search"]
  n1["Fusion"]
  n2["Vector search"]
  n3["Reranker"]
  n0 -->|"gives ranks to"| n1
  n2 -->|"gives ranks to"| n1
  n1 -->|"sends its list to"| n3`);
  assert.ok(mermaidText([...flow, a("Reranker", "feeds", "Page")]).startsWith("flowchart TB"));
});

const nasty = [a("end", "click", "subgraph"), a('A"]; click A "https://example.org"', "<script>x</script>", "`**B**`"), a("graph %%{init: {}}%%", "style n0 fill:#f00", "#quot;"), a("Über größe", "speist", "検索")];

test("words that mean something to Mermaid stay words", async () => {
  const { default: mermaid } = await import("@mermaid-js/mermaid-base"), { flowchart } = await import("@mermaid-js/diagram-flowchart");
  await mermaid.registerPlugins([flowchart]);
  for (const arrows of [flow, nasty, nasty.slice(0, 1)]) await mermaid.parse(mermaidText(arrows));
});

test("a drawing has its words, in light and dark, and only shapes", async () => {
  for (const c of [light, { ...light, dark: true, page: "rgb(19, 19, 20)", ink: "rgb(232, 234, 237)" }]) {
    const svg = await draw("d1", flow, c);
    assert.ok(svg, "it was drawn and passed the check");
    for (const word of ["Keyword", "Fusion", "Reranker"]) assert.ok(svg.includes(word), word);
    assert.doesNotMatch(svg, /<script|<image|<a[\s>]|foreignObject|@import|example\.com/i);
  }
});

test("a drawing with anything else in it is refused", () => {
  const svg = (x: string) => `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">${x}</svg>`;
  for (const good of ["<path d='M0 0'/>", `<path marker-end="url(#arrow)"/>`, `<use href="#a"/>`, "<style>#d1{fill:red}</style>"]) assert.ok(onlyShapes(svg(good)), good);
  for (const bad of ["<script>1</script>", `<image href="x.png"/>`, `<a href="#x">x</a>`, `<g onclick="x()"/>`, "<foreignObject/>", `<style>@import "x.css"</style>`, `<style>a{fill:url(x.svg)}</style>`, `<style>a{fill:url("x.svg")}</style>`,
    `<use href="other.svg#a"/>`, `<text>https://example.com</text>`, `<path style="fill:url(//x)"/>`]) assert.ok(!onlyShapes(svg(bad)), bad);
  assert.ok(!onlyShapes("<div><svg></svg></div>"));
});
