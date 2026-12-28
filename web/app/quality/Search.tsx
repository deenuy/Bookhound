"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { CAUSE_NAMES, DEFINE, millis, of, plural, queryState, share, when, type Quality } from "./model";
import { Badge, Dev, Stat } from "./parts";
import { QueryLink } from "./Overview";

type Key = "query" | "n" | "clicks" | "results" | "last";

/** The search figures for the last 30 days, each with its count. */
export function SearchPerformance({ q }: { q: Quality }) {
  const s = q.search;
  if (!s.searches) return <p className="quiet">No searches in the last 30 days.</p>;
  return (
    <dl className="qp-stats qp-six">
      <Stat name="Searches" value={s.searches.toLocaleString()} note={DEFINE.searches} />
      <Stat name="Click-through rate" value={share(s.clicks, s.searches)} sub={`${of(s.clicks, s.searches)} led to a click`} note={DEFINE.clickThrough} />
      <Stat name="Zero-result rate" value={share(s.zero, s.searches)} sub={`${of(s.zero, s.searches)} found nothing`} note={DEFINE.zeroResults} />
      <Stat name="Click rank score" value={s.click_mrr == null ? "none yet" : s.click_mrr.toFixed(2)} note={DEFINE.clickRank} />
      <Stat name="Typical response time" value={millis(s.p50)} note={DEFINE.typical} />
      <Stat name="Slowest 5%" value={millis(s.p95)} note={DEFINE.slowest} />
    </dl>
  );
}

/** Every query searched in the period, most searched first. Each column sorts, and the header says which way. */
export function QueryDiagnostics({ q }: { q: Quality }) {
  const [sort, setSort] = useState<{ key: Key; dir: 1 | -1 }>({ key: "n", dir: -1 });
  const rows = useMemo(() => {
    const value = (r: Quality["queries"][number]) => (sort.key === "query" ? r.query : sort.key === "last" ? r.last : r[sort.key]);
    return [...q.queries].sort((a, b) => {
      const x = value(a), y = value(b);
      return (x < y ? -1 : x > y ? 1 : 0) * sort.dir;
    });
  }, [q.queries, sort]);
  if (!rows.length) return <p className="quiet">No queries in the last 30 days.</p>;
  const head = (key: Key, name: string) => (
    <th scope="col" aria-sort={sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button type="button" className="qp-sort" onClick={() => setSort({ key, dir: sort.key === key ? (sort.dir === 1 ? -1 : 1) : key === "query" ? 1 : -1 })}>
        {name}{sort.key === key && <span aria-hidden> {sort.dir === 1 ? "▲" : "▼"}</span>}
      </button>
    </th>
  );
  return (
    <div className="qp-scroll">
      <table>
        <thead><tr>{head("query", "Query")}{head("n", "Searches")}{head("clicks", "Clicked")}{head("results", "Most results")}{head("last", "Last searched")}<th scope="col">Result</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.query}>
              <th scope="row" className="qp-query-cell"><Link href={`/search?q=${encodeURIComponent(r.query)}`}>{r.query}</Link></th>
              <td className="qp-num">{r.n.toLocaleString()}</td>
              <td className="qp-num">{r.clicks.toLocaleString()}</td>
              <td className="qp-num">{r.results.toLocaleString()}</td>
              <td>{when(r.last)}</td>
              <td><Badge tone={r.results === 0 ? "warn" : "none"}>{queryState(r)}</Badge></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The searches that never led to a click. The list is for looking, not for judging: some are answered by the first page. */
export function SearchesWithoutClicks({ q }: { q: Quality }) {
  return (
    <section id="searches-without-clicks" aria-labelledby="qp-without-clicks-full">
      <h2 id="qp-without-clicks-full">Searches without clicks</h2>
      {q.missed.length === 0 ? <p className="quiet">No searches in the last 30 days went without a click.</p> : <>
        <ul className="qp-list">{q.missed.map((m) => <li key={m.query}><QueryLink query={m.query} results={m.results} /></li>)}</ul>
        <p className="quiet">Most searched first. A search with results and no click is not a failure by itself: the answer may be on the first page.</p>
      </>}
    </section>
  );
}

/** Reports from a reader who could not find a document, by the first step that lost it. Only the reader's own are counted. */
export function CannotFind({ q }: { q: Quality }) {
  const open = (r: Quality["reports"][number]) => r.reported - r.fixed;
  return (
    <section id="reports" aria-labelledby="qp-reports">
      <h2 id="qp-reports">Documents people could not find</h2>
      {q.reports.length === 0 ? <p className="quiet">No one has reported a document they could not find.</p> : <>
        <div className="qp-scroll">
          <table>
            <thead><tr><th scope="col">Cause</th><th scope="col">Reported</th><th scope="col">Open</th><th scope="col">Fixed</th></tr></thead>
            <tbody>{q.reports.map((r) => <tr key={r.cause}><th scope="row">{CAUSE_NAMES[r.cause] ?? r.cause}</th><td className="qp-num">{r.reported.toLocaleString()}</td><td className="qp-num">{open(r).toLocaleString()}</td><td className="qp-num">{r.fixed.toLocaleString()}</td></tr>)}</tbody>
          </table>
        </div>
        <p className="quiet">{plural(q.reports.reduce((a, r) => a + open(r), 0), "report")} still open. The largest open cause is the next thing to work on. A report closes once search finds the document on its first page.</p>
        <Dev><p>Run <code>uv run bookhound eval reports</code> after a change to close the reports that search now answers.</p></Dev>
      </>}
    </section>
  );
}
