"use client";
import Link from "next/link";
import { useState } from "react";
import { Candidates } from "./Candidates";
import { Prose } from "@/components/Prose";
import { Problem, useApi } from "@/components/ui";
import { api, readHref, type Run } from "@/lib";
import { kindName, KINDS } from "../quality/model";

type Count = { name: string; n: number };
type Failed = { id: string; question: string; step: string | null; note: string; mode: string | null };
type Opinion = { evaluator: "analyst" | "judge"; verdicts: Record<string, string>; step: string | null; failure: string | null; why: string };
type Next = Run & { chosen: string | null; reasons: string[] | null; comment: string | null; correction: string | null; trace: string | null };
type Reviews = { next: Next | null; waiting: number; done: number; good: number; modes: Count[]; paths: Count[]; failed: Failed[] };

// In the order they happen, because only the first thing that went wrong counts. What follows from it is not a second mistake.
const STEPS: [string, string][] = [["library", "The books do not hold it, or the page was read badly"], ["plan", "It looked for the wrong thing"], ["act", "The right page was not found"],
  ["reflect", "It stopped looking too early"], ["write", "It had the right page and wrote the wrong thing"], ["verify", "It let a wrong statement through"]];
type Taken = { kind: string | null; named: string[] };
const ENOUGH = 20;
const CHOSEN: Record<string, string> = { random: "Chosen at random, so that the figures are fair.", disagreement: "Two evaluators do not agree on this one.", unclear: "An evaluator was not sure.", author: "It may credit the wrong person.", thumb: "You pressed thumbs down." };
const words = (code: string) => code.replaceAll("_", " ");

