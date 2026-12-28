// Reads the small part of Markdown that an answer uses. It makes data, never HTML, so text from a book can not put anything else on the page.
// A link or an image stays plain text on purpose: an address in an answer would come from a document, and nobody has checked it.
export type Block =
  | { kind: "heading"; level: number; text: string }
  | { kind: "text"; text: string }
  | { kind: "list"; ordered: boolean; start: number; items: { text: string; depth: number }[] }
  | { kind: "table"; head: string[]; rows: string[][] }
  | { kind: "code"; lang: string; text: string }
  | { kind: "math"; text: string; whole: boolean };
export type Inline = { kind: "text" | "bold" | "italic" | "code" | "math"; text: string } | { kind: "cite"; refs: number[] };

const FENCE = /^\s*```\s*([\w+#.-]*)/, HEADING = /^\s*(#{1,6})\s+(.*?)\s*#*\s*$/, ITEM = /^(\s*)(?:([-*+])|(\d+)[.)])\s+(.*)$/, RULE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
const MATH = /^\s*(\$\$|\\\[)/;
/** A bar inside a formula or code does not end a cell. */
const cells = (line: string) => line.trim().replace(/`[^`]*`|\$(?=\S)[^$]*(?<=\S)\$(?!\d)|\\\|/g, (x) => (x === "\\|" ? "\0" : x.replaceAll("|", "\0")))
  .replace(/^\||\|$/g, "").split("|").map((c) => c.trim().replaceAll("\0", "|"));

