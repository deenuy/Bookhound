// A name or title in a question that looks like one in the library. The answer service finds them, and the reader decides.

export type Spelling = { from: string; to: string; kind: "person" | "title" };

/** Puts the suggested words in place of the typed ones, once, and leaves the rest of the question alone. */
export function use(text: string, s: Spelling): string {
  const at = text.indexOf(s.from);
  return at < 0 ? text : text.slice(0, at) + s.to + text.slice(at + s.from.length);
}

/** The first suggestion that still fits the text and that the reader has not turned down. */
export const open = (found: Spelling[], text: string, kept: string[]): Spelling | undefined => found.find((s) => text.includes(s.from) && !kept.includes(s.from));

/** Two words at least: a name or title alone is half written. */
export const worth = (text: string): boolean => text.trim().split(/\s+/).length > 1 && text.length <= 2000;
