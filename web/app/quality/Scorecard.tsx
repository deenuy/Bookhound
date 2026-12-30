"use client";
import Link from "next/link";
import { Problem, useApi } from "@/components/ui";
import { areas, cases, GOAL_STATES, inUnit, kindName, of, plural, range, share, target, when, type Evaluator, type Scorecard as Card, type Understood } from "./model";
import { Badge, Named, Stat } from "./parts";

/** Each measure with its value, how sure that is, its target and a verdict. A target is a proposal and never looks like a result, and what nobody measured says what it needs. */
export function Scorecard() {
  const { data, error } = useApi<Card>("/quality/scorecard");
  if (!data) return error ? <Problem text={error} /> : <p className="quiet" role="status">Loading the figures…</p>;
  const { goals } = data, measured = goals.filter((g) => g.value !== null).length, has = (s: string) => goals.filter((g) => g.state === s).length;
  return (
    <>
      <section className="qp-card" aria-labelledby="qp-targets">
        <header className="qp-head"><h2 id="qp-targets">Targets and results</h2><span className="quiet">Your last {data.days} days{data.versions > 1 && `, ${data.versions} versions together`}, or the last test</span></header>
        <dl className="qp-stats">
          <Stat name="Target met" value={has("met")} note="The whole 95% range is on the right side of the target." />
          <Stat name="Target missed" value={has("missed")} note="The whole 95% range is on the wrong side of the target." />
          <Stat name="No verdict" value={measured - has("met") - has("missed")} note="There is a value, and it does not settle the question: too few cases, a range on both sides of the target, no target yet, or a checker that nobody has compared with enough labels." />
          <Stat name="Not measured" value={goals.length - measured} />
        </dl>
        <div className="qp-scroll">
          <table className="qp-stack qp-goals">
            <thead><tr><th scope="col">Measure</th><th scope="col" className="qp-num">Result</th><th scope="col" className="qp-num">Proposed target</th><th scope="col">Verdict</th></tr></thead>
            {areas(goals).map(([area, list]) => (
              <tbody key={area}>
                <tr className="qp-group"><th scope="rowgroup" colSpan={4}>{area}</th></tr>
                {list.map((g) => (
                  <tr key={g.name}>
                    <th scope="row">{g.name}<small className="quiet qp-count">{g.value === null ? <>Needs: {g.needs}</> : <>{g.source}{g.at && `. Test of ${when(g.at)}`}</>}</small></th>
                    <td className="qp-num" data-label="Result"><span className={g.value === null ? "quiet" : "qp-result"}>{inUnit(g.value, g.unit)}</span>{g.value !== null && <small className="quiet qp-count">{[cases(g), range(g)].filter(Boolean).join(", ")}</small>}</td>
                    <td className="qp-num" data-label="Proposed target">{target(g)}</td>
                    <td data-label="Verdict"><Badge tone={GOAL_STATES[g.state].tone}>{GOAL_STATES[g.state].words}</Badge></td>
                  </tr>
                ))}
              </tbody>
            ))}
          </table>
        </div>
        <Method card={data} />
      </section>
      <Understanding u={data.understood} enough={data.enough} />
      <Kinds kinds={data.kinds} days={data.days} />
      {data.compared.map((c) => <Versions key={c.suite} c={c} />)}
      <Evaluators card={data} />
      {data.unsent > 0 && <p className="qp-warn">{plural(data.unsent, "score")} could not be sent to Langfuse yet. They are kept here and tried again.</p>}
    </>
  );
}

/** What a careful reader needs before quoting a figure from this page. */
function Method({ card }: { card: Card }) {
  return (
    <details className="qp-all qp-method">
      <summary>How these figures are made, and their limits</summary>
      <div className="qp-allbody">
        <p><strong>Verdicts.</strong> A target is met or missed only when the whole 95% range is on one side of it. Under {card.enough} cases there is no verdict. Counting can not prove that something never fails, so a target of 100% is at best &ldquo;No failure seen&rdquo;. The targets are proposals and come from no standard.</p>
        <p><strong>Ranges.</strong> The range of a share is the Wilson score interval. Statements of one answer rise and fall together, so for them whole answers are drawn again, 2,000 times. For the slowest searches, the share that was fast enough is compared with 95%.</p>
        <p><strong>Who judges.</strong> The model that writes the answers also checks whether a passage backs each statement. It can miss its own mistakes, so &ldquo;Checker not proven&rdquo; stays until enough statements have been labelled by a person, which <Link href="/quality?tab=evaluations#checker">Evaluations</Link> shows.</p>
        <p><strong>What was counted.</strong> Your own questions and searches, and not a random sample: they include what was asked while trying Bookhound out. {card.versions > 1 && `The answers come from ${card.versions} versions, so they describe no single one. `}The tests on names and titles use the catalogue itself, and say nothing about questions.</p>
        <p><strong>What is missing.</strong> No figure here says how often an answer is true or complete. That needs test questions with known pages and answers that a person has read.</p>
      </div>
    </details>
  );
}

