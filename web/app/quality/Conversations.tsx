"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, useState } from "react";
import { Icon } from "@/components/Icon";
import { Problem, useApi } from "@/components/ui";
import { searchHref } from "@/lib";
import { AGENTS, backed, followed, kindName, MEASURES, namedAs, of, measure, millis, plural, result, when, type Conversation, type Conversations as Data, type Flow, type RunRow } from "./model";
import { Asked, Badge, Named, Stat } from "./parts";

const SHOW = [["all", "All"], ["look", "Needs a look"], ["down", "Thumbs down"]] as const;

/** One row for each conversation. The row counts and names the worst, and the answers inside have the scores, because an average would hide the one bad answer. */
export function Conversations() {
  const run = useSearchParams().get("run");
  const [show, setShow] = useState<(typeof SHOW)[number][0]>("all"), [offset, setOffset] = useState(0), [open, setOpen] = useState<string[]>([]);
  const { data, error } = useApi<Data>(run ? `/quality/conversations?run=${encodeURIComponent(run)}` : `/quality/conversations?show=${show}&offset=${offset}`);
  const isOpen = (c: Conversation) => (run ? !open.includes(c.id) : open.includes(c.id));
  return (
    <section className="qp-card" aria-labelledby="qp-conversations">
      <header className="qp-head"><h2 id="qp-conversations">Conversations</h2>{data && <span className="quiet">{run ? <Link href="/quality?tab=conversations">Show all conversations</Link> : plural(data.total, "conversation")}</span>}</header>
      {data?.flow && <Turns f={data.flow} />}
      {!run && <div className="qp-sortbar" role="group" aria-label="Which conversations">{SHOW.map(([key, name]) => <button key={key} type="button" className="qp-sort" aria-pressed={show === key} onClick={() => { setShow(key); setOffset(0); }}>{name}</button>)}</div>}
      <Problem text={error} />
      {!data ? !error && <p className="quiet" role="status">Loading the conversations…</p> : !data.conversations.length ? <p className="quiet">{show === "all" ? "No questions were asked yet." : "None. That is good news."}</p> : (
        <div className="qp-scroll">
          <table className="qp-stack">
            <thead><tr>
              <th scope="col">Conversation</th><th scope="col"><Named name="Understood as" note="What Bookhound took the question for, and whose words it looked for. It decides the form of the answer. Whether that was right is for you to say, on Review answers." /></th>
              <th scope="col" className="qp-num">Questions</th><th scope="col" className="qp-num"><Named name="Statements backed" note="Statements whose cited passage says the same, of all statements that were written. Those that were taken out for having no passage count too. The model that wrote the answer checks this, so it is an estimate and not a person's verdict." /></th>
              <th scope="col" className="qp-num">Slowest answer</th><th scope="col" className="qp-num">Tokens</th><th scope="col"><Named name="Result" note="A fault that code can prove, or a model saw. No fault detected does not mean that the answer is right." /></th>
            </tr></thead>
            <tbody>{data.conversations.map((c) => {
              const asked = c.list.filter((a) => a.follows !== "reply"), names = known(asked.filter((a) => a.named !== "none").map(namedAs));
              return (
                <Fragment key={c.id}>
                  <tr>
                    <th scope="row" className="qp-query-cell">
                      <button type="button" className="qp-linkbutton qp-open" data-click="conversation" aria-expanded={isOpen(c)} onClick={() => setOpen(open.includes(c.id) ? open.filter((x) => x !== c.id) : [...open, c.id])}><Icon name="next" /><span>{c.list[0] && <Asked id={c.list[0].id} text={c.list[0].question} />}</span></button>
                      {c.list[0] && <small className="quiet">{when(c.list[0].at)}</small>}
                    </th>
                    <td className="qp-meant" data-label="Understood as">{known(asked.map((a) => kindName(a.kind))).join(", ") || "not recorded"}{names.length > 0 && <small className="quiet qp-count">{names.join(", ")}</small>}</td>
                    <td className="qp-num" data-label="Questions">{c.answers}</td>
                    <td className="qp-num" data-label="Statements backed">{backed(c)}</td>
                    <td className="qp-num" data-label="Slowest answer">{millis(c.slowest)}</td>
                    <td className="qp-num" data-label="Tokens">{(c.tokens_in + c.tokens_out).toLocaleString()}</td>
                    <td data-label="Result"><span className="qp-results">{(c.failures.length ? c.failures : ["none"]).map((f) => <Badge key={f} tone={result(f).tone}>{result(f).words}</Badge>)}<Votes up={c.up} down={c.down} /></span></td>
                  </tr>
                  {isOpen(c) && <tr className="qp-inside"><td colSpan={7}><Inside c={c} /></td></tr>}
                </Fragment>
              );
            })}</tbody>
          </table>
        </div>
      )}
      {data && !run && data.total > data.page && <div className="qp-actions">
        <button type="button" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - data.page))}>Newer</button>
        <button type="button" disabled={offset + data.page >= data.total} onClick={() => setOffset(offset + data.page)}>Older</button>
        <span className="quiet">{offset + 1} to {Math.min(offset + data.page, data.total)} of {data.total}</span>
      </div>}
    </section>
  );
}

