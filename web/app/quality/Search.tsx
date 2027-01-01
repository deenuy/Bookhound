"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { CAUSE_NAMES, DEFINE, ENOUGH, figure, leftOut, millis, mixedMissed, plural, queryState, type Quality } from "./model";
import { Age } from "@/components/Tip";
import { Asked, Badge, Card, Dev, Stat } from "./parts";
import { Icon } from "@/components/Icon";

type Key = "query" | "n" | "clicks" | "results" | "last";

/** The search figures for the last 30 days, each with its count. */
export function SearchPerformance({ q }: { q: Quality }) {
  const s = q.search;
  if (!s.searches) return <Card id="performance" title="Search performance" side="Last 30 days"><p className="quiet">No searches in the last 30 days, so there is nothing to measure yet.</p></Card>;
  const few = s.searches < ENOUGH ? `Needs ${ENOUGH} searches` : undefined;
  return (
    <Card id="performance" title="Search performance" side="Last 30 days"><dl className="qp-stats qp-six">
      <Stat name="Searches" value={s.searches.toLocaleString()} sub={leftOut(s.left_out)} note={DEFINE.searches} />
      <Stat name="Click-through rate" {...figure(s.clicks, s.searches, "led to a click")} note={DEFINE.clickThrough} />
      <Stat name="Zero-result rate" {...figure(s.zero, s.searches, "found nothing")} note={DEFINE.zeroResults} />
      <Stat name="Click rank score" value={s.click_mrr == null || few ? "none yet" : s.click_mrr.toFixed(2)} sub={few} note={DEFINE.clickRank} />
      <Stat name="Typical response time" value={millis(s.p50)} note={DEFINE.typical} />
      <Stat name="Slowest 5%" value={few ? "none yet" : millis(s.p95)} sub={few} note={DEFINE.slowest} />
    </dl></Card>
  );
}

/** Every query searched in the period, most searched first. The sort row picks the order; the headings say which column is sorted. */
export function QueryDiagnostics({ q }: { q: Quality }) {
  const [sort, setSort] = useState<{ key: Key; dir: 1 | -1 }>({ key: "n", dir: -1 });
  const rows = useMemo(() => {
    const value = (r: Quality["queries"][number]) => (sort.key === "query" ? r.query : sort.key === "last" ? r.last : r[sort.key]);
    return [...q.queries].sort((a, b) => {
      const x = value(a), y = value(b);
      return (x < y ? -1 : x > y ? 1 : 0) * sort.dir;
    });
  }, [q.queries, sort]);
  if (!rows.length) return null;
  const pick = (key: Key) => setSort({ key, dir: sort.key === key ? (sort.dir === 1 ? -1 : 1) : key === "query" ? 1 : -1 });
  const arrow = (key: Key) => (sort.key === key ? (sort.dir === 1 ? " ▲" : " ▼") : "");
  const heads: [Key, string][] = [["query", "Query"], ["n", "Searches"], ["clicks", "Clicked"], ["results", "Most results"], ["last", "Last searched"]];
  const sorted = (key: Key) => (sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none") as "ascending" | "descending" | "none";
  return (
    <Card id="queries" title="Queries" side="The ones you searched most, last 30 days">
      <div className="qp-sortbar" role="group" aria-label="Sort the queries by">
        <span className="quiet">Sort by</span>
        {heads.map(([key, name]) => (
          <button key={key} type="button" className="qp-sort" aria-pressed={sort.key === key} onClick={() => pick(key)}>{name}{arrow(key)}</button>
        ))}
      </div>
      <div className="qp-scroll">
        <table className="qp-stack">
          <thead>
            <tr>
              {heads.map(([key, name]) => <th key={key} scope="col" aria-sort={sorted(key)} className={key === "query" ? undefined : "qp-num"}>{name}</th>)}
              <th scope="col">Result</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.query}>
                <th scope="row" className="qp-query-cell"><Link href={`/search?q=${encodeURIComponent(r.query)}`}><Asked id={r.id} text={r.query} /></Link></th>
                <td className="qp-num" data-label="Searches">{r.n.toLocaleString()}</td>
                <td className="qp-num" data-label="Clicked">{r.clicks.toLocaleString()}</td>
                <td className="qp-num" data-label="Most results">{r.results.toLocaleString()}</td>
                <td className="qp-num" data-label="Last searched"><Age at={r.last} /></td>
                <td data-label="Result"><Badge tone={r.results === 0 ? "warn" : "none"}>{queryState(r)}</Badge></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/** One unclicked query. A search with no results is marked, and one with results is not called a failure. */
function QueryLink({ id, query, results }: { id: string; query: string; results: number }) {
  return (
    <Link href={`/search?q=${encodeURIComponent(query)}`} className="qp-row">
      <span className="qp-query"><Asked id={id} text={query} /></span>
      <span className="qp-end">{results === 0 ? <Badge tone="warn">No results</Badge> : <span className="qp-num">{results.toLocaleString()} results</span>}<Icon name="next" /></span>
    </Link>
  );
}

/** The searches that never led to a click. The list is for looking, not for judging: some are answered by the first page. */
export function SearchesWithoutClicks({ q }: { q: Quality }) {
  return (
    <Card id="searches-without-clicks" title="Searches without clicks">
      {q.missed.length === 0 ? <p className="quiet">No searches in the last 30 days went without a click.</p> : <>
        <ul className="qp-list">{mixedMissed(q.missed, Infinity).map((m) => <li key={m.query}><QueryLink id={m.id} query={m.query} results={m.results} /></li>)}</ul>
        <p className="quiet">No results first, then the most searched. A search with results and no click is not a failure by itself: the answer may be on the first page.</p>
      </>}
    </Card>
  );
}

/** Reports from a reader who could not find a document, by the first step that lost it. Only the reader's own are counted. */
export function CannotFind({ q }: { q: Quality }) {
  const open = (r: Quality["reports"][number]) => r.reported - r.fixed;
  return (
    <Card id="reports" title="Documents users couldn&rsquo;t find">
      {q.reports.length === 0 ? <p className="quiet">No one has reported a document they could not find.</p> : <>
        <div className="qp-scroll">
          <table className="qp-stack">
            <thead><tr><th scope="col">Cause</th><th scope="col" className="qp-num">Reported</th><th scope="col" className="qp-num">Open</th><th scope="col" className="qp-num">Fixed</th></tr></thead>
            <tbody>{q.reports.map((r) => <tr key={r.cause}><th scope="row">{CAUSE_NAMES[r.cause] ?? r.cause}</th><td className="qp-num" data-label="Reported">{r.reported.toLocaleString()}</td><td className="qp-num" data-label="Open">{open(r).toLocaleString()}</td><td className="qp-num" data-label="Fixed">{r.fixed.toLocaleString()}</td></tr>)}</tbody>
          </table>
        </div>
        <p className="quiet">{plural(q.reports.reduce((a, r) => a + open(r), 0), "report")} still open. The largest open cause is the next thing to work on. A report closes once search finds the document on its first page.</p>
        <Dev><p>Run <code>uv run bookhound eval reports</code> after a change to close the reports that search now answers.</p></Dev>
      </>}
    </Card>
  );
}
