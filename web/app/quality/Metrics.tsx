"use client";
import Link from "next/link";
import { Fragment } from "react";
import { Icon } from "@/components/Icon";
import { cases, GOAL_STATES, inUnit, plural, range, target, VERDICTS, when, type Goal, type Quality, type Scorecard } from "./model";
import { ABOUT, FILTERS, filtered, gap, label, madeWith, nextSort, nextStep, sorted, sortOf, tally, verdictOf, type Filter, type Sort } from "./metrics-model";
import { Badge, Card, Chips } from "./parts";
import type { Change } from "./address";

const HEADS: [NonNullable<Sort>["key"], string, boolean][] = [["name", "Metric", false], ["value", "Result", true], ["goal", "Proposed target", true], ["n", "Sample", true], ["verdict", "Verdict", false]];
const sample = (g: Goal) => (g.value === null ? "-" : g.part === null ? g.n.toLocaleString() : cases(g));

/** Every metric with its result, its proposed target, how many cases stand behind it and the verdict. What a careful reader needs before quoting one opens under its row. */
export function Metrics({ q, card, filter, sort: by, change, open, setOpen }: { q: Quality; card: Scorecard; filter: Filter; sort: string | null; change: Change; open: string[]; setOpen: (open: string[]) => void }) {
  const counts = tally(card.goals), sort = sortOf(by), list = sorted(filtered(card.goals, filter), sort);
  const flip = (name: string) => setOpen(open.includes(name) ? open.filter((x) => x !== name) : [...open, name]);
  return (
    <Card id="targets" title="Quality metrics" side={`Last ${card.days} days${card.versions > 1 ? ` across ${card.versions} versions` : ""}, or latest test`}>
      <Chips label="Filter by verdict" items={FILTERS.map(([key, name]) => [key, name, counts[key], key === "all" ? undefined : VERDICTS[key].tone] as const)} on={filter} onPick={(key) => change({ verdict: key === "all" ? null : key })} />
      {!list.length ? <p className="qp-empty quiet">No metric has this verdict now. <button type="button" className="qp-linkbutton" onClick={() => change({ verdict: null })}>Show all metrics</button></p> : (
        <table className="qp-stack qp-metrics">
          <caption className="sr-only">Quality metrics. Press a metric to see how it is measured.</caption>
          <thead><tr>{HEADS.map(([key, name, num]) => <th key={key} scope="col" className={num ? "qp-num" : undefined} aria-sort={sort?.key === key ? (sort.dir === 1 ? "ascending" : "descending") : undefined}>
            <button type="button" className="qp-sort" onClick={() => change({ sort: nextSort(sort, key) })}>{name}<span aria-hidden="true">{sort?.key === key ? (sort.dir === 1 ? "▲" : "▼") : ""}</span></button></th>)}</tr></thead>
          <tbody>{list.map((g) => {
            const at = card.goals.indexOf(g), on = open.includes(g.name), { verdict, why } = GOAL_STATES[g.state];
            return (
              <Fragment key={g.name}>
                <tr id={`metric-${at}`} className="qp-metric" data-open={on || undefined}>
                  <th scope="row"><button type="button" className="qp-open" data-click="metric" aria-expanded={on} aria-controls={on ? `about-${at}` : undefined} onClick={() => flip(g.name)}><Icon name="next" /><span>{label(g)}</span></button></th>
                  <td className="qp-num" data-label="Result"><span className={g.value === null ? "quiet" : "qp-result"}>{inUnit(g.value, g.unit)}</span></td>
                  <td className="qp-num" data-label="Proposed target">{target(g)}</td>
                  <td className="qp-num" data-label="Sample">{sample(g)}</td>
                  <td data-label="Verdict"><span className="qp-verdicts"><Badge tone={VERDICTS[verdict].tone}>{VERDICTS[verdict].words}</Badge>{why && <small className="quiet">{why}</small>}</span></td>
                </tr>
                {on && <tr className="qp-inside" id={`about-${at}`}><td colSpan={5}><About q={q} g={g} card={card} /></td></tr>}
              </Fragment>
            );
          })}</tbody>
        </table>
      )}
      <Method card={card} />
      {card.unsent > 0 && <p className="qp-warn">{plural(card.unsent, "score")} could not be sent to Langfuse yet. They are kept here and tried again.</p>}
    </Card>
  );
}

