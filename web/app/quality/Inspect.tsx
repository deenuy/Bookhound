"use client";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { Cite } from "@/components/Cite";
import { Icon } from "@/components/Icon";
import { Copy, Prose } from "@/components/Prose";
import { useApi } from "@/components/ui";
import { readHref, searchHref, type Run } from "@/lib";
import { Votes } from "./Conversations";
import { AGENTS, backed, followed, kindName, MEASURES, measure, millis, namedAs, plural, result, shortId, type Conversation, type RunRow } from "./model";
import { Badge, Retry, Skeleton } from "./parts";

type Fact = [name: string, value: ReactNode];
const Facts = ({ list }: { list: Fact[] }) => <dl className="qp-pairs">{list.map(([name, value]) => value != null && value !== false && value !== "" && <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>;
type Folds = { folds: Record<string, boolean>; setFold: (key: string, on: boolean) => void };

/** One conversation: what it came to, and then each answer with the evidence behind it. The text comes from the same place as the saved conversation on the Ask page, and only when it is opened here. */
export function Inspect({ c, ...folding }: { c: Conversation } & Folds) {
  const { data, error, reload } = useApi<Run[]>(`/threads/${encodeURIComponent(c.id)}`);
  const [at, setAt] = useState(0), a = c.list[at] ?? c.list[0];
  if (!a) return <p className="quiet">This conversation has no questions.</p>;
  const asked = [...new Set(c.list.filter((x) => x.follows !== "reply").map((x) => kindName(x.kind)))];
  return (
    <div className="qp-inspect">
      <p className="qp-ids"><code title={a.id}>{shortId(a.id)}</code><Copy text={() => a.id} label="Copy the id of this answer" /></p>
      <h3 className="qp-question">{a.question}</h3>
      <p className="qp-results"><Badge tone={result(a.failure).tone}>{result(a.failure).words}</Badge><Votes up={a.vote > 0 ? 1 : 0} down={a.vote < 0 ? 1 : 0} /></p>
      <Facts list={[["Detected intent", asked.join(", ")], ["Questions", c.answers], ["Slowest answer", millis(c.slowest)], ["Tokens", (c.tokens_in + c.tokens_out).toLocaleString()], ["Supported claims", backed(c)]]} />
      {c.list.length > 1 && <ol className="qp-turns" aria-label="Questions in this conversation">{c.list.map((x, i) => <li key={x.id}><button type="button" aria-pressed={i === at} onClick={() => setAt(i)}><span>{i + 1}</span>{x.question}</button></li>)}</ol>}
      <One key={a.id} a={a} saved={data?.find((r) => r.id === a.id) ?? null} waiting={!data && !error} problem={error} again={reload} {...folding} />
      <p className="qp-actions"><Link href={searchHref({ run: c.id })}>Open the conversation</Link>{a.trace && <a href={a.trace} target="_blank" rel="noreferrer">Trace in Langfuse</a>}{c.list.length > 1 && c.session && <a href={c.session} target="_blank" rel="noreferrer">All its traces</a>}</p>
    </div>
  );
}

/** One answer under the questions that a person asks about it. A measure that did not apply is left out, because "did not happen" is not "passed". */
function One({ a, saved, waiting, problem, again, folds, setFold }: { a: RunRow; saved: Run | null; waiting: boolean; problem: string; again: () => void } & Folds) {
  const reply = a.follows === "reply", measured = (...keys: string[]) => keys.filter((k) => a.measured[k] !== undefined).map((k): Fact => [MEASURES[k], measure(a.measured[k])]);
  const fold = (key: string, title: string, side: string | null, body: ReactNode) => (
    <details key={key} className="qp-fold" open={!!folds[key]} onToggle={(e) => setFold(key, e.currentTarget.open)}><summary><Icon name="next" /><span>{title}</span>{side && <small className="quiet">{side}</small>}</summary><div>{body}</div></details>
  );
  /** What needs the saved text, with a word for each reason why it is not there. */
  const text = (body: (r: Run) => ReactNode) => (saved ? body(saved) : waiting ? <Skeleton lines={3} what="the answer" /> : problem ? <Retry text={problem} again={again} /> : <p className="quiet">Nothing was kept for this answer.</p>);
  const sources = saved?.sources ?? [], cited = sources.filter((s) => s.cited).length, searches = (saved?.steps ?? []).filter((s) => s.query);
  const doubts = saved?.checks.unsupported ?? [], out = saved?.checks.withdrawn ?? [];
  return (
    <>
      {fold("answer", "Answer", null, text((r) => r.answer ? <Prose small text={r.answer} cite={(n, key) => { const s = r.sources.find((x) => x.n === n); return s ? <Cite key={key} s={s} no={n} /> : <span key={key} className="cite">{n}</span>; }} /> : <p className="quiet">There is no answer to this question.</p>))}
      {fold("retrieval", "Retrieval and citations", saved && `${plural(sources.length, "passage")}, ${cited} cited`, text(() => <>
        {searches.length > 0 && <><h4>Searches</h4><ul className="qp-plain">{searches.map((s, i) => <li key={i}><span>{s.query}</span><small className="quiet">{[s.found !== undefined && `${s.found} found`, millis(s.ms)].filter(Boolean).join(", ")}</small></li>)}</ul></>}
        {sources.length > 0 ? <><h4>Passages</h4><ol className="qp-plain">{sources.map((s) => <li key={s.n}><span>{s.n}. <Link href={readHref(s, "review")}>{s.title}, page {s.page}</Link></span><small className="quiet">{s.cited ? "cited" : "not cited"}</small></li>)}</ol></> : <p className="quiet">No passage was used.</p>}
        <Facts list={measured("recovery_success", "evidence_gain")} />
      </>))}
      {fold("claims", "Claim verification", backed(a), <>
        {doubts.length > 0 && <><h4>Not supported</h4><ul className="qp-plain">{doubts.map((u, i) => <li key={i}><span>{u.text}</span><small className="quiet">{u.reason}</small></li>)}</ul></>}
        {out.length > 0 && <><h4>Taken out of the answer</h4><ul className="qp-plain">{out.map((u, i) => <li key={i}><span>{u.text}</span><small className="quiet">{u.reason}</small></li>)}</ul></>}
        <p className="quiet">The model that wrote the answer compares each claim with the passage it cites, so this is an estimate and not a verdict of a person. No fault detected does not mean that the answer is right.</p>
      </>)}
      {fold("intent", "Detected intent", reply ? "a reply" : null, reply ? <p className="quiet">This was a reply to a practice question, and not a question for the library.</p> : <Facts list={[["Agent", AGENTS[a.persona] ?? a.persona], ["Detected intent", kindName(a.kind)], ["You said", a.meant && kindName(a.meant)], ["Author or book", namedAs(a)], ["Follow-up", followed(a.follows)], ["Outcome", a.outcome && (a.outcome === "outside" ? "declined, not for the books" : a.outcome === "asked_back" ? "clarification" : a.outcome.replaceAll("_", " "))], ...measured("constraint_preserved", "format_compliance", "cells_withdrawn")]} />)}
      {fold("feedback", "Your feedback", null, <><Facts list={[["Thumb", a.vote > 0 ? "up" : a.vote < 0 ? "down" : "none given"], ["Reasons", a.reasons.join(", ").replaceAll("_", " ")], ["Your review", a.reviewed === null ? "not reviewed" : a.reviewed ? "good" : "not good"]]} />{a.reviewed === null && <p><Link href="/review">Review answers</Link></p>}</>)}
      {fold("cost", "Latency, tokens and version", millis(a.ms), <Facts list={[["Latency", millis(a.ms)], ["Tokens in", a.tokens_in.toLocaleString()], ["Tokens out", a.tokens_out.toLocaleString()], ["Model calls", a.calls_failed ? `${a.calls}, ${a.calls_failed} failed` : `${a.calls}`], ...measured("arguments_valid"), ["Unusual", a.outlier && a.outlier !== "none" && (a.outlier === "all_rounds" ? "used every round" : a.outlier)], ["Preferences", a.personal ? "used" : "not used"], ["Bookhound", a.version]]} />)}
    </>
  );
}