export default function Page() {
  const { data, error, reload } = useApi<Reviews>("/reviews");
  const [step, setStep] = useState(""), [note, setNote] = useState(""), [mode, setMode] = useState(""), [problem, setProblem] = useState(""), [busy, setBusy] = useState(false), [opinions, setOpinions] = useState<Opinion[]>([]);
  const [kind, setKind] = useState(""), [who, setWho] = useState<"" | "nobody" | "somebody">(""), [name, setName] = useState(""), [taken, setTaken] = useState<Taken | null>(null);
  if (!data) return <Problem text={error} />;
  const r = data.next, bad = data.done - data.good;
  const save = (id: string, body: object) => { setBusy(true); return api<{ evaluators: Opinion[]; taken?: Taken }>(`/reviews/${id}`, { method: "PUT", body }).then((saved) => { setOpinions(saved.evaluators); setTaken("kind" in body || "named" in body ? saved.taken ?? null : null); setKind(""); setWho(""); setName(""); setStep(""); setNote(""); setMode(""); setProblem(""); reload(); }, (e) => setProblem(e.message)).finally(() => setBusy(false)); };
  // Left out when nothing was chosen, so that an answer without a label is not counted as one.
  const understood = () => ({ ...(kind ? { kind } : {}), ...(who === "nobody" ? { named: "" } : who === "somebody" && name.trim() ? { named: name.trim() } : {}) });
  const names = <datalist id="modes">{data.modes.map((m) => <option key={m.name} value={m.name} />)}</datalist>;
  return (
    <div className="quality review">
      <h1>Review answers</h1>
      <p className="quiet">Read one answer, decide whether it is good, and if not, say what went wrong first. {data.done} read, {data.good} good, {data.waiting} waiting.</p>
      <Problem text={problem || error} />
      {names}
      {taken && <section role="status"><h3>What Bookhound had understood</h3><p>It took the question for: <b>{kindName(taken.kind).toLowerCase()}</b>. Author or book: <b>{taken.named.join(", ") || "none"}</b>.</p></section>}
      {opinions.length > 0 && <section role="status"><h3>What the evaluators said about the answer you just read</h3>
        <ul>{opinions.map((o) => <li key={o.evaluator}><b>{o.evaluator === "judge" ? "Judge" : "Error analyst"}</b>: {Object.entries(o.verdicts).map(([k, v]) => `${words(k)} ${v}`).join(", ")}{o.step && `. First step that failed: ${o.step}`}{o.failure && `, ${words(o.failure)}`}. <span className="quiet">{o.why}</span></li>)}</ul></section>}
      {r ? <section key={r.id}>
        <h2>{r.question}</h2>
        {r.chosen && <p className="quiet">{CHOSEN[r.chosen]}</p>}
        <Prose text={r.answer} cite={(n, key) => <span key={key} className="cite">{n}</span>} />
        {(r.comment || r.correction || !!r.reasons?.length) && <section><h3>What you said when you read it</h3>
          {!!r.reasons?.length && <p>{r.reasons.map(words).join(", ")}</p>}{r.comment && <p>{r.comment}</p>}{r.correction && <p><b>It should have said:</b> {r.correction}</p>}</section>}
        {r.trace && <p><a href={r.trace} target="_blank" rel="noreferrer">Open the trace in Langfuse</a></p>}
        <details><summary>{r.sources.length} passages it had</summary><ol>{r.sources.map((s) => <li key={s.n} value={s.n}><Link href={readHref(s, "review")} target="_blank">{s.title}, page {s.page}</Link>{s.cited ? "" : <span className="quiet"> not cited</span>}<p className="quiet">{s.text}</p></li>)}</ol></details>
        <details><summary>{r.steps.length} steps it took</summary><ol>{r.steps.map((s, i) => <li key={i}><b>{s.name}</b> {s.text} {s.query && <span className="quiet">{s.query}</span>}</li>)}</ol></details>
        <form onSubmit={(e) => e.preventDefault()}>
          <h3>What had you asked for?</h3>
          <p className="quiet">You can leave this open. It shows whether Bookhound understood the question, which is something else than a good answer. You see what it had understood after you decide.</p>
          <label>The question asked for <select value={kind} onChange={(e) => setKind(e.target.value)}><option value="">Not said</option>{Object.entries(KINDS[r.persona ?? ""] ?? KINDS[""]).map(([code, text]) => <option key={code} value={code}>{text}</option>)}</select></label>
          <fieldset><legend>Did it name an author or a book?</legend>
            <label><input type="radio" name="who" checked={who === "nobody"} onChange={() => setWho("nobody")} /> No</label>{" "}
            <label><input type="radio" name="who" checked={who === "somebody"} onChange={() => setWho("somebody")} /> Yes</label></fieldset>
          {who === "somebody" && <label>Which one? With several, put a semicolon between them<input maxLength={200} value={name} onChange={(e) => setName(e.target.value)} /></label>}
        </form>
        <p><button className="primary" disabled={busy} data-click="review.good" onClick={() => save(r.id, { good: true, ...understood() })}>Good answer</button></p>
        <form onSubmit={(e) => { e.preventDefault(); save(r.id, { good: false, step, note, mode: mode || undefined, ...understood() }); }}>
          <h3>Or: what went wrong first?</h3>
          {STEPS.map(([name, text]) => <label key={name}><input type="radio" name="step" value={name} checked={step === name} onChange={() => setStep(name)} /> {text} <span className="quiet">{name}</span></label>)}
          <label>What you saw, in your own words<textarea rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} /></label>
          <label>Name of this kind of mistake, once you know it<input list="modes" maxLength={60} value={mode} onChange={(e) => setMode(e.target.value)} /></label>
          <button disabled={busy || !step || !note.trim()} data-click="review.bad">Not good</button>
        </form>
      </section> : <p>{data.done ? "You have read every answer." : <>Nothing to read yet. <Link href="/search">Ask your library something</Link> first.</>}</p>}
      {bad > 0 && <section>
        <h2>What goes wrong</h2>
        <p className="quiet">{bad < ENOUGH ? `${bad} of about ${ENOUGH} mistakes. Keep reading until new ones stop appearing, then fix the most common.` : "Fix the most common first."}</p>
        <table><thead><tr><th>From one step to the one that failed</th><th>Times</th></tr></thead><tbody>{data.paths.map((p) => <tr key={p.name}><th>{p.name}</th><td>{p.n}</td></tr>)}</tbody></table>
        {data.modes.length > 0 && <table><thead><tr><th>Kind of mistake</th><th>Times</th><th>Of all answers read</th></tr></thead><tbody>{data.modes.map((m) => <tr key={m.name}><th>{m.name}</th><td>{m.n}</td><td>{Math.round((100 * m.n) / data.done)}%</td></tr>)}</tbody></table>}
        <h3>Your notes</h3>
        <p className="quiet">Read them together and give the same name to notes that describe the same mistake.</p>
        <ul>{data.failed.map((f) => <li key={f.id}>{f.note} <span className="quiet">{f.question}</span> <input aria-label={`Kind of mistake: ${f.note}`} list="modes" maxLength={60} defaultValue={f.mode ?? ""} placeholder="Name it"
          onBlur={(e) => { const name = e.target.value.trim(); if (name !== (f.mode ?? "")) save(f.id, { good: false, step: f.step ?? undefined, note: f.note, mode: name || undefined }); }} /></li>)}</ul>
      </section>}
      <Candidates />
    </div>
  );
}