/** Why there is a value and no verdict, in a sentence. */
const WHY: Partial<Record<Goal["state"], string>> = {
  open: "The 95% range has the target inside it, so the result can be on either side. A value on the right side of the target is not enough.", few: "There are too few cases to judge the value.",
  unproven: "A model gave this figure, and nobody has compared that model with enough labels of a person.", clean: "No failure was seen. No number of cases proves that something never fails, so this is not called met.", baseline: "No target was set, so there is nothing to compare the value with.",
};

function About({ q, g, card }: { q: Quality; g: Goal; card: Scorecard }) {
  const about = ABOUT[g.name], next = nextStep(g), none = WHY[g.state];
  const measured = g.value === null ? null : g.at ? `Test of ${when(g.at)}` : `Your last ${card.days} days${card.versions > 1 ? `, ${card.versions} versions together` : ""}`;
  const facts: [string, string | null][] = [["Area", g.dimension], ["Result", g.value === null ? null : inUnit(g.value, g.unit)], ["95% range", g.value === null || g.unit === "ms" ? null : g.range ? range(g).replace("95% range ", "") : "not kept"], ["Sample", g.value === null ? null : g.part === null ? plural(g.n, "case") : cases(g)],
    ["Distance", gap(g) || null], ["Measured", measured], ["Source", g.source], ...madeWith(q, g)];
  return (
    <div className="qp-about">
      <div>
        {about && <><h3>What it is</h3><p>{about.what}</p><h3>How it is measured</h3><p>{about.how}</p></>}
        {none && <><h3>Why there is no verdict</h3><p>{none}</p></>}
        <h3>Target</h3><p>{g.goal === null ? "None yet. It will be set from the baseline." : `${target(g)}. It is a proposal: it comes from no standard and from no measurement.`}</p>
        <h3>Next step</h3><p>{next.text}{next.href && <> <Link href={next.href}>{next.link}</Link></>}</p>
      </div>
      <dl className="qp-pairs">{facts.map(([name, value]) => value && <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    </div>
  );
}

/** What a careful reader needs before quoting a figure from this page. */
function Method({ card }: { card: Scorecard }) {
  return (
    <details className="qp-all qp-method">
      <summary>How these figures are made, and their limits</summary>
      <div className="qp-allbody">
        <p><strong>Verdicts.</strong> A target is met or missed only when the whole 95% range is on one side of it. Under {card.enough} cases there is no verdict. Counting can not prove that something never fails, so a target of 100% is never met. The targets are proposals and come from no standard.</p>
        <p><strong>Ranges.</strong> The range of a share is the Wilson score interval. Claims of one answer rise and fall together, so for them whole answers are drawn again, 2,000 times. For the slowest searches, the share that was fast enough is compared with 95%.</p>
        <p><strong>Who judges.</strong> The model that writes the answers also checks whether a passage supports each claim. It can miss its own mistakes, so there is no verdict until enough claims have been labelled by a person, which <Link href="/quality?tab=answers&view=tests#checker">the answer checker</Link> shows.</p>
        <p><strong>What was counted.</strong> Your own questions and searches, and not a random sample: they include what was asked while trying Bookhound out. {card.versions > 1 && `The answers come from ${card.versions} versions, so they describe no single one. `}The tests on names and titles use the catalogue itself, and say nothing about questions.</p>
        <p><strong>What is missing.</strong> No figure here says how often an answer is true or complete. That needs test questions with known pages and answers that a person has read.</p>
      </div>
    </details>
  );
}