/** Each value once, in the order in which they came, without those that nobody recorded. */
const known = (values: string[]) => [...new Set(values)].filter((v) => v !== "not recorded");

/** How conversations went on. These are signs and no verdicts, so they are counts without a target. */
const Turns = ({ f }: { f: Flow }) => (
  <dl className="qp-stats">
    <Stat name="Questions" value={f.questions.toLocaleString()} sub={`Last 30 days, ${f.later.toLocaleString()} of them after the first one`} />
    <Stat name="Asked again" value={of(f.again, f.later)} sub="later questions" note="Much the same words as an earlier question to the same agent in that conversation. It can mean that the answer did not help." />
    <Stat name="Went to another agent" value={of(f.handed, f.later)} sub="later questions" note="The question before it was answered by somebody else, such as Ask Bookhound and then the Interview Coach. You choose the agent, Bookhound never does." />
    <Stat name="Asked you back" value={of(f.asked_back, f.questions)} sub="questions" note="The name fitted several authors, so Bookhound asked which one you meant." />
  </dl>
);

// An image with a label is read by a screen reader. A label on a plain span is not. Most answers have no vote, and that is not worth a word on every row.
const Votes = ({ up, down }: { up: number; down: number }) => (!up && !down ? null : <span className="qp-votes">{up > 0 && <span role="img" aria-label={`${up} up`}><Icon name="good" />{up}</span>}{down > 0 && <span role="img" aria-label={`${down} down`}><Icon name="bad" />{down}</span>}</span>);

function Inside({ c }: { c: Conversation }) {
  const alone = c.list.length === 1;
  return (
    <div className="qp-answers">
      {alone ? <One a={c.list[0]} alone /> : <ol>{c.list.map((a) => <li key={a.id}><One a={a} /></li>)}</ol>}
      <p className="qp-actions"><Link href={searchHref({ run: c.id })}>Open the conversation</Link>{alone ? c.list[0].trace && <a href={c.list[0].trace} target="_blank" rel="noreferrer">See every step in Langfuse</a> : c.session && <a href={c.session} target="_blank" rel="noreferrer">All its traces in Langfuse</a>}</p>
    </div>
  );
}

type Fact = [name: string, value: string | null | undefined | false];

/** One answer with every measure that it has, under the question that each measure helps to answer. A measure that did not apply is left out, because "did not happen" is not "passed".
 *  The row above says the question, the result and the vote already when the conversation has only this one. */
function One({ a, alone }: { a: RunRow; alone?: boolean }) {
  const reply = a.follows === "reply", measured = (...keys: string[]) => keys.filter((k) => a.measured[k] !== undefined).map((k): Fact => [MEASURES[k], measure(a.measured[k])]);
  const groups: [string, Fact[]][] = [
    ["What it understood", reply ? [] : [["Answered by", AGENTS[a.persona] ?? a.persona], ["Asked for", kindName(a.kind)], ["You said", a.meant && kindName(a.meant)], ["Author or book", namedAs(a)], ["Follows", followed(a.follows)], ...measured("constraint_preserved")]],
    ["What it found", [["Statements backed", backed(a)], ["Outcome", a.outcome && (a.outcome === "outside" ? "not for the books" : a.outcome.replaceAll("_", " "))], ...measured("recovery_success", "evidence_gain", "format_compliance", "cells_withdrawn"), ["Your review", a.reviewed !== null && (a.reviewed ? "good" : "not good")]]],
    ["What it took", [["Time", millis(a.ms)], ["Tokens in", a.tokens_in.toLocaleString()], ["Tokens out", a.tokens_out.toLocaleString()], ["Model calls", a.calls_failed ? `${a.calls}, ${a.calls_failed} failed` : `${a.calls}`], ...measured("arguments_valid"),
      ["Unusual", a.outlier && a.outlier !== "none" && (a.outlier === "all_rounds" ? "used every round" : a.outlier)], ["Preferences", a.personal ? "used" : "not used"], ["Version", a.version]]],
  ];
  return (
    <>
      {!alone && <p><b><Asked id={a.id} text={a.question} /></b> <Badge tone={result(a.failure).tone}>{result(a.failure).words}</Badge> <Votes up={a.vote > 0 ? 1 : 0} down={a.vote < 0 ? 1 : 0} /></p>}
      {a.reasons.length > 0 && <p className="quiet">You said: {a.reasons.join(", ").replaceAll("_", " ")}</p>}
      <div className="qp-facts">{groups.filter(([, facts]) => facts.some(([, v]) => v)).map(([title, facts]) => (
        <section key={title}><h3>{title}</h3><dl>{facts.map(([name, value]) => value && <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl></section>
      ))}</div>
      {!alone && a.trace && <a href={a.trace} target="_blank" rel="noreferrer">See every step in Langfuse</a>}
    </>
  );
}
