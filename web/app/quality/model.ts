// What the Quality figures mean, in plain words. Nothing here fetches or draws: it names each figure, says how sure it is,
// and decides which problems are worth a line. The numbers come from /quality, which computes them.

export type Suite = {
  suite: string;
  created_at: string;
  config: Record<string, any>;
  metrics: Record<string, any>;
  /** Retrieval: the questions the hybrid search missed. Answers: the questions that failed, with the step that broke first. */
  failures: { question: string; cause: string | null; rank?: number | null }[];
};

export type Quality = {
  search: { searches: number; zero: number; clicks: number; zero_rate: number | null; click_rate: number | null; click_mrr: number | null; p50: number | null; p95: number | null; /** Test searches that a setting leaves out of all figures */ left_out: number };
  queries: { /** The last search with these words */ id: string; query: string; n: number; clicks: number; results: number; last: string }[];
  missed: { id: string; query: string; n: number; results: number }[];
  evals: Suite[];
  stages: { stage: string; n: number }[];
  decisions: { kind: string; n: number; accepted: number | null; agreement: number | null }[];
  failed: { id: number; title: string; error: string | null; failed_stage: string | null; attempts: number; updated_at: string }[];
  reports: { cause: string; reported: number; fixed: number }[];
  examples: Record<string, { id: number; title: string }[]>;
  checked_at: string | null;
};

export type Goal = { dimension: string; name: string; goal: number | null; more: boolean; unit: "share" | "score" | "ms"; value: number | null; /** How many of the n cases, when that was counted */ part: number | null; /** The 95% range, when the run kept one */ range: [number, number] | null; n: number; source: string | null; at: string | null; needs: string | null;
  state: "met" | "missed" | "open" | "few" | "unproven" | "clean" | "baseline" | "missing" };
type Verdicts = Record<string, { pass: number; fail: number; unclear: number }>;
export type Evaluator = { name: "analyst" | "judge"; model: string | null; done: number; failed: number; skipped: number; verdicts: Verdicts; accepted: [number, number]; caught: [number, number]; step_right: [number, number] | null };
export type Scorecard = { goals: Goal[]; days: number; /** How many versions of Bookhound gave the answers */ versions: number; enough: number; evaluators: null | { answers: number; evaluators: Evaluator[]; differ: [number, number]; steps: [string, number][]; failures: [string, number][] }; unsent: number; kinds: Kinds; understood: Understood; compared: Compared[] };
/** What Bookhound took a question for against what the reader said on Review answers. Precision is right of said, recall is right of meant. */
export type Understood = { intent: { labelled: number; right: number; kinds: { kind: string; right: number; said: number; meant: number }[] }; named: { labelled: number; right: number; found: number; said: number; meant: number } };
/** The reader's answers by label. Answers from before the labels are in `answers` and not in `labelled`. */
export type Kinds = { answers: number; labelled: number; stopped: number; counts: Record<"answer_kind" | "named" | "outcome" | "intent" | "topic" | "failure" | "outlier", [string, number][]>; refused_by_intent: [string, number, number][] };
/** Two runs of the same test questions. A question passed when it did so in most of its runs. */
export type Compared = { suite: string; questions: number; times: number; before: string; now: string; worse: string[]; better: string[]; passed: [number, number]; changed: string[]; same_library: boolean; verdict: "look" | "ok" };

