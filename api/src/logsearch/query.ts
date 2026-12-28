// The search box, turned into an OpenSearch request. Pure: no network, so the tests check the request itself.
// A user's words never reach query_string. Each word is matched as text and, when it looks like an id, as an exact id.
// Filters such as `level:error` are whitelisted by name, so a word the box does not know stays a word.

/** The keyword and text fields the request may name. The index template lists the same fields, and a test checks that. */
export const TEXT_FIELDS = ["event^3", "detail^2", "text", "err.message^2", "code.text^2", "err.type", "route.text", "err.stack"] as const;

/** How much an exact keyword counts against a text match. Chosen by the relevance test, which reports both versions. */
export const KEYWORD_BOOST = 3;

/** Keyword fields that a word may equal, in any letter case, such as `worker`, `error` or `search_passages`. */
export const KEYWORDS = ["request_id", "run_id", "trace_id", "document_id", "code", "service", "component", "level", "stage", "tool", "client", "purpose", "route", "model", "outcome", "kind", "job", "method"] as const;

/** What `key:value` means in the box. The value is matched exactly, never as text. */
export const FILTERS: Record<string, string> = {
  level: "level", service: "service", event: "event.raw", code: "code", route: "route", component: "component",
  request: "request_id", run: "run_id", trace: "trace_id", document: "document_id", doc: "document_id",
  client: "client", outcome: "outcome", method: "method", stage: "stage", source: "source",
};

export const RANGES: Record<string, number | null> = { "1h": 3_600_000, "6h": 21_600_000, "24h": 86_400_000, "7d": 604_800_000, all: null };
export const SORTS = ["newest", "oldest", "best"] as const;
export type Sort = (typeof SORTS)[number];
const MAX_WORDS = 12, MAX_VALUE = 200, MAX_PHRASE = 120, MAX_SIZE = 200, DEFAULT_SIZE = 50;

export type Parsed = {
  words: string[];
  phrases: string[];
  filters: { field: string; key: string; value: string }[];
};

/** Splits the box into words, "phrases" and key:value filters. Anything that is not a known filter is a word. */
export function parseQuery(q: string): Parsed {
  const out: Parsed = { words: [], phrases: [], filters: [] };
  for (const m of q.matchAll(/"([^"]*)"|(\S+)/g)) {
    if (m[1] !== undefined) {
      const phrase = m[1].trim().slice(0, MAX_PHRASE);
      if (phrase) out.phrases.push(phrase);
      continue;
    }
    const token = m[2];
    const colon = /^([a-z_]+):(.+)$/.exec(token);
    if (colon && FILTERS[colon[1]]) {
      out.filters.push({ field: FILTERS[colon[1]], key: colon[1], value: colon[2].replace(/^"|"$/g, "").slice(0, MAX_VALUE) });
    } else if (out.words.length < MAX_WORDS) {
      out.words.push(token.slice(0, MAX_VALUE));
    }
  }
  return out;
}

/** The clause for one word: any text field, or an exact keyword in any case, so `3f9a1c0be247` finds its request, `error` finds the errors and `MODEL_TIMEOUT` finds its code. */
export function wordClause(word: string) {
  const variants = [...new Set([word, word.toLowerCase(), word.toUpperCase()])];
  return {
    bool: {
      should: [
        { multi_match: { query: word, fields: [...TEXT_FIELDS], type: "best_fields", tie_breaker: 0.3 } },
        // An exact keyword is strong evidence, and a term query scores a flat amount, so it is boosted above text matches.
        ...KEYWORDS.map((field) => ({ terms: { [field]: variants, boost: KEYWORD_BOOST } })),
      ],
      minimum_should_match: 1,
    },
  };
}

/** A quoted phrase must appear as written, in the event, the detail or the error message. */
export function phraseClause(phrase: string) {
  return { multi_match: { query: phrase, fields: ["event^3", "detail^2", "err.message^2"], type: "phrase" } };
}

/** The time window: a preset, or only lines after `since` when the page is live. Presets are measured back from `now`. */
export function windowOf(range: string, now: number, days: number, since?: string) {
  if (since) return { gte: since, lte: new Date(now).toISOString() };
  const span = RANGES[range];
  const back = span === undefined ? undefined : span === null ? days * 86_400_000 : span;
  if (back === undefined) throw new QueryError("That time range is not one of the choices.");
  return { gte: new Date(now - back).toISOString(), lte: new Date(now).toISOString() };
}

