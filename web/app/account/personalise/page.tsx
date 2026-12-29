"use client";
import { useEffect, useRef, useState } from "react";
import { Answer, type Turn } from "@/components/Ask";
import { Icon } from "@/components/Icon";
import { Problem, useApi } from "@/components/ui";
import { api, tryStream } from "@/lib";
import { CHOICES, EMPTY, isEmpty, left, type Preferences, type Profile, same, WARMTH } from "@/preferences";
import { nameProblem, sorry } from "@/warmth";
import css from "./personalise.module.css";

export default function Page() {
  const { data, error, reload, setData } = useApi<Preferences>("/preferences");
  return (
    <div className={css.page}>
      <header>
        <h1>Personalise Ask Bookhound</h1>
        <p>This changes how answers are written. It never changes what your books say, the pages an answer cites, or when Bookhound says that it does not know.</p>
      </header>
      {error ? <><Problem text="Could not load your preferences." /><button onClick={() => reload()}>Try again</button></>
        : !data ? <p className="quiet">Loading your preferences.</p>
        : !data.on ? <p className="quiet">The owner of this library has not turned this on.</p>
        : <Form saved={data} onSaved={setData} />}
    </div>
  );
}

function Form({ saved, onSaved }: { saved: Preferences; onSaved: (p: Preferences) => void }) {
  const [p, setP] = useState<Profile>(saved.profile), [busy, setBusy] = useState(false), [problem, setProblem] = useState(""), [told, setTold] = useState("");
  const dirty = !same(p, saved.profile), wrongName = nameProblem(p.call_me);
  const set = (part: Partial<Profile>) => { setP({ ...p, ...part }); setTold(""); setProblem(""); };
  const store = (next: Profile, say: string) => {
    setBusy(true); setProblem("");
    api<Preferences>("/preferences", { method: "PUT", body: next }).then((now) => { onSaved(now); setP(now.profile); setTold(say); }, (e) => setProblem(`Your text is still here, but it could not be saved. ${e.message}`)).finally(() => setBusy(false));
  };
  const Words = (key: "about" | "how_to_answer", title: string, hint: string, example: string) => (
    <section className={css.card}>
      <label htmlFor={key}>{title}</label>
      <p id={`${key}-hint`}>{hint}</p>
      <textarea id={key} rows={3} maxLength={saved.most} value={p[key]} placeholder={example} aria-describedby={`${key}-hint`} onChange={(e) => set({ [key]: e.target.value })} />
      <small aria-live="polite">{left(p[key], saved.most)}</small>
    </section>
  );
  return (
    <>
      {Words("about", "About you", "In your own words. Only Ask Bookhound uses it, and nobody else sees it.", "For example: I lead a team that builds search, and I read mostly in the evening.")}
      <section className={css.card}>
        {(["length", "depth"] as const).map((key) => (
          <fieldset key={key}>
            <legend>{CHOICES[key].name}</legend>
            <p>{CHOICES[key].hint}</p>
            <div className={css.pills}>{CHOICES[key].options.map(([value, name]) => (
              <label key={name}><input type="radio" name={key} checked={p[key] === value} data-click={`personalise.${key}`} onChange={() => set({ [key]: value })} /><span>{name}</span></label>
            ))}</div>
          </fieldset>
        ))}
      </section>
      {Words("how_to_answer", "How should Bookhound answer?", "This applies to every answer. It wins over the choices above, and what you ask for in a question wins over both. The rules about sources stay on.", "For example: begin with the conclusion, and name the trade-offs.")}
      {saved.warmth && <section className={css.card}>
        <fieldset>
          <legend>Warmth</legend>
          <p>A friendly line before the answer, and one after it. Light has only the first. The answer itself stays the same.</p>
          <div className={css.pills}>{WARMTH.map(([value, name]) => (
            <label key={value}><input type="radio" name="warmth" checked={p.warmth === value} data-click="personalise.warmth" onChange={() => set({ warmth: value })} /><span>{name}</span></label>
          ))}</div>
        </fieldset>
        {p.warmth !== "off" && <fieldset>
          <legend>Your name</legend>
          <label className={css.tick}><input type="checkbox" checked={p.use_name} data-click="personalise.use-name" onChange={(e) => set({ use_name: e.target.checked })} />Use my name now and then</label>
          {p.use_name && <><label className={css.small} htmlFor="call_me">What to call you</label>
            <input id="call_me" className={css.line} value={p.call_me} maxLength={20} autoComplete="given-name" placeholder={saved.called} aria-invalid={!!wrongName} aria-describedby="call_me-hint" onChange={(e) => set({ call_me: e.target.value })} />
            <p id="call_me-hint" role="status">{wrongName || (saved.called ? `Empty means ${saved.called}, from your account.` : "Empty means that no name is used.")}</p></>}
        </fieldset>}
      </section>}
      <div className={css.save}>
        <p role="status">{dirty ? "You have changes that are not saved." : told || (saved.saved_at ? "Saved. Your answers use this." : "Nothing is saved yet. Bookhound answers in its usual way.")}</p>
        {!dirty && !isEmpty(saved.profile) && <button type="button" disabled={busy} data-click="personalise.clear" onClick={() => store(EMPTY, "Cleared. Bookhound answers in its usual way.")}>Clear all</button>}
        {dirty && <button type="button" disabled={busy} data-click="personalise.discard" onClick={() => { setP(saved.profile); setProblem(""); }}>Discard</button>}
        {dirty && <button type="button" className="main" disabled={busy || !!wrongName} data-click="personalise.save" onClick={() => store(p, "Saved. Your next question uses this.")}>{busy ? "Saving" : "Save changes"}</button>}
      </div>
      <Problem text={problem} />
      <Trial profile={wrongName ? { ...p, call_me: "" } : p} />
    </>
  );
}

