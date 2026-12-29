/** The friendly lines around an answer. The server writes them (ai/bookhound/agent/warmth.py) and they are never part of the answer. */
export type Opening = { id: string; text: string; /** Said once, when nothing of the answer has come after `after` seconds */ wait: string; after: number; sorry: { timeout: string; other: string } };
export type Closing = { id: string; text: string; /** Stands above the questions to ask next */ lead: string };

/** What to say when an answer failed on our side. Nothing for a budget that is spent, for a reader who stopped it, or when only the connection closed and the answer goes on. */
export function sorry(opening: Opening | undefined, code: string | undefined) {
  if (!opening || !code || code === "BUDGET_REACHED") return undefined;
  return code === "MODEL_TIMEOUT" ? opening.sorry.timeout : opening.sorry.other;
}

/** The same rule as the server's, so that a name it would not use is told before it is saved. Empty is fine: the name of the account is used then. */
export function nameProblem(name: string) {
  const text = name.trim().split(/\s+/).join(" ");
  if (!text) return "";
  if (text.length < 2 || text.length > 20) return "Use between 2 and 20 letters.";
  return /^\p{L}+(?:[ '’-]\p{L}+)*$/u.test(text) ? "" : "Use letters only. A space, a hyphen or an apostrophe may stand between them.";
}
