"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Icon } from "@/components/Icon";
import { useApi } from "@/components/ui";
import { useAddress } from "./address";
import { Inspect } from "./Inspect";
import { millis, of, plural, result, when, type Conversation, type Conversations as Data, type Flow } from "./model";
import { Card, Chips, Inspector, Named, Retry, Skeleton, useWide } from "./parts";

const SHOW = [["all", "All"], ["look", "Needs review"], ["down", "Thumbs down"]] as const;

/** The conversations in a list, and everything that was measured about the selected one beside it. The list names the worst fault of each, because an average would hide the one bad answer. */
export function Conversations() {
  const params = useSearchParams(), change = useAddress(), wide = useWide();
  const run = params.get("run"), show = SHOW.find(([key]) => key === params.get("show"))?.[0] ?? "all", from = Math.max(0, Math.floor(Number(params.get("from"))) || 0);
  const { data, error, reload } = useApi<Data>(run ? `/quality/conversations?run=${encodeURIComponent(run)}` : `/quality/conversations?show=${show}&offset=${from}`);
  // With room for both, the newest conversation is open until another one is chosen or the details are closed. Over the page, nothing opens by itself.
  const pick = params.get("pick"), chosen = pick === "none" ? null : run ? data?.conversations[0]?.id ?? null : pick ?? (wide ? data?.conversations[0]?.id ?? null : null);
  const listed = data?.conversations.find((c) => c.id === chosen);
  const other = useApi<Data>(chosen && data && !listed ? `/quality/conversations?run=${encodeURIComponent(chosen)}` : null); // it stays selected when a filter or another page no longer lists it
  const selected = listed ?? other.data?.conversations.find((c) => c.id === chosen);
  const [folds, setFolds] = useState<Record<string, boolean>>({ answer: true }); // kept here, so that the same parts are open for the next conversation
  // The keyboard goes back to the row, but only once the details are gone: as long as they lie over the page, nothing under them takes the focus.
  const back = useRef<string | null>(null);
  const close = () => { back.current = chosen; change({ pick: "none" }); };
  useEffect(() => {
    if (chosen || !back.current) return;
    document.getElementById(`pick-${back.current}`)?.focus({ preventScroll: true });
    back.current = null;
  }, [chosen]);
  const details = chosen && data && (
    <Inspector title="Conversation details" wide={wide} onClose={close}>
      {selected ? <Inspect key={selected.id} c={selected} folds={folds} setFold={(key, on) => setFolds((f) => (f[key] === on ? f : { ...f, [key]: on }))} /> : other.error ? <Retry text="This conversation could not be opened." again={other.reload} /> : other.data ? <p className="quiet">This conversation is no longer kept.</p> : <Skeleton lines={6} what="the conversation" />}
    </Inspector>
  );
  return (
    <>
      {run ? <p className="qp-parts"><Link href="/quality?tab=answers">Show all conversations</Link></p> : data ? data.flow && <Turns f={data.flow} /> : !error && <div className="qp-strip"><Skeleton lines={2} what="the figures" /></div>}
      <div className={details && wide ? "qp-split" : undefined}>
        <Card id="conversations" title="Conversations" side={run ? undefined : "All time, newest first"}>
          {!run && <Chips label="Which conversations" items={SHOW} on={show} onPick={(key) => change({ show: key === "all" ? null : key, from: null })} />}
          {error && <Retry text={error} again={reload} />}
          {!data ? !error && <Skeleton lines={8} what="the conversations" /> : !data.conversations.length ? <p className="qp-empty quiet">{EMPTY[from ? "past" : show]}</p>
            : <ul className="qp-list qp-picks">{data.conversations.map((c) => <Row key={c.id} c={c} on={c.id === chosen} pick={() => change({ pick: c.id })} />)}</ul>}
          {data && !run && data.total > data.page && <div className="qp-actions">
            <button type="button" disabled={!from} onClick={() => change({ from: from > data.page ? `${from - data.page}` : null })}>Newer</button>
            <button type="button" disabled={from + data.page >= data.total} onClick={() => change({ from: `${from + data.page}` })}>Older</button>
            <span className="quiet">{Math.min(from + 1, data.total)} to {Math.min(from + data.page, data.total)} of {data.total.toLocaleString()}</span>
          </div>}
        </Card>
        {details}
      </div>
    </>
  );
}

const EMPTY = { all: "No questions were asked yet. Ask one under New search, and it is listed here.", look: "No conversation needs review. That is no proof that every answer is right: it means that no fault was detected and no thumb went down.", down: "No answer has a thumbs down.", past: "There are no conversations this far back." };

function Row({ c, on, pick }: { c: Conversation; on: boolean; pick: () => void }) {
  const first = c.list[0];
  if (!first) return null;
  const found = (c.failures.length ? c.failures : ["none"]).map(result), bad = found.some((f) => f.tone === "problem" || f.tone === "warn");
  return (
    <li>
      <button type="button" id={`pick-${c.id}`} className="qp-pick" data-click="conversation" aria-pressed={on} onClick={pick}>
        <span className="qp-pick-text"><strong>{first.question}</strong>
          <small><time dateTime={first.at}>{when(first.at)}</time><span className={bad ? "qp-bad" : undefined}>{found.map((f) => f.words).join(", ")}</span>{c.answers > 1 && <span>{plural(c.answers, "question")}</span>}</small></span>
        <Votes up={c.up} down={c.down} />
        <span className="qp-pick-time"><span className="sr-only">Slowest answer </span>{millis(c.slowest)}</span>
        <Icon name="next" />
      </button>
    </li>
  );
}

/** How conversations went on. These are signs and no verdicts, so they are counts without a target. All five are of the same 30 days: each conversation has one first question, and the others are follow-ups. */
function Turns({ f }: { f: Flow }) {
  const all: [name: string, value: string, sub?: string, note?: string][] = [
    ["Conversations", (f.questions - f.later).toLocaleString()], ["Questions", f.questions.toLocaleString()],
    ["Repeated questions", of(f.again, f.later), "follow-ups", "Much the same words as an earlier question to the same agent in that conversation. It can mean that the answer did not help."],
    ["Agent changes", of(f.handed, f.later), "follow-ups", "The question before it was answered by another agent, such as Ask Bookhound and then the Interview Coach. You choose the agent, Bookhound never does."],
    ["Clarifications", of(f.asked_back, f.questions), "questions", "The name fitted several authors, so Bookhound asked which one you meant."],
  ];
  return <dl className="qp-strip">{all.map(([name, value, sub, note]) => <div key={name}><dt><Named name={name} note={note} /></dt><dd><span>{value}</span>{sub && <small>{sub}</small>}</dd></div>)}</dl>;
}

// An image with a label is read by a screen reader. A label on a plain span is not. Most answers have no vote, and that is not worth a word on every row.
export const Votes = ({ up, down }: { up: number; down: number }) => (!up && !down ? null : <span className="qp-votes">{up > 0 && <span role="img" aria-label={`${up} up`}><Icon name="good" />{up}</span>}{down > 0 && <span role="img" aria-label={`${down} down`}><Icon name="bad" />{down}</span>}</span>);