/** Whether Bookhound understood the question, by the reader's own labels. Counts and not percentages until there are enough of them. */
function Understanding({ u, enough }: { u: Understood; enough: number }) {
  const { intent, named } = u, figure = (part: number, whole: number) => (whole < enough ? of(part, whole) : `${share(part, whole)} (${of(part, whole)})`);
  return (
    <section className="qp-card" aria-labelledby="qp-understood">
      <header className="qp-head"><h2 id="qp-understood">Did it understand the question?</h2><span className="quiet">{plural(Math.max(intent.labelled, named.labelled), "answer")} with your label</span></header>
      {!intent.labelled && !named.labelled ? <p className="quiet">Needs labels. Only you know what you had asked for, so nothing is shown until you say it on <Link href="/review">Review answers</Link>. About 60 answers give a first, rough figure.</p> : <>
        <div className="qp-scroll"><table className="qp-stack">
          <thead><tr><th scope="col">What was asked for</th><th scope="col" className="qp-num"><Named name="Precision" note="When Bookhound chose this, how often it was right." /></th><th scope="col" className="qp-num"><Named name="Recall" note="Of the questions that asked for this, how many it saw." /></th></tr></thead>
          <tbody>
            {intent.kinds.map((k) => <tr key={k.kind}><th scope="row">{kindName(k.kind)}</th><td className="qp-num" data-label="Precision">{k.said ? figure(k.right, k.said) : "never chosen"}</td><td className="qp-num" data-label="Recall">{k.meant ? figure(k.right, k.meant) : "never asked"}</td></tr>)}
            {named.labelled > 0 && <tr><th scope="row">An author or a book, by name</th><td className="qp-num" data-label="Precision">{named.said ? figure(named.found, named.said) : "never chosen"}</td><td className="qp-num" data-label="Recall">{named.meant ? figure(named.found, named.meant) : "never asked"}</td></tr>}
          </tbody>
        </table></div>
        <p className="quiet">All kinds together: {figure(intent.right, intent.labelled)} right. Names, with the questions that name nobody: {figure(named.right, named.labelled)} right. Review shows answers with a possible fault first, so with few labels the real figures can be better.</p>
      </>}
    </section>
  );
}

const LABELS = { answer_kind: "Asked for", named: "Author or book", outcome: "Outcome", intent: "Searched in", topic: "Topic", failure: "Fault that code can prove", outlier: "Unusual" } as const;
const SAID: Record<string, string> = { asked_back: "asked back", outside: "not for the books", marked: "a reply was marked", known: "found", not_found: "not in your library", library: "the whole library", author: "an author's books", document: "one document", none: "none", all_rounds: "used every round", not_finished: "check did not finish", wrong_author: "wrong credit", unsupported: "unsupported statement" };
const said = (code: string, label = "") => (label === "answer_kind" ? kindName(code).toLowerCase() : label === "named" && code === "none" ? "nobody named" : SAID[code] ?? code.replaceAll("_", " "));

/** What kind of answers these were. Counts and not percentages, because there are few of them. */
function Kinds({ kinds: k, days }: { kinds: Card["kinds"]; days: number }) {
  if (!k.labelled) return null;
  return (
    <section className="qp-card" aria-labelledby="qp-kinds">
      <header className="qp-head"><h2 id="qp-kinds">What the answers were</h2><span className="quiet">{of(k.labelled, k.answers)} answers in {days} days have labels</span></header>
      <div className="qp-scroll"><table className="qp-stack">
        <tbody>{(Object.keys(LABELS) as (keyof typeof LABELS)[]).filter((name) => k.counts[name].length).map((name) => <tr key={name}><th scope="row">{LABELS[name]}</th><td data-label="Answers">{k.counts[name].map(([code, n]) => `${said(code, name)} ${n.toLocaleString()}`).join(", ")}</td></tr>)}
          <tr><th scope="row">Refused, by where it searched</th><td data-label="Answers">{k.refused_by_intent.map(([code, n, all]) => `${said(code)} ${of(n, all)}`).join(", ")}</td></tr></tbody>
      </table></div>
      <p className="quiet">A refusal can be right, and a slow answer can be good, so neither is counted as a fault.{k.stopped > 0 && ` ${plural(k.stopped, "question")} ended without an answer.`}</p>
    </section>
  );
}

/** The last two test runs on the same questions. An average is left out on purpose: with few questions it moves by itself. */
function Versions({ c }: { c: Card["compared"][number] }) {
  const list = (title: string, qs: string[]) => qs.length > 0 && <><h3>{title}</h3><ul className="qp-list">{qs.map((q) => <li key={q}>{q}</li>)}</ul></>;
  return (
    <section className="qp-card" aria-label={`Before and now: ${c.suite}`}>
      <header className="qp-head"><h2>{c.suite === "answers" ? "Answers" : "Search"}, before and now</h2><Badge tone={c.verdict === "ok" ? "ok" : "warn"}>{c.verdict === "ok" ? "No question got worse" : "Look at what got worse"}</Badge></header>
      <dl className="qp-stats"><Stat name="Passed before" value={of(c.passed[0], c.questions)} /><Stat name="Passed now" value={of(c.passed[1], c.questions)} /><Stat name="Got worse" value={c.worse.length} /><Stat name="Got better" value={c.better.length} /></dl>
      <p className="quiet">The same questions, {plural(c.times, "time")} each. Changed: {c.changed.join(", ") || "nothing"}.{!c.same_library && " The library changed too, so a difference can come from the books."}{c.suite === "answers" && c.times < 3 && " A question that ran fewer than 3 times can go either way."}</p>
      {list("Got worse", c.worse)}{list("Got better", c.better)}
    </section>
  );
}

