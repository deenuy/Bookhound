// The quality metrics as a list that can be filtered, sorted and explained, and the finding at the top of the Overview.
// Everything follows from the verdicts that the server gave (ai/bookhound/measures.py). Nothing here decides whether a target was met.
import { GOAL_STATES, inUnit, millis, type Goal, type Quality, type Readiness, type Verdict } from "./model.ts";

export const verdictOf = (g: Goal): Verdict => GOAL_STATES[g.state].verdict;
export const FILTERS = [["all", "All"], ["met", "Met"], ["missed", "Missed"], ["none", "No verdict"], ["missing", "Not measured"]] as const;
export type Filter = (typeof FILTERS)[number][0];
/** An unknown filter shows everything, so a wrong link never hides a metric. */
export const filterOf = (value: string | null): Filter => FILTERS.find(([key]) => key === value)?.[0] ?? "all";
export const tally = (goals: Goal[]): Record<Filter, number> => {
  const n = (v: Verdict) => goals.filter((g) => verdictOf(g) === v).length;
  return { all: goals.length, met: n("met"), missed: n("missed"), none: n("none"), missing: n("missing") };
};
export const filtered = (goals: Goal[], filter: Filter) => (filter === "all" ? goals : goals.filter((g) => verdictOf(g) === filter));

export const SORTS = ["name", "value", "goal", "n", "verdict"] as const;
export type Sort = { key: (typeof SORTS)[number]; dir: 1 | -1 } | null;
/** From the address, such as "value" or "-value". Anything else keeps the order of the server, under the name of each area. */
export const sortOf = (value: string | null): Sort => {
  const key = SORTS.find((k) => k === value?.replace(/^-/, ""));
  return key ? { key, dir: value!.startsWith("-") ? -1 : 1 } : null;
};
/** A heading sorts up, then down, and the third press brings the areas back. */
export const nextSort = (now: Sort, key: NonNullable<Sort>["key"]): string | null => (now?.key !== key ? key : now.dir === 1 ? `-${key}` : null);
const ORDER: Verdict[] = ["missed", "none", "missing", "met"], UNITS: Goal["unit"][] = ["share", "score", "ms"];
/** A percentage, a score and a time can not be compared, so values of one unit stay together. What was not measured comes last in both directions, because it is not the lowest value. */
export function sorted(goals: Goal[], sort: Sort): Goal[] {
  if (!sort) return goals;
  const { key, dir } = sort;
  return [...goals].sort((a, b) => {
    if (key === "name") return label(a).localeCompare(label(b)) * dir;
    if (key === "verdict") return (ORDER.indexOf(verdictOf(a)) - ORDER.indexOf(verdictOf(b))) * dir;
    const x = key === "n" && a.value === null ? null : a[key], y = key === "n" && b.value === null ? null : b[key];
    if (x === null || y === null) return Number(x === null) - Number(y === null);
    return (key === "n" ? 0 : UNITS.indexOf(a.unit) - UNITS.indexOf(b.unit)) || (x - y) * dir;
  });
}

/** What a metric is called here, when that is not the name that the server uses. */
const LABELS: Record<string, string> = { "Statements backed by a source": "Supported claims" };
export const label = (g: Goal) => LABELS[g.name] ?? g.name;

/** How far a value is from its target, in words that fit the unit. A difference of two percentages is in points, and not in per cent. */
export function gap(g: Goal): string {
  if (g.value === null || g.goal === null) return "";
  const d = Math.abs(g.value - g.goal), side = g.value < g.goal ? "below" : "above";
  const size = g.unit === "ms" ? millis(d) : g.unit === "score" ? d.toFixed(2) : `${Number((d * 100).toFixed(1))} percentage points`;
  return d === 0 ? "exactly on target" : `${size} ${side} target`;
}

/** Metrics that missed their target, by the verdict of the server. They keep its order, which follows a question from understanding to speed: a fault in an early step can spoil the later ones.
 *  They are not ranked by size, because a gap in points, in a score and in seconds can not be compared. */
export const findings = (goals: Goal[]) => goals.filter((g) => g.state === "missed");
export const headline = (g: Goal) => `${label(g)} is ${g.goal !== null && g.value !== null && g.value < g.goal ? "below" : "above"} target`;

/** What to say when no metric missed its target. That is no success: it says how much has a verdict, and which evaluation is not reliable yet. */
export function noFinding(goals: Goal[], rows: Readiness[]) {
  const n = tally(goals), weak = rows.filter((r) => !r.ready).length;
  const title = n.met + n.none === 0 ? "Nothing has been measured yet" : weak ? "Evaluation coverage is incomplete" : "No metric missed its target";
  return { title, detail: `${n.met} met, ${n.none} without a verdict, ${n.missing} not measured. ${weak ? `${weak} of ${rows.length} evaluations can not be relied on yet.` : ""}`.trim() };
}

/** Where the bar, the target and the 95% range stand, in per cent of the width. A share and a score run from 0 to 1. A time has no upper end, so the longer of the two gets some room. */
export function bullet(g: Goal) {
  if (g.value === null || g.goal === null) return null;
  const end = g.unit === "ms" ? Math.max(g.value, g.goal) * 1.15 : 1, at = (x: number) => Math.min(100, Math.max(0, (x / end) * 100));
  return { value: at(g.value), goal: at(g.goal), range: g.unit !== "ms" && g.range ? ([at(g.range[0]), at(g.range[1])] as [number, number]) : null, from: inUnit(0, g.unit), to: inUnit(end, g.unit) };
}

