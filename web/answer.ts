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
  | { type: "abstain"; reason: string; library_boundary: string }
  | { type: "markdown"; text: string; citations?: Ref[]; own?: boolean };
export type FollowUp = { label: string; query: string };

const text = (x: any) => typeof x === "string", refs = (x: any) => x === undefined || (Array.isArray(x) && x.every((r) => Number.isInteger(r?.n)));
const said = (x: any) => text(x?.text) && refs(x.citations), all = (xs: any, ok: (x: any) => boolean) => Array.isArray(xs) && xs.length > 0 && xs.every(ok);
const CHECKS: Record<Block["type"], (b: any) => boolean> = {
  summary: (b) => all(b.sentences, said),
  compare_table: (b) => all(b.columns, text) && all(b.rows, (r) => all(r, said) && r.length === b.columns.length),
  definition: (b) => text(b.term) && text(b.definition) && refs(b.citations),
  passage_quote: (b) => text(b.text) && text(b.title) && refs(b.citations),
  book_list: (b) => all(b.items, (i) => Number.isInteger(i?.document_id) && text(i.title) && Array.isArray(i.authors) && refs(i.citations)),
  steps: (b) => all(b.items, said),
  abstain: (b) => text(b.reason) && text(b.library_boundary),
  markdown: (b) => text(b.text),
};

/** The blocks, when this page knows how to draw every one of them. Otherwise null, and then the same answer is shown as text, so that nothing is lost. */
export function drawable(blocks: unknown): Block[] | null {
  return Array.isArray(blocks) && blocks.length > 0 && blocks.every((b) => Object.hasOwn(CHECKS, b?.type) && CHECKS[b.type as Block["type"]](b)) ? blocks : null;
}

/** The title on a citation: without its subtitle, and cut at a word. */
export function brief(title: string, most = 24) {
  const t = title.split(/:|\s[\u2013-]\s/)[0].trim() || title;
  if (t.length <= most) return t;
  const cut = t.slice(0, most), at = cut.lastIndexOf(" ");
  return `${at > most / 2 ? cut.slice(0, at) : cut.trimEnd()}…`;
}

/** Each page once, also when several passages of it are cited. */
export function pages<S extends { document_id: number; page: number }>(sources: S[]): S[] {
  const seen = new Set<string>();
  return sources.filter((s) => { const k = `${s.document_id}:${s.page}`; return !seen.has(k) && !!seen.add(k); });
}

/** The questions to ask next. An answer from before there were labels has the questions alone. */
export const followUps = (step?: { follow_ups?: FollowUp[]; questions?: string[] }): FollowUp[] => step?.follow_ups ?? step?.questions?.map((q) => ({ label: q, query: q })) ?? [];
