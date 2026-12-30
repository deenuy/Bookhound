// How an agent is called from the question box, with + or by typing @. The list of agents comes from the server (GET /personas), so nothing here knows one by name.
export type Agent = { id: string; handle: string; name: string; about: string; /** The names under which its answers are kept */ personas: string[]; /** It puts questions to the reader */ asks?: boolean; /** How long an answer can be, the usual one first */ talk?: { value: string; name: string }[]; /** Other handles that call it */ also?: string[]; /** How the page calls the one who asks, when it is not the interviewer */ who?: string; /** The answer to its question can be shown without a reply */ shows?: boolean };

/** The @ that is being typed: where it stands, and the letters after it up to the caret. Only at the start or after a space, so an address such as ann@example.org opens nothing. */
export function typed(text: string, caret: number): { at: number; word: string } | null {
  const m = /(?:^|\s)@([\p{L}\p{N}_-]*)$/u.exec(text.slice(0, caret));
  return m && { at: caret - m[1].length - 1, word: m[1] };
}

/** The agents of which a handle, or a word of the name, begins with these letters. All of them for no letters. */
export const matching = (agents: Agent[], word: string) => {
  const w = word.toLowerCase();
  return agents.filter((a) => [a.handle, ...(a.also ?? []), ...a.name.split(/\s+/)].some((x) => x.toLowerCase().startsWith(w)));
};

/** The text without the @ and its letters once an agent is chosen, and where the caret goes. What stood around it keeps one space between. */
export function without(text: string, at: number, caret: number): { text: string; caret: number } {
  const before = text.slice(0, at), after = text.slice(caret);
  const rest = /^\s/.test(after) && (!before || /\s$/.test(before)) ? after.slice(1) : after;
  return { text: before + rest, caret: before.length };
}

/** What a key does while a list with `count` entries is open. Null: the key does what it always does. */
export function pressed(key: string, active: number, count: number): { act: "move"; to: number } | { act: "choose" | "close" } | null {
  if (!count) return null;
  if (key === "ArrowDown") return { act: "move", to: (active + 1) % count };
  if (key === "ArrowUp") return { act: "move", to: (active - 1 + count) % count };
  if (key === "Enter" || key === "Tab") return { act: "choose" };
  return key === "Escape" ? { act: "close" } : null;
}

/** The agent that a saved answer belongs to, so that a conversation goes on with it. */
export const agentOf = (agents: Agent[], persona?: string | null) => agents.find((a) => !!persona && a.personas.includes(persona));

/** The agent that a text calls by its handle at the start, as in "@coach why?", and the question without it. Null when it calls none. */
export function called(agents: Agent[], text: string): { agent: string; text: string } | null {
  const m = /^\s*@([\p{L}\p{N}_-]+)\s+(?=\S)/u.exec(text), who = m && agents.find((a) => [a.handle, ...(a.also ?? [])].some((h) => h.toLowerCase() === m[1].toLowerCase()));
  return who ? { agent: who.id, text: text.slice(m[0].length).trim() } : null;
}