/** One answer with what is on the form now, saved or not. The server keeps neither the question nor the answer. */
function Trial({ profile }: { profile: Profile }) {
  const [text, setText] = useState(""), [turn, setTurn] = useState<Turn | null>(null), [error, setError] = useState("");
  const stop = useRef<(() => void) | null>(null);
  useEffect(() => () => stop.current?.(), []);
  async function run(e: React.FormEvent) {
    e.preventDefault();
    const question = text.trim(), mine = new AbortController();
    if (question.length < 2 || stop.current) return;
    let id = "";
    stop.current = () => { mine.abort(); if (id) api(`/runs/${id}/stop`, { method: "POST", body: {} }).catch(() => {}); };
    setError("");
    setTurn({ question, answer: "", draft: true, steps: [], sources: [], since: Date.now() });
    const patch = (f: (t: Turn) => Partial<Turn>) => setTurn((t) => t && { ...t, ...f(t) });
    try {
      await tryStream({ question, profile }, (e) => {
        if (e.type === "started") { id = e.id; patch(() => ({ opening: e.opening })); }
        else if (e.type === "step") patch((t) => ({ steps: [...t.steps, e] }));
        else if (e.type === "sources") patch(() => ({ sources: e.sources }));
        else if (e.type === "reset") patch(() => ({ again: true }));
        else if (e.type === "token") patch((t) => ({ answer: t.again ? e.text : t.answer + e.text, again: false }));
        else if (e.type === "blocks") patch(() => ({ blocks: e.blocks }));
        else if (e.type === "error") { setError(e.text); patch((t) => ({ sorry: sorry(t.opening, e.code) })); }
        else if (e.type === "done") patch(() => ({ answer: e.answer, blocks: e.answer_blocks, sources: e.sources, checks: e.checks, steps: e.steps, ms: e.latency_ms, done: true, closing: e.closing }));
      }, mine.signal);
    } catch (e) {
      if (!mine.signal.aborted) setError((e as Error).message);
    } finally {
      stop.current = null;
      patch(() => ({ draft: false }));
    }
  }
  return (
    <section className={css.trial} aria-labelledby="trial">
      <h2 id="trial">Try a question</h2>
      <p>The answer uses what is on this page now, also before you save it. The question and the answer are not kept.</p>
      <form className="composer" onSubmit={run}>
        <input aria-label="A question to try" value={text} maxLength={2000} placeholder="Ask something that your library can answer" onChange={(e) => setText(e.target.value)} />
        {turn?.draft ? <button type="button" className="round" aria-label="Stop" data-click="personalise.stop" onClick={() => stop.current?.()}><Icon name="stop" /></button>
          : <button className="round main" aria-label="Try it" data-click="personalise.try" disabled={text.trim().length < 2}><Icon name="send" /></button>}
      </form>
      <Problem text={error} />
      {turn && <div className={css.answer}><Answer t={turn} compact={false} printing={false} extra={null} /></div>}
    </section>
  );
}