/** A histogram bucket that keeps the chart readable: about 60 bars at most for each range. */
export function intervalFor(from: string, to: string): string {
  const span = Date.parse(to) - Date.parse(from);
  if (span <= 3_600_000) return "1m";
  if (span <= 21_600_000) return "5m";
  if (span <= 86_400_000) return "30m";
  if (span <= 604_800_000) return "6h";
  return "1d";
}

export class QueryError extends Error {}

/** The search_after cursor: the sort values of the last hit, as opaque text that the page sends back. */
export function encodeCursor(values: (number | string)[]): string {
  return Buffer.from(JSON.stringify(values)).toString("base64url");
}

export function decodeCursor(text: string, length: number): (number | string)[] {
  let values: unknown;
  try { values = JSON.parse(Buffer.from(text, "base64url").toString("utf8")); } catch { throw new QueryError("The page is out of date. Search again."); }
  if (!Array.isArray(values) || values.length !== length || !values.every((v) => typeof v === "number" || typeof v === "string"))
    throw new QueryError("The page is out of date. Search again.");
  return values as (number | string)[];
}

export type SearchInput = { q: string; range: string; sort: Sort; after?: string; size?: number; since?: string };

/** seq is missing from indices made before it was added, and OpenSearch would fail a sort on it there. This tells it the type,
 *  and gives those lines 0, so a page cursor never holds a null. */
const SEQ = { unmapped_type: "long", missing: 0 } as const;

/** The request for `_search`. The sort ends with seq, which is unique for each line, so paging never skips or repeats a line. */
export function buildSearch(input: SearchInput, now: number, days: number) {
  const parsed = parseQuery(input.q);
  const window = windowOf(input.range, now, days, input.since);
  const filter: object[] = [{ range: { ts: window } }, ...parsed.filters.map((f) => ({ term: { [f.field]: f.value } }))];
  const must = [...parsed.words.map(wordClause), ...parsed.phrases.map(phraseClause)];
  const sortKeys = input.sort === "best"
    ? [{ _score: { order: "desc" } }, { ts: { order: "desc" } }, { seq: { ...SEQ, order: "desc" } }]
    : input.sort === "oldest" ? [{ ts: { order: "asc" } }, { seq: { ...SEQ, order: "asc" } }] : [{ ts: { order: "desc" } }, { seq: { ...SEQ, order: "desc" } }];
  const size = Math.min(Math.max(Number(input.size) || DEFAULT_SIZE, 1), MAX_SIZE);
  const body = {
    size,
    track_total_hits: 10_000,
    query: { bool: { filter, must } },
    sort: sortKeys,
    ...(input.after ? { search_after: decodeCursor(input.after, sortKeys.length) } : {}),
    highlight: {
      pre_tags: ["\u0002"], post_tags: ["\u0003"], require_field_match: false,
      fields: { detail: { number_of_fragments: 1, fragment_size: 200 }, "err.message": { number_of_fragments: 1, fragment_size: 200 }, event: { number_of_fragments: 0 } },
    },
    aggs: {
      levels: { terms: { field: "level", size: 6 } },
      services: { terms: { field: "service", size: 10 } },
      codes: { terms: { field: "code", size: 8 } },
      histogram: {
        date_histogram: { field: "ts", fixed_interval: intervalFor(window.gte, window.lte), min_doc_count: 0 },
        aggs: { levels: { terms: { field: "level", size: 6 } } },
      },
    },
  };
  return { body, window, interval: intervalFor(window.gte, window.lte) };
}

/** The lines around one line: every service, half a minute either side, in time order. */
export function buildAround(ts: string) {
  const at = Date.parse(ts);
  return {
    size: 80,
    query: { bool: { filter: [{ range: { ts: { gte: new Date(at - 30_000).toISOString(), lte: new Date(at + 30_000).toISOString() } } }] } },
    sort: [{ ts: { order: "asc" } }, { seq: { ...SEQ, order: "asc" } }],
  };
}
