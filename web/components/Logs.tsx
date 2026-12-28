"use client";
// The Logs page: one search box for the service logs, with facets, a histogram by level, dense rows and a view of one line.
// The box is read by the server, so the page only shows what it is told. Every number comes from the api.
import { useRouter, useSearchParams } from "next/navigation";
import { Fragment, useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { api } from "@/lib";
import { Icon } from "./Icon";
import { Problem, useApi } from "./ui";
import css from "./Logs.module.css";

type Bucket = { key: string; count: number };
type Line = { id: string; ts: string; level: string; service: string; event: string; detail: string; text: string; source: string; approx: boolean; method: string | null; status: number | null; code: string | null; request_id: string | null; run_id: string | null; document_id: string | null; route: string | null; highlight: Record<string, string[]>; score: number | null; sort: (number | string)[] };
type Result = {
  total: number; relation: string; took_ms: number; lines: Line[];
  facets: { levels: Bucket[]; services: Bucket[]; codes: Bucket[] };
  histogram: { interval: string; buckets: { t: string; total: number; levels: Bucket[] }[] };
  next: string | null; window: { gte: string; lte: string }; note?: string;
  query: { words: string[]; phrases: string[]; filters: { field: string; key: string; value: string }[] };
};
type Source = { sent: number; rejected: number; too_old: number; withheld: number; dropped: Record<string, number>; last_line: string; last_sent: string };
type Shipper = { state: "unknown" | "stopped" | "waiting" | "behind" | "current"; detail: string; behind_seconds: number | null; pending_bytes?: number; newest_shipped?: string; last_ok_at?: string; sources?: Record<string, Source> };
type Status = { enabled: boolean; days: number; opensearch: { state: "off" | "up" | "down"; version: string | null; detail: string; count: number | null }; shipper: Shipper | null; checked_at: string };
type Detail = { line: Record<string, unknown> & { id: string }; around: Line[] };

const RANGES = [["1h", "1 hour"], ["6h", "6 hours"], ["24h", "24 hours"], ["7d", "7 days"], ["all", "All kept"]] as const;
const SORTS = [["newest", "Newest first"], ["oldest", "Oldest first"], ["best", "Best match"]] as const;
const LEVEL_TONE: Record<string, string> = { error: "error", warning: "warning", info: "info", debug: "debug" };
const MARK_OPEN = "\u0002", MARK_CLOSE = "\u0003";
const LIVE_MS = 3000;

/** The time as it is on this computer, with milliseconds. A day other than today is named too. */
function when(ts: string) {
  const d = new Date(ts);
  const same = d.toDateString() === new Date().toDateString();
  const clock = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
  return { clock: `${clock}.${String(d.getMilliseconds()).padStart(3, "0")}`, day: same ? "" : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" }) };
}

/** A day and a minute, for the ends of the histogram, where the day tells yesterday from today. */
function stamp(ts: string) {
  const d = new Date(ts);
  return `${d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })} ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false })}`;
}

/** Text with the matched words marked. The marks are control characters from the server, so nothing is read as markup. */
function Marked({ text }: { text: string }) {
  const parts = text.split(new RegExp(`(${MARK_OPEN}[^${MARK_CLOSE}]*${MARK_CLOSE})`));
  return <>{parts.map((p, i) => (p.startsWith(MARK_OPEN) ? <mark key={i}>{p.slice(1, -1)}</mark> : <Fragment key={i}>{p.replace(/[\u0002\u0003]/g, "")}</Fragment>))}</>;
}

/** The search box as the server reads it, with each filter as a chip that can be removed. */
function queryText(parts: { words: string[]; phrases: string[]; filters: { key: string; value: string }[] }) {
  return [...parts.filters.map((f) => `${f.key}:${f.value}`), ...parts.phrases.map((p) => `"${p}"`), ...parts.words].join(" ");
}

export function LogSearch() {
  const params = useSearchParams(), router = useRouter();
  const q = params.get("q") ?? "", range = params.get("range") ?? "24h", sort = params.get("sort") ?? "newest";
  const [draft, setDraft] = useState(q);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [more, setMore] = useState(false);
  const [live, setLive] = useState(false);
  const [fresh, setFresh] = useState(0);
  const [picked, setPicked] = useState<string | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [detailError, setDetailError] = useState("");
  const status = useApi<Status>("/logs/status");
  const box = useRef<HTMLInputElement>(null);
  const seen = useRef(new Set<string>());
  const go = useCallback((next: Record<string, string>) => {
    const p = new URLSearchParams({ q, range, sort, ...next });
    for (const [k, v] of [...p]) if (!v) p.delete(k);
    router.replace(`/logs?${p}`, { scroll: false });
  }, [q, range, sort, router]);

  // The first page for each new search. The box, the range and the order are all in the address.
  useEffect(() => {
    let current = true;
    setBusy(true); setError(""); setDetail(null); setPicked(null); setFresh(0);
    api<Result>(`/logs/search?${new URLSearchParams({ q, range, sort, size: "50" })}`).then((r) => {
      if (!current) return;
      setResult(r); setMore(false);
      seen.current = new Set(r.lines.map((l) => l.id));
    }, (e) => current && (setError(e.message), setResult(null))).finally(() => current && setBusy(false));
    return () => { current = false; };
  }, [q, range, sort]);

  useEffect(() => setDraft(q), [q]);

  // Live mode asks only for lines newer than the newest one shown, and puts them on top. It needs the newest order.
  useEffect(() => {
    if (!live || sort !== "newest" || !result?.lines[0]) return;
    const since = result.lines[0].ts;
    const t = setInterval(async () => {
      try {
        const r = await api<Result>(`/logs/search?${new URLSearchParams({ q, range, sort, size: "200", since })}`);
        const news = r.lines.filter((l) => !seen.current.has(l.id));
        if (!news.length) return;
        news.forEach((l) => seen.current.add(l.id));
        setResult((cur) => (cur ? { ...cur, lines: [...news, ...cur.lines], total: cur.total + news.length } : cur));
        setFresh((n) => n + news.length);
      } catch { /* the next tick tries again; the status line says what is wrong */ }
    }, LIVE_MS);
    return () => clearInterval(t);
  }, [live, sort, q, range, result?.lines[0]?.ts]);

  // A slash from anywhere outside a field moves the cursor into the box, as in the other pages.
  useEffect(() => {
    const k = (e: globalThis.KeyboardEvent) => { if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test((e.target as HTMLElement).tagName)) { e.preventDefault(); box.current?.focus(); } };
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, []);

  async function loadMore() {
    if (!result?.next) return;
    setMore(true);
    try {
      const r = await api<Result>(`/logs/search?${new URLSearchParams({ q, range, sort, size: "50", after: result.next })}`);
      r.lines.forEach((l) => seen.current.add(l.id));
      setResult((cur) => (cur ? { ...cur, lines: [...cur.lines, ...r.lines], next: r.next } : cur));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setMore(false);
    }
  }

  async function open(id: string) {
    if (picked === id) { setPicked(null); setDetail(null); return; }
    setPicked(id); setDetail(null); setDetailError("");
    try { setDetail(await api<Detail>(`/logs/line?id=${id}`)); } catch (e) { setDetailError((e as Error).message); }
  }

  /** Arrow keys move between the rows, as in a list of results. */
  function rowKeys(e: KeyboardEvent<HTMLOListElement>) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const rows = [...e.currentTarget.querySelectorAll<HTMLButtonElement>("button[data-row]")];
    const at = rows.indexOf(document.activeElement as HTMLButtonElement);
    if (at < 0) return;
    e.preventDefault();
    rows[Math.min(rows.length - 1, Math.max(0, at + (e.key === "ArrowDown" ? 1 : -1)))]?.focus();
  }

  const s = status.data;
  const off = s && !s.enabled;
  const parts = result?.query;
  const filterCount = parts ? parts.filters.length : 0;
  const maxBucket = Math.max(1, ...(result?.histogram.buckets.map((b) => b.total) ?? [1]));

  return (
    <div className={css.logs}>
      <header className={css.head}>
        <h1>Logs</h1>
        <StatusLine s={s} error={status.error} />
      </header>
      {s?.shipper?.sources && <SourcesTable sources={s.shipper.sources} />}

      {off ? (
        <p className={css.notice}>Log search is off. Set <code>LOG_SEARCH=on</code> in .env and start the ship-logs service. The services keep writing their logs to their files either way.</p>
      ) : (
        <>
          <form role="search" className={css.search} onSubmit={(e) => { e.preventDefault(); go({ q: draft.trim() }); }}>
            <Icon name="search" />
            <input ref={box} type="search" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Words, or level:error service:worker request:3f9a…" aria-label="Search the logs" autoComplete="off" spellCheck={false} autoCapitalize="off" onKeyDown={(e) => { if (e.key === "Escape") { setDraft(q); } }} />
            <button>Search</button>
          </form>
          <p className={css.hint}>Words match anywhere. Use quotes for a phrase, and key:value for an exact value: level, service, event, code, route, component, request, run, trace, doc, client. Press / to search from anywhere.</p>

          <div className={css.bar}>
            <div className={css.group} role="group" aria-label="Time range">
              {RANGES.map(([v, label]) => <button key={v} aria-pressed={range === v} onClick={() => go({ range: v })}>{label}</button>)}
            </div>
            <label className={css.sort}>Order <select value={sort} onChange={(e) => go({ sort: e.target.value })}>{SORTS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}</select></label>
            <button className={css.live} aria-pressed={live} disabled={sort !== "newest"} onClick={() => setLive(!live)} title={sort !== "newest" ? "Live follows the newest first. Choose Newest first to follow." : undefined}>
              <span className={live ? css.dot : css.still} aria-hidden /> {live ? "Live" : "Follow live"}
            </button>
            {result && <span className={css.took}>{result.took_ms} ms</span>}
          </div>

          {parts && (parts.words.length + parts.phrases.length + filterCount > 0) && (
            <ul className={css.chips} aria-label="The search, as it was read">
              {parts.filters.map((f) => <li key={`${f.key}${f.value}`}><button onClick={() => go({ q: queryText({ ...parts, filters: parts.filters.filter((x) => x !== f) }) })} aria-label={`Remove ${f.key} ${f.value}`}>{f.key}: {f.value} <span aria-hidden>×</span></button></li>)}
              {parts.phrases.map((p) => <li key={p}><button onClick={() => go({ q: queryText({ ...parts, phrases: parts.phrases.filter((x) => x !== p) }) })} aria-label={`Remove the phrase ${p}`}>&ldquo;{p}&rdquo; <span aria-hidden>×</span></button></li>)}
              {parts.words.map((w) => <li key={w}><button onClick={() => go({ q: queryText({ ...parts, words: parts.words.filter((x) => x !== w) }) })} aria-label={`Remove ${w}`}>{w} <span aria-hidden>×</span></button></li>)}
            </ul>
          )}

          <Problem text={error} />
          {s && s.opensearch.state === "down" && <p className={css.notice} role="status">{s.opensearch.detail} The logs are kept in their files, and search returns when OpenSearch does.</p>}

          <div className={css.body}>
            <aside className={css.facets} aria-label="Narrow the results">
              <Facet title="Level" items={result?.facets.levels} active={parts?.filters} field="level" go={(v) => go({ q: `${q} level:${v}`.trim() })} />
              <Facet title="Service" items={result?.facets.services} active={parts?.filters} field="service" go={(v) => go({ q: `${q} service:${v}`.trim() })} />
              <Facet title="Code" items={result?.facets.codes} active={parts?.filters} field="code" go={(v) => go({ q: `${q} code:${v}`.trim() })} />
            </aside>

            <section className={css.main} aria-label="Results">
              {result && result.histogram.buckets.length > 0 && (
                <figure className={css.hist}>
                  <div className={css.bars} role="img" aria-label={`Lines over time, by level. The busiest time has ${maxBucket} lines.`}>
                    {result.histogram.buckets.map((b) => (
                      <div key={b.t} className={css.col} title={`${stamp(b.t)}: ${b.total} lines`} style={{ height: `${(b.total / maxBucket) * 100}%` }}>
                        {b.levels.map((l) => <i key={l.key} className={css[LEVEL_TONE[l.key] ?? "info"]} style={{ flexGrow: l.count }} />)}
                      </div>
                    ))}
                  </div>
                  <figcaption className={css.axis}><span>{stamp(result.window.gte)}</span><span>{result.histogram.interval} buckets</span><span>{stamp(result.window.lte)}</span></figcaption>
                </figure>
              )}

              <p className={css.count} role="status" aria-live="polite">
                {busy ? "Searching…" : result ? (
                  <>{result.total.toLocaleString("en-GB")}{result.relation === "gte" ? " or more" : ""} {result.total === 1 ? "line" : "lines"}{q && " found"}{fresh > 0 && <> · <b>{fresh} new</b></>}</>
                ) : ""}
              </p>
              {result?.note && <p className={css.empty}>{result.note}</p>}
              {result && result.lines.length === 0 && !result.note && <p className={css.empty}>No line matched. Try fewer words, or choose All kept for the time range.</p>}

              <ol className={css.rows} onKeyDown={rowKeys} aria-label="Lines">
                {result?.lines.map((l) => {
                  const t = when(l.ts);
                  const expanded = picked === l.id;
                  return (
                    <li key={l.id} className={css.item}>
                      <button data-row aria-expanded={expanded} aria-controls={`line-${l.id}`} className={css.row} onClick={() => open(l.id)}>
                        <span className={css.time} title={l.approx ? "Approximate: the line has no time of its own, so this is the time of the line before it" : undefined}>{t.day && <small>{t.day}</small>}{l.approx ? "~" : ""}{t.clock}</span>
                        <span className={`${css.level} ${css[LEVEL_TONE[l.level] ?? "info"]}`}>{l.level || "?"}</span>
                        <span className={css.service}>{l.service}</span>
                        <span className={css.text}><span className={css.event}>{l.event}</span>{(l.detail || l.text) && <span className={css.detail}><Marked text={l.highlight.text?.[0] ?? l.highlight.detail?.[0] ?? (l.text || l.detail)} /></span>}{l.highlight["err.message"] && <span className={css.detail}><Marked text={l.highlight["err.message"][0]} /></span>}</span>
                        {l.code && <span className={css.code}>{l.code}</span>}
                      </button>
                      {expanded && <div id={`line-${l.id}`} className={css.open}><LineView d={detail} error={detailError} onSearch={(next) => go(next)} /></div>}
                    </li>
                  );
                })}
              </ol>
              {result?.next && <button className={css.more} onClick={loadMore} disabled={more}>{more ? "Loading" : "Older lines"}</button>}
            </section>
          </div>
        </>
      )}
    </div>
  );
}

/** A facet is a list of the values in the results. Choosing one adds it to the search, and the count is the number in these results. */
function Facet({ title, items, active, field, go }: { title: string; items?: Bucket[]; active?: { field: string; value: string }[]; field: string; go: (value: string) => void }) {
  return (
    <details open className={css.facet}>
      <summary>{title}</summary>
      {!items ? <p className={css.quiet}>…</p> : items.length === 0 ? <p className={css.quiet}>None</p> : (
        <ul>{items.map((b) => {
          const on = !!active?.some((f) => f.field === field && f.value === b.key);
          return <li key={b.key}><button aria-pressed={on} onClick={() => go(b.key)} disabled={on}><span>{b.key}</span><span className={css.quiet}>{b.count.toLocaleString("en-GB")}</span></button></li>;
        })}</ul>
      )}
    </details>
  );
}

/** One line in full, and the things that can be asked of it: the same request, document or run, and the lines around it. */
function LineView({ d, error, onSearch }: { d: Detail | null; error: string; onSearch: (next: Record<string, string>) => void }) {
  if (error) return <Problem text={error} />;
  if (!d) return <p className={css.quiet}>Loading the line…</p>;
  const l = d.line as Record<string, unknown>;
  const keys = Object.keys(l).filter((k) => k !== "id").sort((a, b) => order(a) - order(b) || a.localeCompare(b));
  const ask = (label: string, value: unknown, next: (v: string) => Record<string, string>) => value ? <button onClick={() => onSearch(next(String(value)))}>{label}</button> : null;
  return (
    <div className={css.detail}>
      <div className={css.asks}>
        {ask("Same request", l.request_id, (v) => ({ q: `request:${v}`, sort: "oldest" }))}
        {ask("Same document", l.document_id, (v) => ({ q: `doc:${v}`, sort: "oldest" }))}
        {ask("Same run", l.run_id, (v) => ({ q: `run:${v}`, sort: "oldest" }))}
        {ask("Same trace", l.trace_id, (v) => ({ q: `trace:${v}`, sort: "oldest" }))}
        {ask("Same code", l.code, (v) => ({ q: `code:${v}`, sort: "newest" }))}
      </div>
      <dl>
        {keys.map((k) => <Fragment key={k}><dt>{k}</dt><dd>{typeof l[k] === "object" ? JSON.stringify(l[k]) : String(l[k])}</dd></Fragment>)}
      </dl>
      {d.around.length > 1 && (
        <>
          <h3>Within half a minute, every service</h3>
          <ol className={css.around}>{d.around.map((x) => <li key={x.id} className={x.id === l.id ? css.here : undefined}><span className={css.time}>{when(x.ts).clock}</span><span className={`${css.level} ${css[LEVEL_TONE[x.level] ?? "info"]}`}>{x.level}</span><span className={css.service}>{x.service}</span><span className={css.event}>{x.event}</span></li>)}</ol>
        </>
      )}
    </div>
  );
}

const ORDER = ["ts", "level", "service", "event", "detail", "code", "route", "request_id", "run_id", "trace_id", "document_id"];
const order = (k: string) => (ORDER.includes(k) ? ORDER.indexOf(k) : ORDER.length);

/** Per source: what was last read and sent, how much was sent, what was dropped and why. Dropped counts are lines that were read and not stored. */
function SourcesTable({ sources }: { sources: Record<string, Source> }) {
  const names = Object.keys(sources).sort();
  return (
    <details className={css.sources}>
      <summary>Sources</summary>
      <div className={css.tableWrap}>
        <table>
          <thead><tr><th>Source</th><th>Last line seen</th><th>Last line sent</th><th>Sent</th><th>Too old</th><th>Text kept back</th><th>Dropped, by reason</th></tr></thead>
          <tbody>
            {names.map((n) => {
              const v = sources[n];
              const dropped = Object.entries(v.dropped).filter(([, c]) => c > 0).map(([r, c]) => `${r} ${c.toLocaleString("en-GB")}`).join(", ");
              return (
                <tr key={n}>
                  <th scope="row">{n}</th>
                  <td>{v.last_line ? stamp(v.last_line) : "none yet"}</td>
                  <td>{v.last_sent ? stamp(v.last_sent) : "none yet"}</td>
                  <td>{v.sent.toLocaleString("en-GB")}</td>
                  <td>{v.too_old.toLocaleString("en-GB")}</td>
                  <td>{v.withheld.toLocaleString("en-GB")}</td>
                  <td>{dropped || "none"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </details>
  );
}

/** Whether the logs are being searched, and how far behind the newest lines are. Said in words, never as a bare number. */
function StatusLine({ s, error }: { s: Status | null; error: string }) {
  if (error && !s) return <p className={css.quiet} role="status">The Logs status can not be read. {error}</p>;
  if (!s) return null;
  if (!s.enabled) return <p className={css.quiet}>Off. Searching the logs needs LOG_SEARCH=on.</p>;
  const sh = s.shipper;
  const kept = s.opensearch.count != null ? `${s.opensearch.count.toLocaleString("en-GB")} lines stored, the last ${s.days} days. ` : "";
  const newest = sh?.newest_shipped ? `Newest line written ${stamp(sh.newest_shipped)}. ` : "";
  if (s.opensearch.state === "down") return <p className={css.quiet} role="status">OpenSearch is not answering.</p>;
  if (!sh) return <p className={css.quiet}>{kept}</p>;
  if (sh.state === "current") return <p className={css.quiet}>{kept}{newest}Every line written so far has been sent.</p>;
  return <p className={css.warn} role="status">{sh.state === "behind" ? `Behind by ${Math.round((sh.behind_seconds ?? 0) / 60)} minutes. ` : ""}{sh.detail} {kept}{newest}</p>;
}
