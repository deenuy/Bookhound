export type Doc = {
  id: number; title: string; doc_type: string; authors: string[]; year: number | null; topics: string[]; summary: string | null;
  page_count: number; collection: string; stage: string; reason?: string; match?: "name" | "summary" | "subject"; last_page?: number | null; mark?: "want" | "finished" | null;
};
export type Passage = {
  id: number; document_id: number; title: string; doc_type: string; page: number; section: string; text: string;
  why: { keyword_rank?: number; meaning_rank?: number; words: string[] };
};
import type { Block, FollowUp } from "./answer";
import type { Exercise, Interview } from "./coach";

export type Source = { n: number; document_id: number; title: string; doc_type: string; page: number; section: string; text: string; cited?: boolean };
export type Step = { name: string; text: string; tool?: string; query?: string; found?: number; ms: number; parts?: string[]; books?: { id: number; title: string }[]; questions?: string[]; follow_ups?: FollowUp[]; choices?: Choice[]; exercise?: Exercise; interview?: Interview[]; read?: "question" | "explanation"; reply_to?: string };
/** An author the question may have meant. Choosing one asks `question`, which has the name in full. */
export type Choice = { name: string; question: string; books: { id: number; title: string }[]; count: number };
export type Run = { id: string; question: string; answer: string; /* null in a saved conversation while it is not finished */ /** The same answer in typed parts. Missing for answers from before there were blocks. */ answer_blocks?: Block[] | null; sources: Source[]; steps: Step[]; checks: Checks; latency_ms: number; /** Who answered, such as the interview coach. Null for Ask Bookhound itself */ persona?: string | null };
export type Checks = { answered: boolean; /** The reader was asked which author is meant, so there is no answer to judge */ asked_back?: boolean; /** This was a reply to the interviewer, and the blocks hold its marks */ marked?: boolean; /** Why it was turned away as no question for the books */ outside?: string | null; claims: number; supported?: number; complete?: boolean; unsupported: { text: string; reason: string }[]; /** Table entries that say Not covered, because no passage backed them */ withdrawn?: { text: string; reason: string; /** An arrow of a diagram or a statement of a briefing, which was left out */ of?: "diagram" | "brief" }[] };
export type Note = { id: number; document_id: number; kind: "highlight" | "bookmark"; page_no: number; quote: string; note: string; title: string };

export type Notebook = { id: number; name: string; description: string; documents: number; has?: boolean };
export type Recent = { kind: "ask" | "search"; id: string; text: string; at: string; pinned: boolean; notebook_id: number | null };

/** Sent when notebooks or recent questions change, so the sidebar can load them again. */
export const CHANGED = "bh:changed", SIGNED_OUT = "bh:signed-out";
export const changed = () => dispatchEvent(new Event(CHANGED));

/** True in the desktop app when it only shows a library that runs on another computer, such as a Mac mini. */
export const remote = () => typeof window !== "undefined" && !!window.bookhound?.remote;

export function searchHref(p: { q?: string; ask?: string; run?: string; mode?: string; type?: string; nb?: number | null; /** Who is asked, an id from GET /personas */ agent?: string }) {
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(p)) if (v) s.set(k, String(v));
  return `/search?${s}`;
}
export const recentHref = (r: Recent) => searchHref(r.kind === "ask" ? { run: r.id, nb: r.notebook_id } : { q: r.id, nb: r.notebook_id });

/** A plain reference from what is known about the document. Missing parts are left out, never guessed. */
export function citation(d: Doc & { publisher?: string | null; identifiers?: Record<string, string> }) {
  const i = d.identifiers ?? {};
  const link = i.doi ? `https://doi.org/${i.doi}` : i.arxiv ? `https://arxiv.org/abs/${i.arxiv}` : i.isbn ? `ISBN ${i.isbn}` : "";
  const parts = [[d.authors.join(", "), d.year && `(${d.year})`].filter(Boolean).join(" "), d.title, d.publisher ?? ""].filter(Boolean).map((x) => x.replace(/\.$/, "") + ".");
  return [...parts, link].filter(Boolean).join(" ");
}

