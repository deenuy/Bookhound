"use client";
import Link from "next/link";
import { useState } from "react";
import { Prose } from "@/components/Prose";
import { Problem, useApi } from "@/components/ui";
import { api, readHref, type Run } from "@/lib";

type Candidate = Pick<Run, "id" | "question" | "answer" | "sources"> & { failure: string | null; follow_up: boolean; comment: string; correction: string; up: number; down: number; answers: number };
type Decided = { id: number; question: string; status: "approved" | "rejected" | "duplicate" | "archived"; answerable: string | null; half: "tune" | "held_out"; pages: number; again: boolean };
type Examples = { candidates: Candidate[]; total: number; page: number; decided: Decided[] };
type Place = { document_id: number; page: number };

const ANSWERABLE: [string, string][] = [["yes", "Yes"], ["partly", "Only a part of it"], ["no", "No, so a refusal is right"]];
/** The book and the page in the address of the reader, such as /read/12?page=40. */
const place = (address: string): Place | null => { const m = address.match(/\/read\/(\d+)\?(?:.*&)?page=(\d+)/); return m ? { document_id: Number(m[1]), page: Number(m[2]) } : null; };
const same = (a: Place, b: Place) => a.document_id === b.document_id && a.page === b.page;

/** Answers that were judged, waiting for a person to make a test question of them or not. Only the owner sees this, because the tests run for everyone. */
export function Candidates() {
  const [offset, setOffset] = useState(0), { data, reload } = useApi<Examples>(`/examples?offset=${offset}`), [problem, setProblem] = useState("");
  if (!data) return null; // also for a reader who is not the owner
  const tests = data.decided.filter((d) => d.status === "approved"), held = tests.filter((d) => d.half === "held_out").length;
  const archive = (id: number) => api(`/examples/${id}/archive`, { method: "POST" }).then(() => { setProblem(""); reload(); }, (e) => setProblem(e.message));
  return (
    <section aria-labelledby="tests">
      <h2 id="tests">Test questions</h2>
      <p className="quiet">A vote says whether an answer pleased you, and not whether it was right. So a question that you judged becomes a test question only when you say which pages answer it. {tests.length} approved, {held} of them held out, {data.total} waiting.</p>
      <Problem text={problem} />
      {data.candidates.map((c) => <Decide key={c.id} c={c} tests={tests} done={() => { setOffset(0); reload(); }} />)}
      {data.total > data.page && <p><button disabled={!offset} onClick={() => setOffset(offset - data.page)}>Newer</button> <button disabled={offset + data.page >= data.total} onClick={() => setOffset(offset + data.page)}>Older</button></p>}
      {tests.length > 0 && <details><summary>{tests.length} approved</summary><ul>{tests.map((t) => (
        <li key={t.id}>{t.question} <span className="quiet">Number {t.id}, {t.half === "held_out" ? "held out, so its result is only in the totals" : "for improving"}, {t.answerable === "no" ? "should be refused" : `${t.pages} right ${t.pages === 1 ? "page" : "pages"}`}.</span>
          {t.again && <b> You disliked a newer answer to it.</b>} <button aria-label={`Take out: ${t.question}`} onClick={() => archive(t.id)}>Take out</button></li>))}</ul></details>}
    </section>
  );
}

function Decide({ c, tests, done }: { c: Candidate; tests: Decided[]; done: () => void }) {
  const [question, setQuestion] = useState(c.question), [answerable, setAnswerable] = useState(""), [pages, setPages] = useState<Place[]>([]), [address, setAddress] = useState(""), [answer, setAnswer] = useState(c.correction), [twin, setTwin] = useState("");
  const [problem, setProblem] = useState(""), [busy, setBusy] = useState(false);
  const save = (body: object) => { setBusy(true); api(`/examples/${c.id}`, { method: "PUT", body }).then(done, (e) => setProblem(e.message)).finally(() => setBusy(false)); };
  const mark = (p: Place) => setPages((now) => (now.some((x) => same(x, p)) ? now.filter((x) => !same(x, p)) : [...now, { document_id: p.document_id, page: p.page }]));
  const add = () => { const p = place(address); if (!p) return setProblem("Open the right page in the reader and paste its address."); if (!pages.some((x) => same(x, p))) mark(p); setAddress(""); setProblem(""); };
  const shown = c.sources.filter((s, i) => c.sources.findIndex((x) => same(x, s)) === i), others = pages.filter((p) => !shown.some((s) => same(s, p))), needed = answerable && answerable !== "no";
  return (
    <details>
      <summary>{c.question} <span className="quiet">{[c.down && `${c.down} down`, c.up && `${c.up} up`, c.correction && "corrected", c.answers > 1 && `${c.answers} answers`].filter(Boolean).join(", ")}</span></summary>
      <Prose text={c.answer} cite={(n, key) => <span key={key} className="cite">{n}</span>} />
      {c.comment && <p><b>You said:</b> {c.comment}</p>}
      {c.failure === "wrong_author" && <p><b>This answer may credit the wrong person.</b> Write what a right answer says.</p>}
      <form onSubmit={(e) => { e.preventDefault(); save({ status: "approved", question, answerable, pages: needed ? pages : [], answer }); }}>
        <label>The question{c.follow_up && ", written so that it can be understood without the conversation"}<textarea rows={2} maxLength={2000} required value={question} onChange={(e) => setQuestion(e.target.value)} /></label>
        <fieldset><legend>Can your library answer it?</legend>{ANSWERABLE.map(([v, text]) => <label key={v}><input type="radio" name={`a-${c.id}`} value={v} checked={answerable === v} onChange={() => setAnswerable(v)} /> {text} </label>)}</fieldset>
        {needed && <fieldset><legend>Which pages answer it?</legend>
          {shown.map((s) => <div key={s.n}><label><input type="checkbox" checked={pages.some((p) => same(p, s))} onChange={() => mark(s)} /> {s.title}, page {s.page}</label> <Link href={readHref(s, "review")} target="_blank">Read</Link></div>)}
          {others.map((p) => <div key={`${p.document_id}-${p.page}`}><label><input type="checkbox" checked onChange={() => mark(p)} /> Document {p.document_id}, page {p.page}</label></div>)}
          <label>Another page, by its address in the reader<input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="/read/12?page=40" /></label> <button type="button" disabled={!address.trim()} onClick={add}>Add page</button>
        </fieldset>}
        <label>What a right answer says<textarea rows={2} maxLength={4000} value={answer} onChange={(e) => setAnswer(e.target.value)} /></label>
        <Problem text={problem} />
        <p><button className="primary" disabled={busy || !answerable || !question.trim() || (!!needed && !pages.length)} data-click="examples.approve">Make it a test question</button> <button type="button" disabled={busy} data-click="examples.reject" onClick={() => save({ status: "rejected" })}>Not a test question</button></p>
        {tests.length > 0 && <p><label>The same as <select value={twin} onChange={(e) => setTwin(e.target.value)}><option value="">choose one</option>{tests.map((t) => <option key={t.id} value={t.id}>{t.question}</option>)}</select></label> <button type="button" disabled={busy || !twin} data-click="examples.duplicate" onClick={() => save({ status: "duplicate", duplicate_of: Number(twin) })}>It is a duplicate</button></p>}
      </form>
    </details>
  );
}