/** A value or a target in the unit of its measure. One decimal for a share, because 97.6% and 98% are on different sides of a target. */
export const inUnit = (x: number | null, unit: Goal["unit"]) => (x === null ? "none" : unit === "ms" ? millis(x) : unit === "score" ? x.toFixed(2) : `${Number((x * 100).toFixed(1))}%`);
export const target = (g: Goal) => (g.goal === null ? "Set from the baseline" : g.goal === 1 && g.unit === "share" ? "100%" : `${g.more ? "at least" : "at most"} ${g.unit === "ms" ? `${g.goal / 1000} s` : inUnit(g.goal, g.unit)}`);
export const GOAL_STATES: Record<Goal["state"], { words: string; tone: "ok" | "warn" | "none" }> = {
  met: { words: "Target met", tone: "ok" }, missed: { words: "Target missed", tone: "warn" }, open: { words: "Not decided", tone: "none" }, few: { words: "Too few cases", tone: "none" },
  unproven: { words: "Checker not proven", tone: "none" }, clean: { words: "No failure seen", tone: "none" }, baseline: { words: "No target yet", tone: "none" }, missing: { words: "Not measured", tone: "none" },
};
/** The cases behind a value, so that a percentage never stands alone. */
export const cases = (g: Goal) => (g.value === null ? "" : g.part !== null ? of(g.part, g.n) : g.unit === "share" || g.unit === "score" ? `over ${g.n.toLocaleString()}` : plural(g.n, "case"));
/** The 95% range in the unit of its measure. A time has none: its verdict counts the searches that were fast enough. */
export const range = (g: Goal) => (g.value === null || g.unit === "ms" ? "" : g.range ? `95% range ${inUnit(g.range[0], g.unit)} to ${inUnit(g.range[1], g.unit)}` : "range not kept");
/** The goals under the name of their area, in the order in which they came. */
export const areas = (goals: Goal[]) => [...Map.groupBy(goals, (g) => g.dimension)];
/** What a question can ask for, by the names in ai/bookhound/agent/kinds.py. One list for each who answers, because an agent has kinds of its own. */
export const KINDS: Record<string, Record<string, string>> = {
  "": { topical: "An explanation of a subject", definition: "What a term means", comparison: "A comparison", author_scoped: "What an author says", known_item: "Something in one book", summarize_doc: "A summary of a book or chapter",
    navigational: "A list of books", unanswerable: "Nothing a book can answer", chit_chat: "Small talk" },
  coach: { spoken: "An answer to say aloud", spoken_design: "A design to say aloud", spoken_versus: "A comparison to say aloud" },
  exec: { brief: "A briefing for a decision", brief_case: "A case to win a board over", brief_explained: "A briefing that explains", brief_risks: "A briefing on risks" },
};
const KIND_NAMES: Record<string, string> = { ...Object.assign({}, ...Object.values(KINDS)), marks: "Marks for a reply" };
/** The two lengths of a spoken answer are one kind. */
export const kindOf = (code: string) => code.replace(/_long$/, "");
export const kindName = (code: string | null) => (code ? KIND_NAMES[kindOf(code)] ?? code.replaceAll("_", " ") : "not recorded");
/** Whose words were asked for. An answer from before this was kept has a name or nothing. */
export const namedAs = (a: { named: string | null; names: string[] }) => (a.names.length ? a.names.join(", ") : a.named === "asked_back" ? "asked you which one" : a.named === "not_found" ? "not in your library" : a.named === null ? "not recorded" : "nobody named");
export const AGENTS: Record<string, string> = { "": "Ask Bookhound", coach: "Interview Coach", exec: "Executive Advisor" };
const FOLLOWS: Record<string, string> = { again: "much the same words as before", handed: "went to another agent" };
export const followed = (code: string) => FOLLOWS[code] ?? null;

/** Where the right page of one question stood, as hits at several depths. Null is a page that was nowhere in the first 30. */
export const DEPTHS = [6, 10, 20, 30];
export const atDepth = (rank: number | null | undefined) => ({ hits: DEPTHS.map((d) => (rank != null && rank <= d ? 1 : 0)), reciprocal: rank ? (1 / rank).toFixed(3) : "0" });

export type Collection = { name: string; ai_enabled: boolean; members: number; documents: number };

export const TABS = [["overview", "Overview"], ["answers", "Answers"], ["search", "Search"], ["library", "Library"]] as const;
export type Tab = (typeof TABS)[number][0];
/** Where the content of the tabs of before 0.16.0 is now, so that an old link still leads to it. */
const MOVED: Record<string, Tab> = { conversations: "answers", evaluations: "answers", scorecard: "overview", catalogue: "library", pipeline: "library" };
/** Anything that is not a known tab opens the overview, so a wrong link never shows an empty page. */
export const tabOf = (value: string | null): Tab => (TABS.some(([key]) => key === value) ? (value as Tab) : (value && Object.hasOwn(MOVED, value) && MOVED[value]) || "overview");

