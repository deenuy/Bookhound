"use client";
import Link from "next/link";
import { useState } from "react";
import { type Exercise, marked, returns } from "@/coach";
import { api, askStream, readHref, type Run } from "@/lib";
import { Answer, type Turn } from "./Ask";
import { Practice } from "./Practice";
import { Problem, useApi } from "./ui";
import css from "./Again.module.css";

type Question = { id: number; question: string; due: string; times: number; good: number; marks: { total: number; most: number }; exercise: Exercise | null; points: { text: string; pages: { document_id: number; page: number; title: string }[] }[] };
type Kept = { on: boolean; today: string; questions: Question[] };

/** One question. A reply is read by the same interviewer, and its marks set the day on which the question comes back. */
function Card({ q, on, due, onGone }: { q: Question; on: boolean; due: boolean; onGone: () => void }) {
  const [open, setOpen] = useState(false), [text, setText] = useState(""), [turn, setTurn] = useState<Turn | null>(null), [now, setNow] = useState(""), [problem, setProblem] = useState("");
  const [done, setDone] = useState(false), busy = !!turn && !turn.done && !problem;
  async function check(e: React.FormEvent) {
    e.preventDefault(); setProblem(""); setNow("Reading your reply");
    const question = text.trim();
    setTurn({ question, answer: "", draft: true, steps: [], sources: [], since: Date.now() });
    const got: { run?: Run } = {};
    try {
      await askStream({ question, practice: q.id, read_as: "explanation" }, (x) => {
        if (x.type === "step") setNow(x.text);
        else if (x.type === "error") setProblem(x.text);
        else if (x.type === "done") { const r = (got.run = x as Run); setTurn({ question, answer: r.answer, blocks: r.answer_blocks, sources: r.sources, checks: r.checks, steps: r.steps, id: r.id, ms: r.latency_ms, draft: false, done: true }); }
      }, new AbortController().signal); // leaving the page does not stop it, and the reply is then in the list of recent conversations
      if (got.run && marked(got.run.answer_blocks)) { const next = await api<Question>("/practice", { body: { run: got.run.id } }); setNow(returns(next.due)); setDone(true); } else setNow("");
    } catch (x) { setProblem((x as Error).message); }
  }
  const remove = () => confirm("Delete this question from your practice? Your conversations stay.") && api(`/practice/${q.id}`, { method: "DELETE" }).then(onGone, (e) => setProblem(e.message));
  return (
    <li>
      {q.exercise && open ? <Practice x={q.exercise} open /> : <h3>{q.question}</h3>}
      <p className="quiet">Last time {q.marks.total} of {q.marks.most}. Answered {q.times === 1 ? "once" : `${q.times} times`}.{!due && ` ${returns(q.due)}`}</p>
      {open && !turn?.done && <form onSubmit={check}>
        <textarea rows={4} maxLength={4000} value={text} aria-label="Your answer" placeholder="Explain it in your own words" onChange={(e) => setText(e.target.value)} />
        <button className="main" data-click="practice.check" disabled={busy || text.trim().length < 2}>Check my answer</button>
      </form>}
      {turn?.done && <Answer t={turn} compact={false} printing={false} extra={null} />}
      <p className={css.now} role="status">{problem ? "" : now}</p>
      <Problem text={problem} />
      {turn?.done && q.points.length > 0 && <details><summary>What the pages said last time</summary><ul>{q.points.map((p, i) => <li key={i}>{p.text} {p.pages.map((c, k) => <Link key={k} href={readHref(c, "answer")}>{c.title}, page {c.page}</Link>)}</li>)}</ul></details>}
      <p className={css.actions}>
        {on && !open && <button type="button" className={due ? "main" : undefined} data-click="practice.answer" onClick={() => setOpen(true)}>{due ? "Answer" : "Answer now"}</button>}
        {turn?.done && !done && <button type="button" data-click="practice.retry" onClick={() => { setTurn(null); setNow(""); }}>Try again</button>}
        {!busy && <button type="button" data-click="practice.delete" onClick={remove}>Delete</button>}
      </p>
    </li>
  );
}

/** What is due today, and what comes later. */
export function Due() {
  const { data, error, reload } = useApi<Kept>("/practice"), [problem, setProblem] = useState("");
  if (!data) return <Problem text={error} />;
  const due = data.questions.filter((q) => q.due <= data.today), later = data.questions.filter((q) => q.due > data.today);
  const all = () => confirm("Delete every question from your practice? This can not be undone. Your conversations and stories stay.") && api("/practice", { method: "DELETE" }).then(() => { setProblem(""); reload(); }, (e) => setProblem(e.message));
  const list = (of: Question[], isDue: boolean) => <ul className={css.list}>{of.map((q) => <Card key={q.id} q={q} on={data.on} due={isDue} onGone={reload} />)}</ul>;
  return (
    <section className={css.due}>
      <h2>Due today</h2>
      <p className="quiet">{due.length ? "A weak answer brings the question back tomorrow, and each good one brings it back later." : data.questions.length ? "Nothing is due today." : "After the interviewer has marked a reply, press Practise this again under the marks. The question then comes back here."}</p>
      {due.length > 0 && list(due, true)}
      {later.length > 0 && <details><summary>Later ({later.length})</summary>{list(later, false)}</details>}
      <Problem text={problem} />
      {data.questions.length > 1 && <p className={css.actions}><button type="button" data-click="practice.delete.all" onClick={all}>Delete all questions</button></p>}
    </section>
  );
}
