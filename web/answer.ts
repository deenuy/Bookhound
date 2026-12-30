// An answer in typed blocks, as the answer service sends it. It says what each part is, and Blocks.tsx decides how that looks.
export type Ref = { n: number; document_id: number; page: number; passage?: string; quote?: string };
export type Said = { text: string; citations: Ref[] };
export type Block =
  | { type: "summary"; sentences: Said[]; own?: boolean }
  | { type: "compare_table"; columns: string[]; rows: Said[][] }
  | { type: "definition"; term: string; definition: string; citations: Ref[] }
  | { type: "passage_quote"; text: string; document_id: number; page: number; title: string; citations: Ref[] }
  | { type: "book_list"; items: { document_id: number; title: string; authors: string[]; year?: number | null; citations: Ref[] }[] }
  | { type: "steps"; items: Said[] }
  | { type: "script"; sentences: Said[]; /** The parts of a long one. `start` is the place of its first sentence */ parts?: { title: string; start: number }[] }
  | { type: "diagram"; /** Drawn from what is suggested, so it is no statement of a page */ own?: boolean; arrows: (Said & { source: string; label: string; target: string })[] }
  | { /** A picture and a phrase to remember. No page says it, so it has no note */ type: "aid"; analogy?: string; mnemonic?: string }
  | { /** An example with the numbers of the reader. Code did the sums, and no page says it */ type: "illustration"; label: string; yours: string[]; assumed: string[]; sums: { text: string; sum: string }[] }
  | { type: "marks"; question: string; points: (Said & { said: "yes" | "partly" | "no" | "opposite" })[]; mistakes: (Said & { said: string })[]; /** Sentences of the reply that allow no exception, which no page backs */ doubts?: string[]; better?: Said | null; worked: (Said & { here?: string })[]; result?: string;
      marks: { name: string; score?: number | null; reason: string }[]; total?: number | null; most?: number | null; next?: string | null }
  | { type: "brief"; mode: "decision" | "case" | "explain" | "risk"; so_what?: Said | null; reasons: (Said & { side?: "for" | "against" | "" })[]; /** What the reader has, and what code worked out from it */ given?: { text: string; origin: "yours" | "derived" }[]; /** Lines for the meeting */ say?: Said[]; /** A judgement and no statement of a page. It is shown only when `settled`, which says that the reasons were checked */ pick?: { option: string; text: string; first?: string; measures?: string[]; stop?: string; look?: string; opening?: string; closing?: string } | null; /** Why nothing is suggested */ open?: string; needs: string[]; numbers: (Said & { origin: "page" | "yours" })[]; settled?: boolean }
  | { type: "abstain"; reason: string; library_boundary: string }
  | { type: "markdown"; text: string; citations?: Ref[]; own?: boolean };
export type FollowUp = { label: string; query: string };

const text = (x: any) => typeof x === "string", refs = (x: any) => x === undefined || (Array.isArray(x) && x.every((r) => Number.isInteger(r?.n)));
const texts = (xs: any) => xs === undefined || (Array.isArray(xs) && xs.every(text));
const said = (x: any) => text(x?.text) && refs(x.citations), all = (xs: any, ok: (x: any) => boolean) => Array.isArray(xs) && xs.length > 0 && xs.every(ok);
const CHECKS: Record<Block["type"], (b: any) => boolean> = {
  summary: (b) => all(b.sentences, said),
  compare_table: (b) => all(b.columns, text) && all(b.rows, (r) => all(r, said) && r.length === b.columns.length),
  definition: (b) => text(b.term) && text(b.definition) && refs(b.citations),
  passage_quote: (b) => text(b.text) && text(b.title) && refs(b.citations),
  book_list: (b) => all(b.items, (i) => Number.isInteger(i?.document_id) && text(i.title) && Array.isArray(i.authors) && refs(i.citations)),
  steps: (b) => all(b.items, said),
  script: (b) => all(b.sentences, said) && (b.parts === undefined || (Array.isArray(b.parts) && b.parts.every((p: any) => text(p?.title) && Number.isInteger(p.start)))),
  diagram: (b) => all(b.arrows, (a) => said(a) && text(a.source) && text(a.label) && text(a.target)),
  aid: (b) => [b.analogy, b.mnemonic].some((x) => text(x) && x) && [b.analogy, b.mnemonic].every((x) => x == null || text(x)),
  illustration: (b) => text(b.label) && all(b.yours, text) && Array.isArray(b.assumed) && b.assumed.every(text) && all(b.sums, (x) => text(x?.text) && text(x.sum)),
  marks: (b) => text(b.question) && [b.points, b.mistakes, b.worked].every((xs) => Array.isArray(xs) && xs.every(said)) && texts(b.doubts) && (b.better == null || said(b.better)) && Array.isArray(b.marks) && b.marks.every((m: any) => text(m?.name) && text(m.reason)),
  brief: (b) => ["decision", "case", "explain", "risk"].includes(b.mode) && (b.so_what == null || said(b.so_what)) && (b.pick == null || (text(b.pick.text) && texts(b.pick.measures))) && texts(b.given?.map?.((g: any) => g?.text)) && (b.say === undefined || (Array.isArray(b.say) && b.say.every(said))) && Array.isArray(b.reasons) && b.reasons.every(said) && Array.isArray(b.needs) && b.needs.every(text) && Array.isArray(b.numbers) && b.numbers.every(said),
  abstain: (b) => text(b.reason) && text(b.library_boundary),
  markdown: (b) => text(b.text),
};

