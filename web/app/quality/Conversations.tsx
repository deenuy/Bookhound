"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, useState } from "react";
import { Icon } from "@/components/Icon";
import { Problem, useApi } from "@/components/ui";
import { searchHref } from "@/lib";
import { AGENTS, backed, followed, kindName, MEASURES, namedAs, of, measure, millis, plural, result, when, type Conversation, type Conversations as Data, type Flow, type RunRow } from "./model";
import { Badge, Named, Stat } from "./parts";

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
              <th scope="col">Conversation</th><th scope="col" className="qp-num">Questions</th><th scope="col"><Named name="Asked for" note="What Bookhound took the question for. It decides the form of the answer. Whether that was right is for you to say, on Review answers." /></th><th scope="col">Author or book</th><th scope="col" className="qp-num">Tokens</th>
              <th scope="col" className="qp-num">Slowest answer</th><th scope="col" className="qp-num"><Named name="Statements backed" note="Statements whose cited passage says the same, of all statements that were written. Those that were taken out for having no passage count too. The model on your server checks this, so it is an estimate and not a person's verdict." /></th>
              <th scope="col">Result</th><th scope="col">Your votes</th>
            </tr></thead>
            <tbody>{data.conversations.map((c) => (
              <Fragment key={c.id}>
                <tr>
                  <th scope="row" className="qp-query-cell">
                    <button type="button" className="qp-linkbutton qp-open" data-click="conversation" aria-expanded={isOpen(c)} onClick={() => setOpen(open.includes(c.id) ? open.filter((x) => x !== c.id) : [...open, c.id])}><Icon name="next" />{c.list[0]?.question}</button>
                    <small className="quiet"><code title={c.id}>{c.id.slice(0, 8)}</code> {c.list[0] && when(c.list[0].at)}</small>
                  </th>
                  <td className="qp-num" data-label="Questions">{c.answers}</td>
                  <td data-label="Asked for">{each(c.list.filter((a) => a.follows !== "reply").map((a) => kindName(a.kind)))}</td>
                  <td data-label="Author or book">{each(c.list.filter((a) => a.follows !== "reply").map(namedAs))}</td>
                  <td className="qp-num" data-label="Tokens">{(c.tokens_in + c.tokens_out).toLocaleString()}</td>
                  <td className="qp-num" data-label="Slowest answer">{millis(c.slowest)}</td>
                  <td className="qp-num" data-label="Statements backed">{backed(c)}</td>
                  <td data-label="Result">{(c.failures.length ? c.failures : ["none"]).map((f) => <Badge key={f} tone={result(f).tone}>{result(f).words}</Badge>)}</td>
                  <td data-label="Your votes"><Votes up={c.up} down={c.down} /></td>
                </tr>
                {isOpen(c) && <tr className="qp-inside"><td colSpan={9}><Inside c={c} /></td></tr>}
              </Fragment>
            ))}</tbody>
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

/** Each value once, in the order in which they came. "Not recorded" says something only when nothing else is known. */
const each = (values: string[]) => { const all = [...new Set(values)], known = all.filter((v) => v !== "not recorded"); return (known.length ? known : all).join(", ") || "only replies"; };

/** How conversations went on. These are signs and no verdicts, so they are counts without a target. */
const Turns = ({ f }: { f: Flow }) => (
  <dl className="qp-stats">
    <Stat name="Questions" value={f.questions.toLocaleString()} sub={`Last 30 days, ${f.later.toLocaleString()} of them after the first one`} />
    <Stat name="Asked again" value={of(f.again, f.later)} sub="later questions" note="Much the same words as an earlier question to the same agent in that conversation. It can mean that the answer did not help." />
    <Stat name="Went to another agent" value={of(f.handed, f.later)} sub="later questions" note="The question before it was answered by somebody else, such as Ask Bookhound and then the Interview Coach. You choose the agent, Bookhound never does." />
    <Stat name="Asked you back" value={of(f.asked_back, f.questions)} sub="questions" note="The name fitted several authors, so Bookhound asked which one you meant." />
  </dl>
);

// An image with a label is read by a screen reader. A label on a plain span is not.
const Votes = ({ up, down }: { up: number; down: number }) => (!up && !down ? <span className="quiet">none</span> : <span className="qp-votes">{up > 0 && <span role="img" aria-label={`${up} up`}><Icon name="good" />{up}</span>}{down > 0 && <span role="img" aria-label={`${down} down`}><Icon name="bad" />{down}</span>}</span>);

function Inside({ c }: { c: Conversation }) {
  return (
    <div className="qp-answers">
      <p className="qp-actions"><Link href={searchHref({ run: c.id })}>Open the conversation</Link>{c.session && <a href={c.session} target="_blank" rel="noreferrer">All its traces in Langfuse</a>}</p>
      <ol>{c.list.map((a) => <One key={a.id} a={a} />)}</ol>
    </div>
  );
}

/** One answer with every measure that it has. A measure that did not apply is left out, because "did not happen" is not "passed". */
function One({ a }: { a: RunRow }) {
  const reply = a.follows === "reply", later = followed(a.follows);
  const facts: [string, string][] = [
    ...(reply ? [] : [["Answered by", AGENTS[a.persona] ?? a.persona], ["Asked for", kindName(a.kind)], ...(a.meant ? [["You said", kindName(a.meant)]] : []), ["Author or book", namedAs(a)], ...(later ? [["Follows", later]] : [])] as [string, string][]),
    ["Time", millis(a.ms)], ["Tokens in", a.tokens_in.toLocaleString()], ["Tokens out", a.tokens_out.toLocaleString()], ["Model calls", a.calls_failed ? `${a.calls}, ${a.calls_failed} failed` : `${a.calls}`],
    ["Statements backed", backed(a)], ...Object.keys(MEASURES).filter((k) => a.measured[k] !== undefined).map((k): [string, string] => [MEASURES[k], measure(a.measured[k])]),
    ...(a.outcome ? [["Outcome", a.outcome === "outside" ? "not for the books" : a.outcome.replaceAll("_", " ")] as [string, string]] : []), ...(a.outlier && a.outlier !== "none" ? [["Unusual", a.outlier === "all_rounds" ? "used every round" : a.outlier] as [string, string]] : []),
    ["Preferences", a.personal ? "used" : "not used"], ...(a.reviewed === null ? [] : [["Your review", a.reviewed ? "good" : "not good"] as [string, string]]), ...(a.version ? [["Version", a.version] as [string, string]] : []),
  ];
  return (
    <li>
      <p><b>{a.question}</b> <Badge tone={result(a.failure).tone}>{result(a.failure).words}</Badge> {a.vote !== 0 && <Votes up={a.vote > 0 ? 1 : 0} down={a.vote < 0 ? 1 : 0} />}{a.reasons.length > 0 && <span className="quiet"> {a.reasons.join(", ").replaceAll("_", " ")}</span>}</p>
      <dl>{facts.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
      {a.trace && <a href={a.trace} target="_blank" rel="noreferrer">See every step in Langfuse</a>}
    </li>
  );
}
