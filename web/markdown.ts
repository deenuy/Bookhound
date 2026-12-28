// Reads the small part of Markdown that an answer uses. It makes data, never HTML, so text from a book can not put anything else on the page.
// A link or an image stays plain text on purpose: an address in an answer would come from a document, and nobody has checked it.
export type Block =
  | { kind: "heading"; level: number; text: string }
  | { kind: "text"; text: string }
  | { kind: "list"; ordered: boolean; start: number; items: { text: string; depth: number }[] }
  | { kind: "table"; head: string[]; rows: string[][] }
  | { kind: "code"; lang: string; text: string };
export type Inline = { kind: "text" | "bold" | "italic" | "code"; text: string } | { kind: "cite"; refs: number[] };

const FENCE = /^\s*```\s*([\w+#.-]*)/, HEADING = /^\s*(#{1,6})\s+(.*?)\s*#*\s*$/, ITEM = /^(\s*)(?:([-*+])|(\d+)[.)])\s+(.*)$/, RULE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
const cells = (line: string) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

/** Works on half an answer too, because the page shows it while it is written. */
export function blocks(answer: string): Block[] {
  const lines = answer.split("\n"), out: Block[] = [];
  let i = 0;
  const starts = (n: number) => FENCE.test(lines[n]) || HEADING.test(lines[n]) || ITEM.test(lines[n]) || (lines[n].includes("|") && RULE.test(lines[n + 1] ?? "") && (lines[n + 1] ?? "").includes("-"));
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const fence = FENCE.exec(line), heading = HEADING.exec(line);
    if (fence) {
      const code: string[] = [];
      for (i++; i < lines.length && !/^\s*```\s*$/.test(lines[i]); i++) code.push(lines[i]);
      i++;
      out.push({ kind: "code", lang: fence[1], text: code.join("\n") });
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

/** Bold, italic, code and citations inside one line. Code comes first, so `a[0]` is not taken for a citation. */
export function inline(text: string): Inline[] {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\[\d+(?:\s*,\s*\d+)*\])/).filter(Boolean).map((x): Inline => {
    if (/^`[^`]+`$/.test(x)) return { kind: "code", text: x.slice(1, -1) };
    if (/^\*\*[^*]+\*\*$/.test(x)) return { kind: "bold", text: x.slice(2, -2) };
    if (/^\*[^*\s][^*]*\*$/.test(x)) return { kind: "italic", text: x.slice(1, -1) };
    if (/^\[[\d,\s]+\]$/.test(x)) return { kind: "cite", refs: x.match(/\d+/g)!.map(Number) };
    return { kind: "text", text: x };
  });
}

export const LANGUAGES: Record<string, string> = { cpp: "C++", "c++": "C++", c: "C", cs: "C#", "c#": "C#", csharp: "C#", py: "Python", python: "Python", js: "JavaScript", javascript: "JavaScript", ts: "TypeScript", typescript: "TypeScript",
  sh: "Shell", bash: "Shell", shell: "Shell", sql: "SQL", java: "Java", go: "Go", rust: "Rust", json: "JSON", yaml: "YAML", html: "HTML", css: "CSS" };
