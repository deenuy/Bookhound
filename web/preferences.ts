export type Profile = { about: string; how_to_answer: string; length: string | null; depth: string | null; warmth: string; use_name: boolean; call_me: string };
/** `warmth` says whether the owner has turned the friendly lines on, and `called` is the name that is used when the reader gives none. */
export type Preferences = { on: boolean; profile: Profile; saved_at: string | null; most: number; warmth: boolean; called: string };

export const EMPTY: Profile = { about: "", how_to_answer: "", length: null, depth: null, warmth: "warm", use_name: true, call_me: "" };
export const WARMTH = [["off", "Off"], ["light", "Light"], ["warm", "Warm"]] as const;
export const CHOICES = {
  length: { name: "Length", hint: "How much an answer says.", options: [[null, "No preference"], ["short", "Short"], ["balanced", "Balanced"], ["thorough", "Thorough"]] },
  depth: { name: "Depth", hint: "How much it expects you to know.", options: [[null, "No preference"], ["everyday", "Everyday"], ["balanced", "Balanced"], ["expert", "Expert"]] },
} as const;

/** Spaces and line breaks count the same as in what the server keeps, so a saved form is never shown as changed. */
const plain = (text: string) => text.split(/\s+/).filter(Boolean).join(" ");
export const same = (a: Profile, b: Profile) => plain(a.about) === plain(b.about) && plain(a.how_to_answer) === plain(b.how_to_answer) && a.length === b.length && a.depth === b.depth
  && a.warmth === b.warmth && a.use_name === b.use_name && plain(a.call_me) === plain(b.call_me);
export const isEmpty = (p: Profile) => same(p, EMPTY);

/** Said only near the limit, where it helps. */
export const left = (text: string, most: number) => (text.length > most * 0.75 ? `${most - text.length} characters left` : "");
