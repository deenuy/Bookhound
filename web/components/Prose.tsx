"use client";
import { type ReactNode, useEffect, useState } from "react";
import "katex/dist/katex.min.css";
import { blocks, type Inline, inline, LANGUAGES, tokens } from "@/markdown";
import { Icon } from "./Icon";
import look from "./Prose.module.css";

/** Copies text and says so for a moment. */
export function Copy({ text, label = "Copy" }: { text: () => string; label?: string }) {
  const [said, setSaid] = useState("");
  useEffect(() => { if (!said) return; const t = setTimeout(() => setSaid(""), 1600); return () => clearTimeout(t); }, [said]);
  return (
    <button type="button" className={`plain ${look.copy}`} data-click="copy" aria-label={said || label} title={said || label}
      onClick={() => { try { navigator.clipboard.writeText(text()).then(() => setSaid("Copied"), () => setSaid("Could not copy")); } catch { setSaid("Could not copy"); } }}>
      <Icon name={said === "Copied" ? "check" : said ? "alert" : "copy"} /><span className="hidden" role="status">{said}</span>
    </button>
  );
}

let katex: typeof import("katex").default | undefined;

/** A formula, drawn by KaTeX on this page. It is loaded with the first formula. Until then, and when the formula is wrong, its LaTeX is shown.
 *  KaTeX makes the HTML from the parsed formula and is not trusted with links, so text from a book can not put anything else on the page. */
function Formula({ tex, block, whole = true }: { tex: string; block?: boolean; whole?: boolean }) {
  const [, setReady] = useState(!!katex);
  useEffect(() => { if (!katex) import("katex").then((m) => { katex = m.default; setReady(true); }, () => {}); }, []);
  let html = "";
  try { if (katex && whole) html = katex.renderToString(tex, { displayMode: block, trust: false, strict: "ignore", maxSize: 20, maxExpand: 500 }); } catch { /* not LaTeX after all */ }
  if (!html) return <code>{tex}</code>;
  return <span role="math" aria-label={tex} dangerouslySetInnerHTML={{ __html: html }} />;
}

const plain = (text: string) => inline(text).map((x) => (x.kind === "cite" ? "" : x.kind === "math" ? `$${x.text}$` : x.text)).join("").replace(/\s+([.,;:])/g, "$1").trim();

type Draw = (n: number, key: string, before?: number) => ReactNode;

/** Bold, code, formulas and citations inside one line. */
export function Line({ text, cite }: { text: string; cite?: Draw }) {
  let before: number | undefined;
  const show = (x: Inline, i: number): ReactNode => {
    if (x.kind === "cite") return x.refs.map((n, k) => { const last = before; before = n; return cite ? cite(n, `${i}-${k}`, last) : `[${n}]`; });
    if (x.text.trim()) before = undefined;
    if (x.kind === "math") return <Formula key={i} tex={x.text} />;
    if (x.kind === "code") return <code key={i}>{x.text}</code>;
    if (x.kind === "bold") return <strong key={i}>{inline(x.text).map(show)}</strong>;
    return x.kind === "italic" ? <em key={i}>{x.text}</em> : x.text;
  };
  return <>{inline(text).map(show)}</>;
}

/** An answer with its headings, lists, tables and code. `cite` draws the source of a statement. `before` is the number of a citation that stands right before it. */
export function Prose({ text, cite, small }: { text: string; cite: Draw; small?: boolean }) {
  const line = (t: string) => <Line text={t} cite={cite} />;
  return (
    <div className={small ? `${look.prose} ${look.small}` : look.prose}>
      {blocks(text).map((b, i) => {
        if (b.kind === "heading") return b.level < 3 ? <h3 key={i}>{line(b.text)}</h3> : <h4 key={i}>{line(b.text)}</h4>;
        if (b.kind === "code") return (
          <figure key={i} className={look.code}>
            <figcaption><Icon name="braces" />{LANGUAGES[b.lang.toLowerCase()] ?? (b.lang || "Code")}<Copy text={() => b.text} label="Copy code" /></figcaption>
            <pre tabIndex={0}><code>{tokens(b.text, b.lang).map((t, n) => (t.kind ? <span key={n} className={look[t.kind]}>{t.text}</span> : t.text))}</code></pre>
          </figure>);
        if (b.kind === "math") return <figure key={i} className={look.formula}><div tabIndex={0}><Formula tex={b.text} block whole={b.whole} /></div>{b.whole && <Copy text={() => b.text} label="Copy as LaTeX" />}</figure>;
        if (b.kind === "table") return (
          <figure key={i} className={look.table}>
            <Copy text={() => [b.head, ...b.rows].map((r) => r.map(plain).join("\t")).join("\n")} label="Copy table" />
            <div tabIndex={0}><table><thead><tr>{b.head.map((c, n) => <th key={n} scope="col">{line(c)}</th>)}</tr></thead>
              <tbody>{b.rows.map((r, n) => <tr key={n}>{r.map((c, k) => <td key={k}>{line(c)}</td>)}</tr>)}</tbody></table></div>
          </figure>);
        if (b.kind === "list") {
          const items = b.items.map((x, n) => <li key={n} data-depth={x.depth || undefined}>{line(x.text)}</li>);
          return b.ordered ? <ol key={i} start={b.start}>{items}</ol> : <ul key={i}>{items}</ul>;
        }
        return <p key={i}>{line(b.text)}</p>;
      })}
    </div>
  );
}
