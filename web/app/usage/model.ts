// The rules behind the AI usage page: what a cost reads as, what a step is called, and when the figures on screen belong to the choice made.
// Kept apart from page.tsx so that the rules have tests.

export type Costed = { calls: number; cost: number; unpriced: number };

export const usd = (n: number) => (n > 0 && n < 0.01 ? "under $0.01" : n.toLocaleString("en-US", { style: "currency", currency: "USD" }));

/** A cost that is not known is never shown as nothing. A period with no calls at all cost nothing, so it is not "no price". */
export function cost(s: Costed) {
  if (!s.calls) return usd(0);
  return s.unpriced === s.calls ? "no price" : s.unpriced ? `${usd(s.cost)} and more` : usd(s.cost);
}

/** Small shares read as "under 1%", as in the share column, so that a tiny share is never shown as none. */
export function cachedShare(s: { input: number; cached: number }) {
  if (!s.cached || !s.input) return null;
  const pct = (s.cached / s.input) * 100;
  return pct < 1 ? "under 1% of input was cached" : `${Math.round(pct)}% of input was cached`;
}

const STEPS: Record<string, string> = {
  embed: "Vectors of passages", embed_query: "Vector of a search", ocr: "Reading a scanned page", identify: "Recognising a document", plan: "Planning a question", reflect: "Deciding what is missing",
  coach_write: "Writing what to say aloud", coach_shorten: "Shortening long sentences", exercise: "Setting a question to practise", exercise_check: "Checking a practice reply", intent: "Reading a reply", mark: "Marking a reply",
  exec_write: "Writing a briefing", exec_board: "Setting a question of the CFO", exec_mark: "Marking a reply on a decision", exec_credit: "Checking what a reply gets credit for", guard: "Checking the question is for the books",
  write: "Writing an answer", write_blocks: "Writing an answer in parts", verify: "Checking statements", suggest: "Suggesting questions", rerank: "Reordering results", decide: "Quick checks", progress: "Explaining progress",
  online: "Searching books online", judge: "Judging an answer in a quality test", draft_golden: "Drafting a quality test question",
};

/** A step that has no plain name yet is shown in words, never as its internal name. */
export function stepName(name: string) {
  return STEPS[name] ?? name.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
}

/** True when the figures came from the period and feature that are now chosen. Until then the old figures stay, marked as out of date. */
export function answersFor(data: { days: number; feature: string } | null | undefined, days: number, feature: string) {
  return !!data && data.days === days && data.feature === feature;
}