/** Works on half an answer too, because the page shows it while it is written. */
export function blocks(answer: string): Block[] {
  const lines = answer.split("\n"), out: Block[] = [];
  let i = 0;
  const starts = (n: number) => FENCE.test(lines[n]) || MATH.test(lines[n]) || HEADING.test(lines[n]) || ITEM.test(lines[n]) || (lines[n].includes("|") && RULE.test(lines[n + 1] ?? "") && (lines[n + 1] ?? "").includes("-"));
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const fence = FENCE.exec(line), heading = HEADING.exec(line);
    if (fence) {
      const code: string[] = [];
      for (i++; i < lines.length && !/^\s*```\s*$/.test(lines[i]); i++) code.push(lines[i]);
      i++;
      out.push({ kind: "code", lang: fence[1], text: code.join("\n") });
    } else if (MATH.test(line)) {
      // Until its end has been written, half a formula is shown as it is typed. What follows the end, often a citation, is ordinary text.
      const end = MATH.exec(line)![1] === "$$" ? "$$" : "\\]", tex: string[] = [];
      let rest = line.replace(MATH, ""), at = rest.indexOf(end);
      while (at < 0 && i + 1 < lines.length) { tex.push(rest); rest = lines[++i]; at = rest.indexOf(end); }
      tex.push(at < 0 ? rest : rest.slice(0, at));
      out.push({ kind: "math", text: tex.join("\n").trim(), whole: at >= 0 });
      if (at >= 0 && rest.slice(at + 2).trim()) lines[i] = rest.slice(at + 2).trim(); else i++;
    } else if (heading) {
      out.push({ kind: "heading", level: heading[1].length, text: heading[2] }); i++;
    } else if (ITEM.test(line)) {
      const first = ITEM.exec(line)!, items: { text: string; depth: number }[] = [];
      for (; i < lines.length; i++) {
        const m = ITEM.exec(lines[i]);
        const inside = (m?.[1].length ?? 0) - first[1].length;
        if (m) items.push({ text: m[4], depth: inside < 2 ? 0 : inside < 6 ? 1 : 2 });
        else if (!lines[i].trim() ? !ITEM.test(lines[i + 1] ?? "") : starts(i) || !/^\s/.test(lines[i])) break;
        else if (lines[i].trim()) items[items.length - 1].text += ` ${lines[i].trim()}`;
      }
      out.push({ kind: "list", ordered: !!first[3], start: Number(first[3] ?? 1), items });
    } else if (line.includes("|") && starts(i)) {
      const head = cells(line), rows: string[][] = [];
      for (i += 2; i < lines.length && lines[i].includes("|"); i++) { const row = cells(lines[i]); rows.push(head.map((_, n) => row[n] ?? "")); }
      out.push({ kind: "table", head, rows });
    } else {
      const text = [line.trim()];
      for (i++; i < lines.length && lines[i].trim() && !starts(i); i++) text.push(lines[i].trim());
      out.push({ kind: "text", text: text.join(" ") });
    }
  }
  return out;
}

/** Bold, italic, code, formulas and citations inside one line. Code and formulas come first, so `a[0]` is not taken for a citation.
 *  A dollar sign opens a formula only when no space follows it, and closes one only after no space and before no digit, so "$5 and $10" are prices. */
export function inline(text: string): Inline[] {
  return text.split(/(`[^`]+`|\$\$[^$]+\$\$|\\\(.+?\\\)|(?<![\\$\w])\$(?=[^\s$])(?:\\.|[^$\\])*?(?<=[^\s\\])\$(?!\d)|\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\[\d+(?:\s*,\s*\d+)*\])/).filter(Boolean).map((x): Inline => {
    if (/^`[^`]+`$/.test(x)) return { kind: "code", text: x.slice(1, -1) };
    if (/^(\$\$[^$]+\$\$|\\\(.+\\\))$/s.test(x)) return { kind: "math", text: x.slice(2, -2) };
    if (/^\$.+\$$/s.test(x)) return { kind: "math", text: x.slice(1, -1) };
    if (/^\*\*[^*]+\*\*$/.test(x)) return { kind: "bold", text: x.slice(2, -2) };
    if (/^\*[^*\s][^*]*\*$/.test(x)) return { kind: "italic", text: x.slice(1, -1) };
    if (/^\[[\d,\s]+\]$/.test(x)) return { kind: "cite", refs: x.match(/\d+/g)!.map(Number) };
    return { kind: "text", text: x.replace(/\\\$/g, "$") };
  });
}

export const LANGUAGES: Record<string, string> = { cpp: "C++", "c++": "C++", c: "C", cs: "C#", "c#": "C#", csharp: "C#", py: "Python", python: "Python", js: "JavaScript", javascript: "JavaScript", ts: "TypeScript", typescript: "TypeScript",
  sh: "Shell", bash: "Shell", shell: "Shell", sql: "SQL", java: "Java", go: "Go", rust: "Rust", json: "JSON", yaml: "YAML", html: "HTML", css: "CSS" };

export type Token = { kind: "" | "comment" | "string" | "number" | "word"; text: string };
const WORDS = new Set(("abstract and as assert async await begin bool boolean break case catch char class const constexpr continue create def default delete do double elif else end enum except export extends extern false False final finally float fn for from func function " +
  "group by if impl implements import in include inline insert int interface into is join lambda let limit long match mod mut namespace new nil None not null of on operator or order override package pass private protected public pub raise return select self static struct " +
  "super switch table template then this throw trait true True try type typedef typename union unsigned update use using values var virtual void where while with yield").split(" "));
const COMMENT: Record<string, string> = { Python: "#.*", Shell: "(?<!\\S)#.*", YAML: "(?<!\\S)#.*", SQL: "--.*|/\\*[\\s\\S]*?(?:\\*/|$)", HTML: "<!--[\\s\\S]*?(?:-->|$)", CSS: "/\\*[\\s\\S]*?(?:\\*/|$)", JSON: "(?!)" };

/** Splits code for its colours. Only comments, strings, numbers and common words, the same for every language, so a language nobody thought of looks right too. */
export function tokens(code: string, lang: string): Token[] {
  const name = LANGUAGES[lang.toLowerCase()];
  if (!name) return [{ kind: "", text: code }];
  const parts = new RegExp(`(${COMMENT[name] ?? "//.*|/\\*[\\s\\S]*?(?:\\*/|$)"})|("""[\\s\\S]*?(?:"""|$)|\'\'\'[\\s\\S]*?(?:\'\'\'|$)|"(?:\\\\.|[^"\\\\\\n])*"|\'(?:\\\\.|[^\'\\\\\\n])*\'|\`(?:\\\\.|[^\`\\\\])*\`)|\\b(\\d[\\w.]*)|([A-Za-z_]\\w*)`, "g");
  const out: Token[] = [];
  const add = (kind: Token["kind"], text: string) => { const last = out.at(-1); if (last?.kind === kind) last.text += text; else if (text) out.push({ kind, text }); };
  let at = 0;
  for (const m of code.matchAll(parts)) {
    add("", code.slice(at, m.index));
    add(m[1] ? "comment" : m[2] ? "string" : m[3] ? "number" : WORDS.has(name === "SQL" ? m[4].toLowerCase() : m[4]) ? "word" : "", m[0]);
    at = m.index + m[0].length;
  }
  add("", code.slice(at));
  return out;
}

type Saved = { question: string; answer: string; sources: { n: number; title: string; page: number; cited?: boolean }[]; checks?: { unsupported: { text: string; reason: string }[] } };

/** Puts formulas between dollar signs, which more programs read than the form with brackets. Code is left alone. */
function dollars(answer: string) {
  let code = false;
  return answer.split("\n").map((line) => {
    if (FENCE.test(line)) code = !code;
    return code ? line : line.split(/(`[^`]+`)/).map((x, i) => (i % 2 ? x : x.replace(/\\\((.+?)\\\)/g, (_, tex) => `$${tex.trim()}$`).replace(/\\[[\]]/g, () => "$$"))).join("");
  }).join("\n");
}

/** A conversation as a Markdown file. An answer goes in as it was written, so its tables, code and formulas stay what they are. */
export const toMarkdown = (turns: Saved[]) => turns.map((t) => {
  const cited = t.sources.filter((s) => s.cited), doubt = t.checks?.unsupported ?? [];
  return [`# ${t.question.replace(/\s+/g, " ")}`, dollars(t.answer.trim()),
    doubt.length && `> **Not backed by the passages cited**\n${doubt.map((u) => `>\n> - ${u.text.replace(/\s+/g, " ")}: ${u.reason}`).join("\n")}`,
    cited.length && `**Sources**\n\n${cited.map((s) => `- [${s.n}] ${s.title}, page ${s.page}`).join("\n")}`].filter(Boolean).join("\n\n");
}).join("\n\n---\n\n") + "\n";

/** A file name that every system accepts, made from the first question. */
export const fileName = (question: string) => question.normalize("NFKD").replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "").slice(0, 60).replace(/-$/, "").toLowerCase() || "answer";
