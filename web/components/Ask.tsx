"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, askStream, changed, readHref, shorten, type Checks, type Run, type Source, type Step } from "@/lib";
import { Problem, Type } from "./ui";

type Turn = { question: string; answer: string; draft: boolean; steps: Step[]; sources: Source[]; checks?: Checks; id?: string; ms?: number; vote?: number };

/** The agent, used on the search page and beside the reader. `scope` limits it to one open document, `notebook` to a selection. `run` opens a saved conversation. */
export function Ask({ initial, run, scope, notebook, page, onCite, onSaved }: { initial?: string; run?: string; scope?: number; notebook?: number | null; page?: number; onCite?: (s: Source) => void; onSaved?: (first: string) => void }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const stop = useRef<AbortController | null>(null);

  async function ask(question: string) {
    question = question.trim();
    if (!question || busy) return;
    const thread = turns.find((t) => t.id)?.id;
    const history = turns.filter((t) => t.id).slice(-2).map((t) => ({ question: t.question, answer: t.answer }));
    const patch = (f: (t: Turn) => Partial<Turn>) => setTurns((all) => all.map((t, i) => (i === all.length - 1 ? { ...t, ...f(t) } : t)));
    setTurns((all) => [...all, { question, answer: "", draft: true, steps: [], sources: [] }]);
    setText("");
    setError("");
    setBusy(true);
    const mine = (stop.current = new AbortController());
    try {
      await askStream({ question, document_id: scope, notebook_id: notebook, thread_id: thread, page, history }, (e) => {
        if (e.type === "step") patch((t) => ({ steps: [...t.steps, e] }));
        else if (e.type === "sources") patch(() => ({ sources: e.sources }));
        else if (e.type === "reset") patch(() => ({ answer: "" }));
        else if (e.type === "token") patch((t) => ({ answer: t.answer + e.text }));
        else if (e.type === "error") setError(e.text);
        else if (e.type === "done") { const r = e as Run; patch(() => ({ answer: r.answer, sources: r.sources, checks: r.checks, steps: r.steps, id: r.id, ms: r.latency_ms, draft: false })); changed(); onSaved?.(thread ?? r.id); }
      }, mine.signal);
    } catch (e) {
      if (!mine.signal.aborted) setError((e as Error).message);
    } finally {
      if (stop.current === mine) setBusy(false);
      patch(() => ({ draft: false }));
    }
  }

  useEffect(() => {
    if (!initial) return;
    const t = setTimeout(() => ask(initial)); // deferred so a remount cancels it instead of asking twice
    return () => { clearTimeout(t); stop.current?.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial]);

  useEffect(() => {
    if (!run) return;
    let live = true;
    api<(Run & { feedback: number | null })[]>(`/threads/${run}`).then((all) => live && setTurns(all.map((r) => ({ question: r.question, answer: r.answer, steps: r.steps, sources: r.sources, checks: r.checks, id: r.id, ms: r.latency_ms, draft: false, vote: r.feedback ?? 0 }))), (e) => live && setError(e.message));
    return () => { live = false; };
  }, [run]);

  return (
    <div className="ask">
      {turns.map((t, i) => <Answer key={i} t={t} onCite={onCite} compact={!!scope} />)}
      <Problem text={error} />
      <form onSubmit={(e) => { e.preventDefault(); ask(text); }}>
        <textarea rows={2} value={text} onChange={(e) => setText(e.target.value)} aria-label="Question"
          placeholder={turns.length ? "Ask a follow-up" : scope ? "Ask about this document" : "Ask your library a question"}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(text); } }} />
        {busy ? <button type="button" onClick={() => { stop.current?.abort(); setBusy(false); }}>Stop</button> : <button className="main" disabled={!text.trim()}>Ask</button>}
      </form>
    </div>
  );
}

function Answer({ t, onCite, compact }: { t: Turn; onCite?: (s: Source) => void; compact: boolean }) {
  const [vote, setVote] = useState(t.vote ?? 0);
  const cite = (n: number, key: string) => {
    const s = t.sources.find((x) => x.n === n);
    if (!s) return <span key={key} className="cite bad">{n}</span>;
    const label = `${s.title}, page ${s.page}`;
    return onCite ? <button key={key} className="cite" title={label} onClick={() => onCite(s)}>{n}</button>
      : <Link key={key} className="cite" title={label} href={readHref(s, "answer")}>{n}</Link>;
  };
  const cited = t.sources.filter((s) => s.cited);
  const c = t.checks;
  return (
    <section className="turn">
      <h2>{t.question}</h2>
      <div className="reply">
      <details className="trace" open={t.draft}>
        <summary>{t.draft ? t.steps.at(-1)?.text ?? "Planning" : `${t.steps.length} steps in ${((t.ms ?? 0) / 1000).toFixed(1)} s`}</summary>
        <ol>{t.steps.map((s, i) => <li key={i}><b>{STEP_NAMES[s.name]}</b> {s.text}{s.query && <q>{s.query}</q>}{s.found !== undefined && <span> {s.found} new passages</span>}</li>)}</ol>
      </details>
      <div className="prose" aria-live="polite">
        {t.answer.split(/\n{2,}/).filter(Boolean).map((p, i) => (
          <p key={i}>{p.split(/(\[[\d,\s]+\])/).map((x, j) => (/^\[[\d,\s]+\]$/.test(x) ? x.match(/\d+/g)!.map((n, k) => cite(Number(n), `${j}-${k}`)) : x))}</p>
        ))}
      </div>
      {c?.answered && (
        <p className={c.unsupported.length || !c.complete ? "badge part" : "badge ok"}>
          {!c.complete ? "The support check did not finish, so verify the citations yourself." : c.claims === 1 ? (c.supported ? "The one statement here is backed by the passage it cites." : "The one statement here is not backed by the passage it cites.") : `${c.supported} of ${c.claims} statements are backed by the passages they cite.`}
        </p>
      )}
      {!!c?.unsupported.length && <ul className="unsupported">{c.unsupported.map((u, i) => <li key={i}>{u.text} <em>{u.reason}</em></li>)}</ul>}
      {!compact && cited.length > 0 && (
        <ol className="sources">{cited.map((s) => (
          <li key={s.n}><span className="cite">{s.n}</span><div><Link href={readHref(s, "answer")}>{s.title}, page {s.page}</Link> <Type of={s.doc_type} /><p>{shorten(s.text, 220)}</p></div></li>
        ))}</ol>
      )}
      {t.id && <div className="vote"><span>Was this right?</span>{([[1, "Yes"], [-1, "No"]] as const).map(([v, l]) => (
        <button key={v} aria-pressed={vote === v} onClick={() => { setVote(v); api(`/runs/${t.id}/feedback`, { body: { feedback: v } }).catch(() => setVote(0)); }}>{l}</button>))}</div>}
      </div>
    </section>
  );
}

const STEP_NAMES: Record<string, string> = { plan: "Plan", act: "Search", reflect: "Reflect", write: "Write", verify: "Check" };