export const TYPE_NAMES: Record<string, string> = { book: "Book", paper: "Paper", article: "Article", report: "Report", slides: "Slides", email: "Email", other: "Other" };

/** A server error names the reference that the log uses, so the reader can quote it. Problems with the input do not need one. */
const withReference = (message: string, status: number, id?: string) => (status >= 500 && id ? `${message} Reference: ${id}.` : message);

export async function api<T = any>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  const res = await fetch("/api" + path, {
    method: init?.method ?? (init?.body ? "POST" : "GET"),
    headers: init?.body ? { "content-type": "application/json" } : undefined,
    body: init?.body ? JSON.stringify(init.body) : undefined,
  });
  const data = await res.json().catch(() => null);
  if (res.status === 401) dispatchEvent(new Event(SIGNED_OUT));
  if (!res.ok) throw new Error(withReference(data?.error ?? "The library service is not reachable. Check that the api is running.", res.status, data?.request_id ?? res.headers.get("x-request-id") ?? undefined));
  return data;
}

/** Reads the answer stream and calls back for every event. */
export async function askStream(body: unknown, onEvent: (e: any) => void, signal: AbortSignal) {
  await follow(await fetch("/api/ask", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal }), onEvent);
}

/** The same events for an answer that is not kept, with preferences that may not be saved yet. */
export async function tryStream(body: unknown, onEvent: (e: any) => void, signal: AbortSignal) {
  await follow(await fetch("/api/preferences/try", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal }), onEvent);
}

/** Find books online. The same kind of stream: steps, then titles, then everything with covers. */
export async function onlineStream(q: string, onEvent: (e: any) => void, signal: AbortSignal) {
  await follow(await fetch("/api/online/search", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ q }), signal }), onEvent);
}

/** The same events again from the first one, for an answer that is still being made. False when it is not. */
export async function readAlong(run: string, onEvent: (e: any) => void, signal: AbortSignal) {
  const res = await fetch(`/api/runs/${run}/live`, { signal });
  if (res.status === 404) return false;
  await follow(res, onEvent);
  return true;
}

async function follow(res: Response, onEvent: (e: any) => void) {
  if (!res.ok || !res.body) throw new Error((await res.json().catch(() => null))?.error ?? "The answer service is not reachable.");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "", finished = false;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += value;
    const parts = buffer.split("\n\n");
    buffer = parts.pop()!;
    for (const p of parts) if (p.startsWith("data: ")) {
      const e = JSON.parse(p.slice(6));
      finished ||= e.type === "done" || e.type === "error";
      onEvent(e);
    }
  }
  if (!finished) throw new Error("The connection closed before the answer was finished. Reload the page to see how far it is.");
}

/** Link to the exact passage. It carries its first and last words, and the reader marks everything between them. */
export function readHref(p: { document_id: number; page: number; text?: string }, source: string) {
  const words = (p.text ?? "").split(/\s+/).filter(Boolean);
  const find = words.length ? `&find=${encodeURIComponent(words.slice(0, 8).join(" "))}~${encodeURIComponent(words.slice(-8).join(" "))}` : "";
  return `/read/${p.document_id}?page=${p.page}&from=${source}${find}`;
}

/** The start of a text, never ending in the middle of a word. */
export const shorten = (text: string, size: number) => (text.length <= size ? text : `${text.slice(0, text.lastIndexOf(" ", size) > 0 ? text.lastIndexOf(" ", size) : size)} \u2026`);

// The names come from LEAST in ai/bookhound/ingestion/check.py
export const FAULTS: Record<string, string> = {
  "pages with text": "many pages have no text", "words kept": "some words are missing", "layout kept": "code or tables lost lines", readable: "some letters could not be read",
  "with a vector": "part of it can not be found by meaning", "no passage": "no text to search", "a passage is too long": "a passage is too long",
};
