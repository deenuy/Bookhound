"use client";
import Link from "next/link";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { Icon } from "@/components/Icon";
import { Tip } from "@/components/Tip";
import { amount, attention, cases, inUnit, plural, range, readiness, type Goal, type Item, type Quality, type Readiness, type Scorecard } from "./model";
import { bullet, filterOf, findings, gap, headline, label, noFinding } from "./metrics-model";
import { Metrics } from "./Metrics";
import { Badge, Card, Retry, Skeleton } from "./parts";
import type { Change } from "./address";

/** Result and target on one line, with the range of the result. The words beside it say the same, for a person who can not see it. */
function Bullet({ g }: { g: Goal }) {
  const b = bullet(g);
  if (!b) return null;
  const place = { "--value": `${b.value}%`, "--goal": `${b.goal}%`, ...(b.range && { "--from": `${b.range[0]}%`, "--width": `${b.range[1] - b.range[0]}%` }) } as CSSProperties;
  return (
    <div className="qp-bullet" role="img" style={place} aria-label={`Result ${inUnit(g.value, g.unit)}, proposed target ${inUnit(g.goal, g.unit)}${range(g) && `, ${range(g)}`}, on a scale from ${b.from} to ${b.to}`}>
      <span className="qp-bullet-value">{inUnit(g.value, g.unit)}</span>
      <span className="qp-bullet-track"><i />{b.range && <b />}<em /></span>
      <span className="qp-bullet-goal">{inUnit(g.goal, g.unit)} target</span>
    </div>
  );
}

const facts = (g: Goal) => [`${inUnit(g.value, g.unit)} result`, range(g), `${inUnit(g.goal, g.unit)} proposed target`, g.part === null ? plural(g.n, "case") : cases(g), gap(g)].filter(Boolean);

function Found({ g, onInspect, lead }: { g: Goal; onInspect: (name: string) => void; lead?: boolean }) {
  return (
    <>
      <div className="qp-finding-head">
        {lead && <span className="qp-icon warn"><Icon name="alert" /></span>}
        <div className="qp-finding-text">{lead ? <h2 id="finding-title">{headline(g)}</h2> : <h3>{headline(g)}</h3>}<p>{facts(g).map((f) => <span key={f}>{f}</span>)}</p></div>
        <button type="button" className="qp-linkbutton qp-go" onClick={() => onInspect(g.name)}>Inspect results<Icon name="next" /></button>
      </div>
      <Bullet g={g} />
    </>
  );
}

/** The first thing to know: a metric that missed its target, or how much is not known yet. It comes from the verdicts and never from a model. */
function Finding({ goals, rows, onInspect }: { goals: Goal[]; rows: Readiness[]; onInspect: (name: string) => void }) {
  const [first, ...more] = findings(goals);
  if (!first) {
    const { title, detail } = noFinding(goals, rows);
    return <section id="finding" className="qp-finding quiet-finding" aria-labelledby="finding-title"><div className="qp-finding-head"><span className="qp-icon"><Icon name="info" /></span><div className="qp-finding-text"><h2 id="finding-title">{title}</h2><p><span>{detail}</span></p></div><a className="qp-go" href="#tested">See the coverage<Icon name="next" /></a></div></section>;
  }
  return (
    <section id="finding" className="qp-finding" aria-labelledby="finding-title">
      <Found g={first} onInspect={onInspect} lead />
      {more.length > 0 && <details className="qp-all"><summary>{plural(more.length, "more metric")} missed {more.length === 1 ? "its" : "their"} target</summary>{more.map((g) => <Found key={g.name} g={g} onInspect={onInspect} />)}</details>}
    </section>
  );
}

/** The whole row leads to the records. The note is a button of its own above it, because a button inside a link can not be reached. */
const AttentionRow = ({ item }: { item: Item }) => (
  <li className="qp-row">
    <span className={`qp-icon ${item.problem ? "problem" : "warn"}`}><Icon name="alert" /></span>
    <span className="qp-row-name"><Link href={item.href} aria-label={`${item.label}: ${item.atLeast ? "at least " : ""}${item.count.toLocaleString()}`}>{item.label}</Link> <Tip label={`About ${item.label.toLowerCase()}`}>{item.detail}</Tip></span>
    <strong className="qp-row-count" aria-hidden="true">{amount(item)}</strong>
    <Icon name="next" />
  </li>
);

const tone = (r: Readiness) => (r.ready === null ? "none" : r.ready ? "ok" : "warn") as "none" | "ok" | "warn";

const CoverageRow = ({ r }: { r: Readiness }) => (
  <li>
    <details className="qp-cover">
      <summary><i className={`qp-dot ${tone(r)}`} aria-hidden="true" /><span className="qp-cover-name">{r.area}</span><Badge tone={tone(r)}>{r.status}</Badge><Icon name="next" /></summary>
      <div><p>{r.why}</p><p><b>Next:</b> {r.next}</p>{(r.ran || r.size) && <p className="quiet">{[r.ran && `Last run ${r.ran}`, r.size].filter(Boolean).join(", ")}</p>}<p><Link href={r.href}>See the test</Link></p></div>
    </details>
  </li>
);

/** The worst five problems show; the rest open with one control, so the panel stays the height of its neighbour. */
const SHOWN = 5;

export function Overview({ q, card, problem, again, params, change }: { q: Quality; card: Scorecard | null; problem: string; again: () => void; params: URLSearchParams; change: Change }) {
  const items = attention(q), rows = readiness(q), reliable = rows.filter((r) => r.ready).length, [more, setMore] = useState(false);
  const [open, setOpen] = useState<string[]>([]), target = useRef<string | null>(null);
  const inspect = (name: string) => {
    target.current = name;
    setOpen((o) => (o.includes(name) ? o : [...o, name]));
    change({ verdict: null }); // a filter could hide the row
  };
  // The row is there only after the filter has changed, so the page goes to it then.
  useEffect(() => {
    const row = target.current && document.getElementById(`metric-${card?.goals.findIndex((g) => g.name === target.current)}`);
    if (!row) return;
    target.current = null;
    row.scrollIntoView({ block: "center" });
    row.querySelector("button")?.focus({ preventScroll: true });
  });
  const waiting = problem && !card ? <Retry text={problem} again={again} /> : null;
  return (
    <>
      {card ? <Finding goals={card.goals} rows={rows} onInspect={inspect} /> : !waiting && <div className="qp-finding quiet-finding"><Skeleton lines={2} what="the finding" /></div>}
      <div className="qp-pair">
        <Card id="attention" title="Needs attention">
          {items.length === 0 ? <p className="quiet">Nothing needs attention right now.</p> : <>
            <ul className="qp-list">{(more ? items : items.slice(0, SHOWN)).map((i) => <AttentionRow key={i.key} item={i} />)}</ul>
            {items.length > SHOWN && <p className="qp-more"><button type="button" className="qp-linkbutton" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Show fewer" : `Show ${items.length - SHOWN} more`}</button></p>}
          </>}
        </Card>
        <Card id="tested" title="Evaluation coverage" side={`${reliable} of ${rows.length} reliable`}>
          <ul className="qp-list">{rows.map((r) => <CoverageRow key={r.area} r={r} />)}</ul>
        </Card>
      </div>
      {card ? <Metrics q={q} card={card} filter={filterOf(params.get("verdict"))} sort={params.get("sort")} change={change} open={open} setOpen={setOpen} /> : <Card id="targets" title="Quality metrics">{waiting ?? <Skeleton lines={8} what="the metrics" />}</Card>}
      <p className="quiet">Tokens, cost and the budget are on <Link href="/usage">AI usage</Link>.</p>
    </>
  );
}