/** The blocks, when this page knows how to draw every one of them. Otherwise null, and then the same answer is shown as text, so that nothing is lost. */
export function drawable(blocks: unknown): Block[] | null {
  return Array.isArray(blocks) && blocks.length > 0 && blocks.every((b) => Object.hasOwn(CHECKS, b?.type) && CHECKS[b.type as Block["type"]](b)) ? blocks : null;
}

type Page = { n: number; page: number; document_id?: number; title?: string };
const CODE = /(```[\s\S]*?(?:```|$)|`[^`]*`)/, MARK = /\[(\d+(?:\s*,\s*\d+)*)\]/g;
const inText = (t: string) => t.split(CODE).flatMap((x, i) => (i % 2 ? [] : [...x.matchAll(MARK)].flatMap((m) => m[1].split(",").map(Number))));

/** The statements in the marks of a reply, in the order in which the page shows them: right, missing, to correct, to say next time, worked answer. */
export const inMarks = (b: Extract<Block, { type: "marks" }>): Said[][] => [b.points.filter((p) => p.said === "yes"), b.points.filter((p) => p.said === "no" || p.said === "partly"), [...b.points.filter((p) => p.said === "opposite"), ...b.mistakes], b.better ? [b.better] : [], b.worked];

/** The reasons of a briefing in the order in which the page shows them: first those that speak for it. A cost is no reason to do something. */
export const sides = (b: Extract<Block, { type: "brief" }>) => [b.reasons.filter((r) => r.side !== "against"), b.reasons.filter((r) => r.side === "against")];

/** The passages that are cited, in the order in which they are read. */
function read(answer: string, shown: Block[] | null): number[] {
  const of = (xs?: { citations?: Ref[] }[]) => (xs ?? []).flatMap((x) => (x.citations ?? []).map((c) => c.n));
  return shown?.flatMap((b) => (b.type === "summary" || b.type === "script" ? of(b.sentences) : b.type === "compare_table" ? of(b.rows.flat()) : b.type === "steps" || b.type === "book_list" ? of(b.items) : b.type === "diagram" ? of(b.arrows)
    : b.type === "brief" ? of([...(b.so_what ? [b.so_what] : []), ...sides(b).flat(), ...(b.say ?? [])]) : b.type === "marks" ? of(inMarks(b).flat()) : b.type === "markdown" ? (b.own ? [] : inText(b.text)) : b.type === "abstain" || b.type === "aid" || b.type === "illustration" ? [] : of([b]))) ?? inText(answer);
}

/** The notes of an answer: 1 is the page that is cited first. A page has one note, also when several of its passages are cited.
 *  `of` gives the note of a passage. The numbers of the passages themselves say in what order search found them, which means nothing to a reader. */
export function notes<S extends Page>(answer: string, shown: Block[] | null, sources: S[]) {
  const of = new Map<number, number>(), list: S[] = [], known = new Map<string, number>();
  for (const n of read(answer, shown)) {
    const s = of.has(n) ? undefined : sources.find((x) => x.n === n);
    if (!s) continue;
    const key = `${s.document_id ?? s.title}:${s.page}`;
    if (!known.has(key)) known.set(key, list.push(s));
    of.set(n, known.get(key)!);
  }
  return { of, list };
}

/** The same answer with the numbers of its notes, for a copy or a file, so that they say what the page says. */
export function numbered<T extends { answer: string; blocks?: unknown; sources: Page[] }>(t: T): T {
  const { of, list } = notes(t.answer, drawable(t.blocks), t.sources);
  const answer = t.answer.split(CODE).map((x, i) => (i % 2 ? x : x.replace(MARK, (_, ns: string) => `[${[...new Set(ns.split(",").map((n) => of.get(Number(n)) ?? Number(n)))].join(", ")}]`).replace(/(\[\d+\])(?:\s*\1)+/g, "$1"))).join("");
  return { ...t, answer, sources: list.map((s, i) => ({ ...s, n: i + 1, cited: true })) };
}

/** Every passage behind some statements, each one time and in the order in which they are read. */
export const once = (xs: Said[]): Ref[] => [...new Map(xs.flatMap((s) => s.citations ?? []).map((c) => [c.n, c] as const)).values()];

/** The questions to ask next. An answer from before there were labels has the questions alone. */
export const followUps = (step?: { follow_ups?: FollowUp[]; questions?: string[] }): FollowUp[] => step?.follow_ups ?? step?.questions?.map((q) => ({ label: q, query: q })) ?? [];

const PACE = 135; // words a minute, a calm speaking voice. The same as in ai/bookhound/agent/coach.py

/** How long a script takes to say, as "68 words, about 30 seconds". */
export function spoken(sentences: { text: string }[]) {
  const words = sentences.reduce((n, s) => n + (s.text.match(/[\p{L}\p{N}]+(?:[-'’.][\p{L}\p{N}]+)*/gu)?.length ?? 0), 0), seconds = Math.max(5, Math.round((words * 60) / PACE / 5) * 5);
  return `${words} ${words === 1 ? "word" : "words"}, about ${seconds < 90 ? `${seconds} seconds` : `${Math.round(seconds / 30) / 2} minutes`}`;
}