type About = { what: string; how: string; suite?: string };
const TYPED = "Names are drawn from the catalogue and typed exactly.";
/** What each metric is, how it is measured and the test that it comes from. */
export const ABOUT: Record<string, About> = {
  "Intent accuracy": { what: "Share of answers where Bookhound took the question for what you had meant.", how: "Compared with what you said on Review answers. Only you know what you had asked for." },
  "Author resolution accuracy": { what: "Share of author names that lead to the right author, or to a choice that has the right author in it.", how: TYPED, suite: "lookups" },
  "Typo recovery rate": { what: "Share of misspelt author names that still lead to the right author, or to a choice that has the right author in it.", how: "The last name gets one made-up slip: two letters swapped, or one missing, doubled or wrong. Names under four letters are left out.", suite: "lookups" },
  "Known-book hit rate@5": { what: "Share of book titles whose book is among the first five documents.", how: "Titles are drawn from the catalogue and typed exactly, without the subtitle. Another edition counts as right.", suite: "lookups" },
  "Passage recall@20": { what: "Share of test questions with the right page among the first 20 passages.", how: "Questions whose right page is known, asked with keyword search and search by meaning together.", suite: "retrieval" },
  "nDCG@10": { what: "How high the right page stands in the first 10 results. 1.00 means always first.", how: "A right page at rank r scores 1 divided by log2(r + 1), averaged over the test questions.", suite: "retrieval" },
  "Author search MRR@5": { what: "How high the first book of the right author stands in the first five documents. 1.00 means always first.", how: `${TYPED} The score is 1 divided by the rank, or 0 when it is not there.`, suite: "lookups" },
  "Search plans usable as written": { what: "Share of search plans that could be used as the model wrote them.", how: "Code checks the form of each plan in your answers. It does not say that the search was a good one." },
  "Later rounds that found more": { what: "Share of answers with more than one round of search where a later round brought new passages.", how: "Counted by code in your answers. It does not say that the new passages were needed." },
  "Statements backed by a source": { what: "Share of the claims in your answers whose cited passage says the same.", how: "The model that writes the answers also checks the claims. Claims that were taken out for having no passage count against it." },
  "Format compliance": { what: "Share of answers with the form that their question asks for, such as a table for a comparison.", how: "Checked by code in your answers." },
  "Evidence coverage": { what: "Share of the pages that a full answer needs and that the answer used.", how: "Needs test questions that list every page." },
  "False refusal rate": { what: "Share of test questions with an answer in the library that Bookhound refused to answer.", how: "Each test question is asked for real.", suite: "answers" },
  "Unsupported answer rate": { what: "Share of your answers with at least one claim that the checker did not find in the cited passage.", how: "The model that writes the answers also checks the claims. Only answers whose check finished count." },
  "P95 search latency": { what: "95 in 100 searches were answered faster than this.", how: "Measured on your own searches. The verdict compares the share of searches that were fast enough with 95%." },
  "P95 agent answer latency": { what: "95 in 100 answers were finished faster than this.", how: "Measured on your own answers, from the question to the last check." },
};

/** What the figure needs next, which depends on why it stands where it stands. A link is given only where the page has something to show. */
export function nextStep(g: Goal): { text: string; href?: string; link?: string } {
  const suite = ABOUT[g.name]?.suite;
  if (g.name === "Intent accuracy") return { text: "Say what you had asked for on answers that you read.", href: "/review", link: "Review answers" };
  const again = suite ? `bookhound eval ${suite}` : "";
  switch (g.state) {
    case "missing": return { text: g.needs ? `Needs: ${g.needs}` : "Needs a first measurement." };
    case "missed": return suite === "lookups" ? { text: `Run ${again}. It lists each name or title that failed. This page does not, because they can come from documents that not every reader may open.` }
      : suite === "retrieval" || suite === "answers" ? { text: "Look at the questions that failed.", href: `/quality?tab=${suite === "retrieval" ? "search&view=tests#retrieval" : "answers&view=tests#failures"}`, link: "Show them" }
      : g.unit === "ms" ? { text: "Look for the slowest answers and the step that took the time.", href: "/quality?tab=answers&view=conversations", link: "Open the conversations" } : { text: "Look at the answers with a fault.", href: "/quality?tab=answers&view=conversations&show=look", link: "Answers that need review" };
    case "unproven": return { text: "Label enough claims, good and bad ones, to know how often the checker is right.", href: "/quality?tab=answers&view=tests#checker", link: "See the checker" };
    case "few": return { text: "Wait for more cases. Until then the value can move by itself." };
    case "open": return { text: suite ? `More cases make the range narrower. Run it again: ${again}.` : "More cases make the range narrower. It gets narrower as you use Bookhound." };
    case "clean": return { text: "Nothing to do. No number of cases proves that something never fails." };
    case "baseline": return { text: "Choose a target once this value has been stable for some time." };
    case "met": return { text: again ? `Run it again after a change: ${again}.` : "Nothing to do. It is measured again with every answer." };
  }
}

/** Which version, models and questions stood behind a tested figure, as far as the run kept them. A figure from daily use has no run. */
export function madeWith(q: Quality, g: Goal): [name: string, value: string][] {
  const run = q.evals.find((e) => e.suite === ABOUT[g.name]?.suite);
  if (!run || g.at === null) return [];
  const made = run.config.made_with ?? {}, text = (x: unknown) => (typeof x === "string" && x ? x : null);
  return ([["Bookhound", text(made.app)], ["Chat model", text(made.chat) ?? text(run.config.chat)], ["Embeddings", text(made.embed) ?? text(run.config.embed)], ["Reranker", text(made.rerank) ?? text(run.config.rerank)], ["Prompt", text(run.config.prompt)]] as [string, string | null][])
    .filter((x): x is [string, string] => x[1] !== null);
}
