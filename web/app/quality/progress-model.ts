// The search test over time, as plain numbers: where each point goes, where a line breaks, what changed between two runs, and the one
// sentence that says what the numbers show. Nothing here draws. The chart and the table read the same functions, so they can not disagree.

export type Half = "held_out" | "development";
export type Method = "keyword" | "meaning" | "hybrid";
export type Measure = "ndcg@10" | "recall@10" | "mrr@10";
export type Range = { mean: number | null; low: number | null; high: number | null };
export type Change = { difference: number | null; low: number | null; high: number | null; verdict: string };
type Table<T> = Record<Half, Record<Method, Record<Measure, T>>>;
export type Paired = Table<Change> | { note: string };

export type ProgressRun = {
  id: number;
  at: string;
  config: {
    app: string;
    commit: string;
    embedding: string;
    library: string;
    set: { hash: string; books: number; questions: number };
    run: { books_present: number; missing: number; questions_run: number; comparable: boolean; comparable_with: { first: number | null; previous: number | null } };
    passages: { books: number; chunks: number; hash: string };
    halves: Record<Half, number>;
    search: Record<string, unknown>;
    method: Record<string, unknown>;
  };
  metrics: Table<Range> & { paired?: { first?: Paired; previous?: Paired } };
};
export type ProgressData = { runs: ProgressRun[] };

export const HALF_NAMES: Record<Half, string> = { held_out: "Held out", development: "Development" };
export const METHODS: [Method, string][] = [["hybrid", "Hybrid"], ["keyword", "Keyword"], ["meaning", "Meaning"]];
export const METHOD_WORDS: Record<Method, string> = {
  hybrid: "Hybrid, keyword and meaning together as readers search",
  keyword: "Keyword, words only",
  meaning: "Meaning, vectors only",
};
/** One panel for each measure. The title says it in plain words, and the name of the measure follows in brackets. */
export const PANELS: { key: Measure; title: string; axis: string; what: string }[] = [
  { key: "ndcg@10", title: "Right pages near the top (nDCG@10)", axis: "nDCG@10", what: "How high the right pages stand in the first ten, where the best possible order is 1." },
  { key: "recall@10", title: "Right pages found in the first ten (Recall@10)", axis: "Recall@10", what: "The share of the right pages that are in the first ten." },
  { key: "mrr@10", title: "How soon the first right page comes (MRR@10)", axis: "MRR@10", what: "1 divided by the place of the first right page, or 0 when none is in the first ten, averaged over the questions." },
];
/** Breaks in the line of the chart, and why. A change of version or of data is marked; a change of the test set starts a new line. */
export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The date of a run as it is written on the page: day, month and year, in the order of the British style. */
export const dateText = (at: string) => {
  const d = new Date(at);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
};
export const shortHash = (hash: string) => hash.slice(0, 8);
export const signed = (x: number) => `${x >= 0 ? "+" : ""}${x.toFixed(3)}`;
export const three = (x: number | null | undefined) => (x == null ? "none yet" : x.toFixed(3));
export const span = (low: number | null | undefined, high: number | null | undefined) => (low == null || high == null ? "no range with one book" : `${low.toFixed(3)} to ${high.toFixed(3)}`);

/** Two runs are on one line when both were compared and both hold the same test set. Anything else breaks the line. */
export const joins = (a: ProgressRun, b: ProgressRun) => a.config.run.comparable && b.config.run.comparable && a.config.set.hash === b.config.set.hash;

export type Box = { width: number; height: number; left: number; right: number; top: number; bottom: number };
/** The plot area inside the panel, in the units of the drawing. */
export const BOX: Box = { width: 400, height: 280, left: 58, right: 300, top: 30, bottom: 218 };

/** Time on the horizontal axis, so points sit at their real dates. One run, or runs on one day, sit in the middle. */
export function timeScale(runs: ProgressRun[], box: Box = BOX): (at: string) => number {
  const times = runs.map((r) => Date.parse(r.at));
  const lo = Math.min(...times), hi = Math.max(...times);
  return (at) => (hi === lo ? (box.left + box.right) / 2 : box.left + ((Date.parse(at) - lo) / (hi - lo)) * (box.right - box.left));
}
/** 0 is at the bottom and 1 at the top, always: no panel rescales its axis. */
export const valueScale = (v: number, box: Box = BOX) => box.bottom - Math.min(Math.max(v, 0), 1) * (box.bottom - box.top);

/** Labels that sit at the same height are pushed apart, so each one can be read. Returns the height of each, in the order given. */
export function dodge(ys: number[], gap: number): number[] {
  const order = ys.map((y, i) => [y, i] as const).sort((a, b) => a[0] - b[0]);
  const out: number[] = new Array(ys.length);
  let last = -Infinity;
  for (const [y, i] of order) {
    const at = Math.max(y, last + gap);
    out[i] = at;
    last = at;
  }
  return out;
}

/** Up to `most` dates along the axis, evenly spread over the runs, first and last included. */
export function ticksOf(runs: ProgressRun[], most = 4): number[] {
  if (runs.length <= most) return runs.map((_, i) => i);
  return [...new Set(Array.from({ length: most }, (_, k) => Math.round((k * (runs.length - 1)) / (most - 1))))];
}