export const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
/** A share with the counts behind it, so 6% of 50 is never shown without the 3 and the 50. */
export const share = (part: number, whole: number) => (whole ? `${Math.round((part / whole) * 100)}%` : "none yet");
/** Below this many cases a percentage says more than was measured, so the counts are shown instead. The same number as ENOUGH in ai/bookhound/measures.py. */
export const ENOUGH = 30;
export const figure = (part: number, whole: number, words: string) => (whole && whole < ENOUGH ? { value: of(part, whole), sub: words } : { value: share(part, whole), sub: `${of(part, whole)} ${words}` });
/** The start of an id, which is enough to find it again. */
export const shortId = (id: string) => id.slice(0, 8);
export const of = (part: number, whole: number) => `${part.toLocaleString()} of ${whole.toLocaleString()}`;
/** A share that the server has already computed, such as a rate of checked statements. */
export const rate = (x: number | null | undefined) => (x == null ? "none yet" : `${Math.round(x * 100)}%`);
export const millis = (ms: number | null | undefined) => (ms == null ? "none yet" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);
export const when = (at: string) => new Date(at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export const suite = (q: Quality, name: string) => q.evals.find((e) => e.suite === name);
export const count = (q: Quality, stage: string) => q.stages.find((s) => s.stage === stage)?.n ?? 0;

export const leftOut = (n: number) => (n ? `${plural(n, "test search", "test searches")} left out` : undefined);

/** What each figure is. Shown in the note beside it, so the reader does not have to know the term. */
export const DEFINE = {
  searches: "Searches you made in the last 30 days. Test searches that the settings name are left out.",
  clickThrough: "Share of searches that were followed by a click on a result. A search with no click is not a failure by itself.",
  zeroResults: "Share of searches that found nothing at all. Search by meaning nearly always finds something, also for a word that does not exist, so a low share does not show that the results were good.",
  typical: "P50, the median: half of the searches were answered faster than this.",
  slowest: "P95, the 95th percentile: 95 in 100 searches were answered faster than this.",
  clickRank: "The average of 1 divided by the rank of the clicked result, counted as 0 for a search with no click. 1.00 means every search had its first result clicked. It shows where clicks land, not whether a result was right.",
  rightFirst: "Share of questions whose right page is the first result.",
  rightTop5: "Share of questions with a right page in the top 5. Most have one right page, and then this is recall at 5.",
  rightTopK: (k: string) => `Share of questions with a right page in the top ${k}. Most have one right page, and then this is recall at ${k}.`,
  mrr: "Mean reciprocal rank: for each question, 1 divided by the rank of the right page, or 0 when it was not found. Averaged over the questions.",
  ndcg: "Normalised discounted cumulative gain. A right page at rank r scores 1 divided by log2(r + 1). With one right page per question, that is the whole score, averaged over the questions.",
  cites: "Share of questions with an answer in the library whose answer cites the page that holds it.",
  supported: "Share of the statements in answers that the checker judged backed by the passage they cite. The checker is an AI, so see its own numbers before trusting this.",
  declines: "Share of questions the library can not answer that the agent declined to answer.",
  faultShare: "Share of catalogue entries with this fault. An entry can have more than one fault, so these shares do not add up.",
  passed: "Entries that the automated checks found no fault in. The checks only see some faults: a wrong title that looks right is not one of them.",
  typeRight: "Share of documents whose kind (book, paper and so on) matched your own correction. Only documents you corrected by hand are counted.",
  brier: "Brier score: the mean squared gap between the probability and what was true. Lower is better, and 0 is perfect.",
  calibration: "Calibration error: how far the probabilities sit from the share that were right, across five bands. Lower is better.",
  auroc: "AUROC: the chance that a supported claim gets a higher probability than an unsupported one. 0.5 is a coin toss, 1 is perfect.",
  checkerReported: "The checker's own share of supported statements, before it is corrected for its errors.",
  checkerCorrected: "The share corrected for how often the checker wrongly accepts or rejects, as far as the labelled statements show it (Rogan and Gladen, 1978).",
} as const;

/** The plain name of each key the evaluations store. An unknown key keeps its own name, so nothing is hidden. */
export const METRIC_NAMES: Record<string, string> = {
  "cites the right page": "Cites the right page",
  "statements supported": "Statements supported",
  "declines when it should": "Declines when it should",
  p50_ms: "Typical time",
  p95_ms: "Slowest 5%",
  "accepts good claims, while improving": "Good claims it accepts, while improving",
  "rejects bad claims, while improving": "Bad claims it rejects, while improving",
  "accepts good claims, held out": "Good claims it accepts, held out",
  "rejects bad claims, held out": "Bad claims it rejects, held out",
  "labels to improve it": "Labels used to improve it",
  "labels held out": "Labels held out for testing",
  "claims in real answers": "Statements in real answers",
  "supported, as reported": "Supported, as the checker reports",
  "supported, corrected": "Supported, corrected for its errors",
  "likely range": "Likely range",
  labels: "Labels",
  "accuracy at 0.5": "Right at a cut-off of 0.5",
  brier: "Brier score",
  "calibration error": "Calibration error",
  auroc: "AUROC",
  DECIDE_YES_AT: "Accepted without the LLM at or above",
  DECIDE_NO_AT: "Rejected without the LLM at or below",
  "decided without the LLM": "Decided without the LLM, held out",
  "wrong among those": "Wrong among those decided",
  "ms per decision": "Time per decision",
  entries: "Catalogue entries",
  "with a known fault": "With a fault the checks can see",
  "without a known fault": "Passed the automated checks",
  labelled: "Kinds corrected by you",
  accuracy: "Kind right, by your corrections",
  "rules alone": "Kind right from rules alone",
};

export const CAUSE_NAMES: Record<string, string> = {
  "not in the library": "Not in the library",
  "not processed": "Not processed yet",
  "processing failed": "Processing failed",
  "no text": "No text was found",
  "different words, AI off": "Different words, and AI is off for it",
  "different words": "Different words",
  "buried by fusion": "Buried when the results were combined",
  "not a candidate": "Not among the candidates",
  "ranked too low": "Ranked below the first page",
  shown: "Found on the first page now",
};

export const FAILED_AT: Record<string, string> = {
  guard: "The guardrail turned it away",
  extraction: "The page was never read",
  retrieval: "The right page was not found",
  writing: "The right page was in view but not cited",
  "unsupported statement": "A statement the source does not back",
  "should have declined": "It answered a question the library can not answer",
};

export const DECISION_NAMES: Record<string, string> = { support: "Statement support", sufficient: "Enough evidence", doc_type: "Kind of document" };
/** The step that was running when a document failed. Retry puts it back one stage, so it is named by the step, not the stage. */
export const FAILED_STEP: Record<string, string> = { identify: "Identifying", extract: "Extracting text", embed: "Indexing by meaning" };

/** Each fault the catalogue check can see. `metadata` marks the ones that the Overview lists as missing metadata. */
export const FAULTS: Record<string, { name: string; what: string; metadata?: boolean }> = {
  "no author": { name: "No author", what: "A book or paper with no author, when the file name does not give one.", metadata: true },
  "no author, though the file name has one": { name: "No author, but the file name has one", what: "An author can be taken from the file name.", metadata: true },
  "no summary": { name: "No summary", what: "The entry has no summary.", metadata: true },
  "title is the whole cover": { name: "Title is the whole cover page", what: "The title is over 150 characters or reads like a cover. Only some wrong titles can be seen this way.", metadata: true },
  "summary is not about the subject": { name: "Summary may not be about the subject", what: "The summary reads like boilerplate, or a list of people." },
  "year in the future": { name: "Year in the future", what: "The year is more than a year ahead." },
};

export type Item = { key: string; count: number; title: string; detail: string; href: string; problem: boolean };

const mostCommon = (values: (string | null | undefined)[]) => {
  const tally = new Map<string, number>();
  for (const v of values) if (v) tally.set(v, (tally.get(v) ?? 0) + 1);
  return [...tally].sort((a, b) => b[1] - a[1])[0]?.[0];
};

/** The faults of the last catalogue check, largest first. Their counts overlap, so they are never added up. */
export function faults(q: Quality, entries: number) {
  const found = suite(q, "identification")?.metrics.faults ?? {};
  return Object.entries<number>(found)
    .map(([key, n]) => ({ key, n, name: FAULTS[key]?.name ?? key, what: FAULTS[key]?.what ?? "", metadata: !!FAULTS[key]?.metadata, share: entries ? n / entries : 0 }))
    .sort((a, b) => b.n - a.n);
}

/** Worst first: a failed document, then answers and search that went wrong, then what only needs tidying. */
const SEVERITY = ["failed", "answers", "missed", "reports", "catalogue", "waiting"];

/** Needs attention: the problems that exist now, each with the place to look at it, worst first. Nothing is listed when nothing is wrong. */
export function attention(q: Quality): Item[] {
  const items: Item[] = [];
  const failed = count(q, "failed");
  if (failed) {
    const why = mostCommon(q.failed.map((f) => f.error));
    items.push({ key: "failed", count: failed, title: `${plural(failed, "document")} failed`, detail: why ?? "Open the list to see why", href: "/quality?tab=library#failed", problem: true });
  }
  const answers = suite(q, "answers");
  const wrong = Object.values<number>(answers?.metrics["failure causes"] ?? {}).reduce((a, n) => a + n, 0);
  if (wrong > 0) items.push({ key: "answers", count: wrong, title: `${plural(wrong, "answer")} went wrong`, detail: "In the last answer test, by the first step that failed", href: "/quality?tab=answers#answers", problem: false });
  const missed = suite(q, "retrieval")?.failures.length ?? 0;
  if (missed > 0) items.push({ key: "missed", count: missed, title: `${plural(missed, "question")} the search missed`, detail: "Hybrid search, in the last retrieval test", href: "/quality?tab=search#retrieval", problem: false });
  const open = q.reports.reduce((a, r) => a + (r.reported - r.fixed), 0);
  if (open > 0) items.push({ key: "reports", count: open, title: `${plural(open, "document")} people could not find`, detail: "Open reports, by cause", href: "/quality?tab=search#reports", problem: false });
  // Every catalogue fault is one item, so a long list of faults does not take over the panel.
  const entries = suite(q, "identification")?.metrics.entries ?? 0;
  const found = faults(q, entries);
  if (found.length) {
    const withFault: number | undefined = suite(q, "identification")?.metrics["with a known fault"];
    const named = found.slice(0, 3).map((f) => `${f.name.toLowerCase()} (${f.n.toLocaleString()})`);
    const more = found.length > 3 ? `, and ${found.length - 3} more` : "";
    items.push({ key: "catalogue", count: withFault ?? found[0].n, title: `${withFault === undefined ? "At least " : ""}${(withFault ?? found[0].n).toLocaleString()} catalogue entries to look at`, detail: `${named.join("; ")}${more}. An entry can have more than one fault.`, href: "/quality?tab=library#catalogue", problem: false });
  }
  const waiting = count(q, "added") + count(q, "identified") + count(q, "extracted");
  if (waiting) items.push({ key: "waiting", count: waiting, title: `${waiting.toLocaleString()} not ready yet`, detail: "Waiting to be processed, or in progress", href: "/ingestion", problem: false });
  return items.sort((a, b) => Number(b.problem) - Number(a.problem) || SEVERITY.indexOf(a.key) - SEVERITY.indexOf(b.key));
}

/** Searches that went without a click, those with no results first, then the most repeated. A short list keeps half its places for each kind. */
export function mixedMissed(missed: Quality["missed"], size = 8) {
  const none = missed.filter((m) => m.results === 0);
  const some = missed.filter((m) => m.results > 0).sort((a, b) => b.n - a.n);
  const first = none.slice(0, size / 2);
  return [...first, ...some, ...none.slice(first.length)].slice(0, size);
}

/** How many catalogue entries passed, exact when the run kept the count. An older run kept only the share that passed. */
export function passed(m: Suite["metrics"]) {
  const fault: number | undefined = m["with a known fault"];
  return fault === undefined ? { value: rate(m["without a known fault"]), sub: "That run kept the share and not the count" } : { value: share(m.entries - fault, m.entries), sub: `${of(m.entries - fault, m.entries)} with no fault the checks can see` };
}

export type Readiness = { area: string; ran: string | null; size: string; status: string; detail?: string; ready: boolean | null };

/** Whether each kind of evaluation has enough behind it to be read. The stored note is quoted as it is, so the target lives in one place. */
export function readiness(q: Quality): Readiness[] {
  const reviewed = (run: Suite | undefined) => {
    if (!run) return { status: "Not run yet", ready: null };
    if (run.config.unreviewed === true) return { status: "Includes questions nobody has reviewed", ready: false };
    if (run.config.unreviewed === false) return { status: "Reviewed questions only", ready: true };
    return { status: "Not recorded for this run", ready: false };
  };
  const retrieval = suite(q, "retrieval"), answers = suite(q, "answers"), checker = suite(q, "checker"), decisions = suite(q, "decisions");
  const test = (area: string, run: Suite | undefined) => ({ area, ran: run ? when(run.created_at) : null, size: run ? plural(run.config.questions ?? 0, "question") : "", ...reviewed(run) });
  const labelled = (area: string, run: Suite | undefined, held: number | undefined, note: string | undefined) => ({
    area, ran: run ? when(run.created_at) : null, size: run ? `${(held ?? 0).toLocaleString()} labels held out` : "",
    status: !run ? "Not run yet" : note ? "Too few labels yet" : "Enough labels for these rates", detail: note, ready: !run ? null : !note,
  });
  return [
    test("Search, against questions", retrieval),
    test("Answers, against questions", answers),
    labelled("Answer checker", checker, checker?.metrics["labels held out"], checker?.metrics.note),
    {
      area: "Decision model", ran: decisions ? when(decisions.created_at) : null, size: decisions ? plural(decisions.metrics.labels ?? 0, "label") : "",
      status: !decisions ? "Not run yet" : decisions.metrics.note ? "Too few labels yet" : "Enough labels for the thresholds", detail: decisions?.metrics.note, ready: !decisions ? null : !decisions.metrics.note,
    },
  ];
}

/** The state of a query in the table: the zero-result case is named apart from one that found results nobody clicked. */
export const queryState = (r: { results: number; clicks: number }) => (r.results === 0 ? "No results" : r.clicks > 0 ? "Clicked" : "Results, no click");

/** Retrieval rows, with the plain name of each method and each measure. Keys follow k, so a test at another k still reads. */
export function retrievalColumns(run: Suite) {
  const k = Object.keys(run.metrics.hybrid ?? {}).find((x) => x.startsWith("ndcg@"))?.split("@")[1] ?? "10";
  return [
    { key: "recall@1", name: "Right page first", note: DEFINE.rightFirst, latency: false },
    { key: "recall@5", name: "Right page in top 5", note: DEFINE.rightTop5, latency: false },
    { key: `recall@${k}`, name: `Right page in top ${k}`, note: DEFINE.rightTopK(k), latency: false },
    { key: "mrr", name: "MRR", note: DEFINE.mrr, latency: false },
    { key: `ndcg@${k}`, name: `nDCG@${k}`, note: DEFINE.ndcg, latency: false },
    { key: "p50_ms", name: "Typical time", note: DEFINE.typical, latency: true },
    { key: "p95_ms", name: "Slowest 5%", note: DEFINE.slowest, latency: true },
  ];
}

export const METHODS: Record<string, string> = { keyword: "Keyword only", meaning: "Meaning only", hybrid: "Both, hybrid" };
export const FAILED_AT_NAME = (cause: string) => FAILED_AT[cause] ?? cause;
export type RunRow = { id: string; question: string; at: string; ms: number | null; tokens_in: number; tokens_out: number; calls: number; calls_failed: number; claims: number | null; supported: number | null;
  failure: string; outcome: string | null; outlier: string | null; measured: Record<string, number | boolean>; vote: number; reasons: string[]; reviewed: boolean | null; personal: boolean; version: string | null; trace: string | null;
  kind: string | null; named: string | null; names: string[]; withdrawn: number; persona: string; meant: string | null; follows: string };
export type Conversation = { id: string; session: string | null; answers: number; tokens_in: number; tokens_out: number; claims: number; supported: number; withdrawn: number; slowest: number | null; up: number; down: number; failures: string[]; list: RunRow[] };
/** The last 30 days in counts. `later` are the questions after the first one of a conversation. */
export type Flow = { questions: number; later: number; again: number; handed: number; asked_back: number };
export type Conversations = { total: number; page: number; flow: Flow | null; conversations: Conversation[] };

/** The scores that code gives an answer, by their names in ai/bookhound/measures.py. Citation support is left out: it is "statements backed" as a share. */
export const MEASURES: Record<string, string> = {
  arguments_valid: "Plans usable as written", constraint_preserved: "Stayed with the named author or book", recovery_success: "Gap filled by another round", evidence_gain: "Passages found by later rounds",
  format_compliance: "Right form for the question", cells_withdrawn: "Table entries withdrawn",
};
export const measure = (v: number | boolean) => (v === true ? "yes" : v === false ? "no" : v.toLocaleString());
/** Of all statements that were written. Those taken out because no passage backed them count too, or an answer would look better the more was removed. */
export const backed = (x: { claims: number | null; supported: number | null; withdrawn: number }) => (x.claims !== null && x.claims + x.withdrawn > 0 ? of(x.supported ?? 0, x.claims + x.withdrawn) + (x.withdrawn ? `, ${x.withdrawn} taken out` : "") : "none to check");
const RESULTS: Record<string, { words: string; tone: "ok" | "warn" | "problem" | "none" }> = {
  none: { words: "No fault detected", tone: "none" }, unsupported: { words: "Unsupported statement", tone: "warn" }, wrong_author: { words: "Wrong credit", tone: "problem" },
  not_finished: { words: "Check did not finish", tone: "warn" }, stopped: { words: "No answer", tone: "problem" }, running: { words: "Being answered", tone: "none" },
  outside: { words: "Turned away", tone: "none" }, asked_back: { words: "Asked back", tone: "none" }, marked: { words: "Reply marked", tone: "none" },
};
export const result = (code: string) => RESULTS[code] ?? { words: code.replaceAll("_", " "), tone: "none" as const };