const ABOUT = {
  analyst: { name: "Error analyst", asks: "Where did it go wrong first, if it did?" },
  judge: { name: "Judge", asks: "Is the answer right, as far as the passages show?" },
};
const CRITERIA: Record<string, string> = { acceptable: "Acceptable", right_author: "Right author", supported: "Supported", every_part: "Every part answered", refusal_justified: "Refusal justified" };

/** What two models say about finished answers. A model's verdict is an opinion, so how far it agrees with a person stands beside it. */
function Evaluators({ card }: { card: Card }) {
  const e = card.evaluators;
  return (
    <section className="qp-card" aria-labelledby="qp-evaluators">
      <header className="qp-head"><h2 id="qp-evaluators">AI evaluators</h2>{!e ? <Badge tone="none">Off</Badge> : <span className="quiet">{plural(e.answers, "answer")} evaluated</span>}</header>
      {!e ? <>
        <p className="quiet">Two models read finished answers when the computer is free, each without seeing the other. They are off, so there are no results. <code>JUDGE_MODEL</code> in the settings file turns them on.</p>
        <div className="qp-scroll"><table className="qp-stack">
          <thead><tr><th scope="col">Evaluator</th><th scope="col">Its question</th><th scope="col">What you will see here</th></tr></thead>
          <tbody>
            <tr><th scope="row">{ABOUT.analyst.name}</th><td data-label="Its question">{ABOUT.analyst.asks}</td><td data-label="Shows">The first step that failed and the kind of failure, counted</td></tr>
            <tr><th scope="row">{ABOUT.judge.name}</th><td data-label="Its question">{ABOUT.judge.asks}</td><td data-label="Shows">Pass, fail or unclear for each criterion</td></tr>
            <tr><th scope="row">Both, against a person</th><td data-label="Its question">Can they be trusted?</td><td data-label="Shows">Good answers accepted, bad answers caught, and how often they differ</td></tr>
          </tbody>
        </table></div>
        <p className="quiet">Your own labels come first, because they are the ruler: <Link href="/review">Review answers</Link>.</p>
      </> : <>
        {e.evaluators.map((x) => <Verdict key={x.name} x={x} enough={card.enough} />)}
        <dl className="qp-stats">
          <Stat name="They differ" value={e.differ[1] < card.enough ? of(...e.differ) : share(...e.differ)} sub={e.differ[1] < card.enough ? "answers that both read, too few for a rate" : `${of(...e.differ)} answers that both read`} note="On the questions that both answer. A person looks at these first." />
          <Stat name="Fails first, most often" value={e.steps[0]?.[0] ?? "none"} sub={e.steps[0] && plural(e.steps[0][1], "answer")} />
          <Stat name="Most common failure" value={e.failures[0]?.[0] ?? "none"} sub={e.failures[0] && plural(e.failures[0][1], "answer")} />
        </dl>
      </>}
    </section>
  );
}

function Verdict({ x, enough }: { x: Evaluator; enough: number }) {
  const trust = ([part, whole]: [number, number]) => (whole < enough ? `too few to say (${of(part, whole)})` : `${share(part, whole)} (${of(part, whole)})`);
  return (
    <div className="qp-part">
      <h3>{ABOUT[x.name].name} <span className="quiet">{ABOUT[x.name].asks}</span></h3>
      <p className="quiet">{x.model ?? "No model yet"}. {plural(x.done, "answer")} read{x.failed > 0 && `, ${x.failed.toLocaleString()} without a verdict because the model failed`}{x.skipped > 0 && `, ${x.skipped.toLocaleString()} left out`}.</p>
      {x.done > 0 && <div className="qp-scroll"><table className="qp-stack">
        <thead><tr><th scope="col">Criterion</th><th scope="col" className="qp-num">Pass</th><th scope="col" className="qp-num">Fail</th><th scope="col" className="qp-num">Unclear</th></tr></thead>
        <tbody>{Object.entries(x.verdicts).map(([k, v]) => <tr key={k}><th scope="row">{CRITERIA[k] ?? k}</th><td className="qp-num" data-label="Pass">{v.pass}</td><td className="qp-num" data-label="Fail">{v.fail}</td><td className="qp-num" data-label="Unclear">{v.unclear}</td></tr>)}</tbody>
      </table></div>}
      <p className="quiet">Against a person, on answers chosen at random: good answers accepted {trust(x.accepted)}, bad answers caught {trust(x.caught)}{x.step_right && <>, first step right {trust(x.step_right)}</>}.</p>
    </div>
  );
}