/** What changed between a run and the one before it: the version, the text of the books, or the settings that shape search. */
export function changes(runs: ProgressRun[]): { index: number; kind: "version" | "data" | "settings"; label: string }[] {
  const out: { index: number; kind: "version" | "data" | "settings"; label: string }[] = [];
  runs.forEach((r, i) => {
    if (i === 0) return;
    const before = runs[i - 1];
    if (before.config.app !== r.config.app) out.push({ index: i, kind: "version", label: `version ${r.config.app}` });
    if (before.config.passages.hash !== r.config.passages.hash) out.push({ index: i, kind: "data", label: "books changed" });
    if (JSON.stringify([before.config.search, before.config.embedding]) !== JSON.stringify([r.config.search, r.config.embedding])) out.push({ index: i, kind: "settings", label: "settings changed" });
  });
  return out;
}

/** A point as values (mean, low, high) and as drawing positions (x, y, and the ends of its range). */
export type Shown = { run: ProgressRun; index: number; x: number; y: number; yLow: number | null; yHigh: number | null; mean: number; low: number | null; high: number | null; comparable: boolean };
/** The points of one panel for one method, and the lines between them. A line never crosses a break. */
export function series(runs: ProgressRun[], method: Method, measure: Measure, box: Box = BOX) {
  const x = timeScale(runs, box);
  const shown: Shown[] = [];
  runs.forEach((run, index) => {
    const r = run.metrics.held_out[method][measure];
    if (r.mean == null) return;
    shown.push({
      run, index, x: x(run.at), y: valueScale(r.mean, box), yLow: r.low == null ? null : valueScale(r.low, box), yHigh: r.high == null ? null : valueScale(r.high, box),
      mean: r.mean, low: r.low, high: r.high, comparable: run.config.run.comparable,
    });
  });
  const lines: Shown[][] = [];
  shown.forEach((p, k) => {
    const before = shown[k - 1];
    if (before && before.index === p.index - 1 && joins(before.run, p.run)) lines[lines.length - 1].push(p);
    else lines.push([p]);
  });
  return { points: shown, lines: lines.filter((l) => l.length > 1) };
}

/** The one sentence under a panel, from the latest run and its change. Better is said only when the whole range is above zero. */
export function verdict(runs: ProgressRun[]): string {
  if (!runs.length) return "Nothing has been measured yet.";
  const latest = runs[runs.length - 1];
  if (!latest.config.run.comparable) return `The latest run is not compared with others, because ${latest.config.run.missing} ${latest.config.run.missing === 1 ? "book" : "books"} of its test set ${latest.config.run.missing === 1 ? "is" : "are"} missing.`;
  if (latest.config.run.comparable_with.first == null) return "This is the baseline. Later runs of the same test set will be compared with it.";
  const change = latest.metrics.paired?.first;
  if (!change || !("held_out" in change)) return "This run is not compared with the baseline.";
  const c = change.held_out.hybrid["ndcg@10"];
  const detail = `Hybrid nDCG@10 changed by ${signed(c.difference ?? 0)}, 95% range ${span(c.low, c.high)}.`;
  if (c.verdict === "better") return `Better since the baseline. ${detail}`;
  if (c.verdict === "worse") return `Worse since the baseline. ${detail}`;
  if (c.verdict === "no clear difference") return `No clear difference since the baseline. ${detail}`;
  return "Too few books to judge a change since the baseline.";
}

/** Every number, one row for each run, half and method, as the table shows them. */
export function rows(runs: ProgressRun[]) {
  return runs.flatMap((run) => (["held_out", "development"] as Half[]).flatMap((half) => METHODS.map(([method, name]) => {
    const versus = (key: "first" | "previous") => {
      const p = run.metrics.paired?.[key];
      if (!p || !("held_out" in p)) return "not compared";
      const c = p[half][method]["ndcg@10"];
      return c.difference == null ? "not compared" : `${signed(c.difference)}, range ${span(c.low, c.high)}, ${c.verdict}`;
    };
    const range = (m: Measure) => {
      const r = run.metrics[half][method][m];
      return r.mean == null ? "none yet" : `${three(r.mean)} (${span(r.low, r.high)})`;
    };
    return {
      key: `${run.id}-${half}-${method}`,
      when: `${dateText(run.at)}, version ${run.config.app}`,
      set: shortHash(run.config.set.hash),
      books: `${run.config.run.books_present} of ${run.config.set.books}`,
      questions: run.config.halves[half],
      half: HALF_NAMES[half],
      method: name,
      ndcg: range("ndcg@10"), recall: range("recall@10"), mrr: range("mrr@10"),
      first: versus("first"), previous: versus("previous"),
      comparable: run.config.run.comparable,
    };
  })));
}

/** The text that a screen reader and a tooltip give for one point. */
export function tip(p: Shown, method: Method, measure: Measure) {
  const name = PANELS.find((x) => x.key === measure)?.axis ?? measure;
  return `${METHODS.find(([m]) => m === method)?.[1] ?? method}, ${dateText(p.run.at)}, version ${p.run.config.app}: ${name} ${three(p.mean)}, 95% range ${span(p.low, p.high)}${p.comparable ? "" : ". Not compared with others, books missing"}`;
}
