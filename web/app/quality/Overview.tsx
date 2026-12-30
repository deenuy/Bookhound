"use client";
import Link from "next/link";
import { Icon } from "@/components/Icon";
import { useState } from "react";
import { attention, DEFINE, ENOUGH, figure, leftOut, millis, mixedMissed, readiness, type Item, type Quality, type Readiness } from "./model";
import { Asked, Badge, Stat } from "./parts";

/** The four figures that answer "how well is search doing?", each with the count behind it. */
export function MetricSummary({ q }: { q: Quality }) {
  const s = q.search;
  if (!s.searches) return <p className="quiet">No searches in the last 30 days, so there is nothing to measure yet.</p>;
  return (
    <dl className="qp-stats">
      <Stat name="Searches" value={s.searches.toLocaleString()} sub={leftOut(s.left_out)} note={DEFINE.searches} />
      <Stat name="Click-through rate" {...figure(s.clicks, s.searches, "led to a click")} note={DEFINE.clickThrough} />
      <Stat name="Zero-result rate" {...figure(s.zero, s.searches, "found nothing")} note={DEFINE.zeroResults} />
      <Stat name="Typical response time" value={millis(s.p50)} sub={s.searches < ENOUGH ? "Too few searches to say how slow the slowest are" : `Slowest 5%: ${millis(s.p95)}`} note={DEFINE.typical} />
    </dl>
  );
}

/** One unclicked query. A search with no results is marked, and one with results is not called a failure. */
export function QueryLink({ id, query, results }: { id: string; query: string; results: number }) {
  return (
    <Link href={`/search?q=${encodeURIComponent(query)}`} className="qp-row">
      <span className="qp-query"><Asked id={id} text={query} /></span>
      <span className="qp-end">{results === 0 ? <Badge tone="warn">No results</Badge> : <span className="qp-num">{results.toLocaleString()} results</span>}<Icon name="next" /></span>
    </Link>
  );
}

function AttentionRow({ item }: { item: Item }) {
  return (
    <li>
      <Link href={item.href} className="qp-row">
        <span className={`qp-icon ${item.problem ? "problem" : "warn"}`}><Icon name="alert" /></span>
        <span className="qp-text"><strong>{item.title}</strong><span className="quiet">{item.detail}</span></span>
        <span className="qp-end"><Icon name="next" /></span>
      </Link>
    </li>
  );
}

const tone = (r: Readiness) => (r.ready === null ? "none" : r.ready ? "ok" : "warn") as "none" | "ok" | "warn";

/** The worst five problems show; the rest open with one control, so the panel stays the height of its neighbour. */
const SHOWN = 5;

export function QualityOverview({ q }: { q: Quality }) {
  const items = attention(q), rows = readiness(q), [more, setMore] = useState(false);
  const shown = more ? items : items.slice(0, SHOWN);
  return (
    <div className="qp-overview">
      <section className="qp-card">
        <header className="qp-head"><h2>Search performance</h2><span className="quiet">Last 30 days</span></header>
        <MetricSummary q={q} />
      </section>

      <div className="qp-pair">
        <section className="qp-card" aria-labelledby="qp-without-clicks">
          <header className="qp-head"><h2 id="qp-without-clicks">Searches without clicks</h2><Link href="/quality?tab=search#searches-without-clicks">View all</Link></header>
          {q.missed.length === 0 ? <p className="quiet">{q.search.searches ? "Every search in the last 30 days was followed by a click." : "No searches in the last 30 days."}</p> :
            <ul className="qp-list">{mixedMissed(q.missed).map((m) => <li key={m.query}><QueryLink id={m.id} query={m.query} results={m.results} /></li>)}</ul>}
        </section>

        <section className="qp-card" aria-labelledby="qp-attention">
          <header className="qp-head"><h2 id="qp-attention">Needs attention</h2></header>
          {items.length === 0 ? <p className="quiet">Nothing needs attention right now.</p> : <>
            <ul className="qp-list">{shown.map((i) => <AttentionRow key={i.key} item={i} />)}</ul>
            {items.length > SHOWN && <p className="qp-more"><button type="button" className="plain qp-linkbutton" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Show fewer" : `Show ${items.length - SHOWN} more`}</button></p>}
          </>}
        </section>
      </div>

      <section className="qp-card" aria-labelledby="qp-readiness">
        <header className="qp-head"><h2 id="qp-readiness">What has been tested</h2><span className="quiet">{rows.filter((r) => r.ready).length} of {rows.length} have enough behind them to rely on</span></header>
        <ul className="qp-readiness">
          {rows.map((r) => (
            <li key={r.area}>
              <span className="qp-line"><strong>{r.area}</strong> <span className="quiet">{r.ran ?? "Not run yet"}</span></span>
              <Badge tone={tone(r)}>{r.status}</Badge>
            </li>
          ))}
        </ul>
        <div className="qp-actions">
          <Link className="button main" href="/review">Review answers</Link>
          <Link href="/quality?tab=scorecard">Targets and results</Link>
        </div>
      </section>

      <p className="quiet">Tokens, cost and the budget are on <Link href="/usage">AI usage</Link>.</p>
    </div>
  );
}
