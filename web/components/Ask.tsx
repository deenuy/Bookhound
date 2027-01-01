"use client";
import Link from "next/link";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { api, askStream, changed, readAlong, readHref, shorten, type Checks, type Run, type Source, type Step } from "@/lib";
import { type Block, drawable, followUps, notes, numbered } from "@/answer";
import { agentOf } from "@/agents";
import { another, asker, choices as plain, exercise, heard, openQuestion, otherLength, withPractice } from "@/coach";
import { loadAgents, useAgentBox, useAgents } from "./Agents";
import { Blocks } from "./Blocks";
import { Cite } from "./Cite";
import { Export } from "./Export";
import { Feedback } from "./Feedback";
import { Icon, type IconName } from "./Icon";
import { NameCheck } from "./NameCheck";
import { KeepForPractice, Practice } from "./Practice";
import { Copy, Prose } from "./Prose";
import { StoriesFor } from "./Stories";
import { Problem, Type } from "./ui";
import { type Closing, type Opening, sorry } from "@/warmth";
import look from "./Ask.module.css";

/** `id` is there as soon as the question is kept, and `done` when the answer is. */
export type Turn = { question: string; answer: string; blocks?: Block[] | null; draft: boolean; done?: boolean; steps: Step[]; sources: Source[]; checks?: Checks; id?: string; ms?: number; vote?: number; since?: number; again?: boolean; opening?: Opening; closing?: Closing; /** An apology, when it failed on our side */ sorry?: string; /** The agent that wrote it, when it was not Ask Bookhound itself */ persona?: string | null };

const SHOW = "Show me the answer"; // the server knows these words (ai/bookhound/agent/interviewer.py)
const upper = (s: string) => s[0].toUpperCase() + s.slice(1);

/** The agent, used on the search page and beside the reader. `scope` limits it to one open document, `notebook` to a selection. `run` opens a saved conversation. */
export function Ask({ initial, agent: first = "", run, scope, notebook, page, onCite, onSaved }: { initial?: string; /** Who answers from the start, an id from GET /personas */ agent?: string; run?: string; scope?: number; notebook?: number | null; page?: number; onCite?: (s: Source) => void; onSaved?: (first: string) => void }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { agents, names, ready } = useAgents(), [agent, setAgent] = useState(first), [talk, setTalk] = useState("short"), field = useRef<HTMLTextAreaElement>(null);
  const who = agents.find((a) => a.id === agent), call = useAgentBox({ agents, text, setText, box: field, chosen: agent, onChoose: setAgent, talk, onTalk: setTalk });
  const [picked, setPicked] = useState<string>(), [setting, setSetting] = useState(false); // a question of the interviewer that the reader chose, or "" for none of them
  const stop = useRef<AbortController | null>(null);
  const whole = useRef<HTMLDivElement>(null), follow = useRef(false);

  const patchAt = (at: number, f: (t: Turn) => Partial<Turn>) => setTurns((all) => all.map((t, i) => (i === at ? { ...t, ...f(t) } : t)));

  /** Reads the events of one answer into its turn, from a new question or from one that was going on when the page was opened. */
  async function receive(at: number, thread: string | undefined, open: (onEvent: (e: any) => void, signal: AbortSignal) => Promise<unknown>) {
    stop.current?.abort(); // an earlier answer is saved by now. Only its suggestions can still be on the way
    setError("");
    setBusy(true);
    const patch = (f: (t: Turn) => Partial<Turn>) => patchAt(at, f);
    const mine = (stop.current = new AbortController()), free = () => { if (stop.current === mine) setBusy(false); };
    try {
      const known = await loadAgents(); // asked for once, so this waits only the first time
      await open((e) => {
        if (e.type === "started") { patch(() => ({ id: e.id, since: Date.now() - (e.ms ?? 0), steps: [], answer: "", blocks: null, opening: e.opening, sorry: undefined })); changed(); onSaved?.(thread ?? e.id); } // the address holds it from now on, so a reload comes back here
        else if (e.type === "step") patch((t) => ({ steps: [...t.steps, e] })); // the suggestions come as a step after "done"
        else if (e.type === "sources") patch(() => ({ sources: e.sources }));
        else if (e.type === "reset") patch(() => ({ again: true })); // a second draft follows, and the first stays readable until it starts
        else if (e.type === "token") patch((t) => ({ answer: t.again ? e.text : t.answer + e.text, again: false }));
        else if (e.type === "blocks") patch(() => ({ blocks: e.blocks })); // half an answer while it is written, and then all of it
        else if (e.type === "error") { setError(e.text); patch((t) => ({ sorry: sorry(t.opening, e.code) })); }
        else if (e.type === "done") { const r = e as Run; patch(() => ({ answer: r.answer, blocks: r.answer_blocks, sources: r.sources, checks: r.checks, steps: r.steps, id: r.id, ms: r.latency_ms, persona: r.persona, draft: false, done: true, closing: e.closing })); setSetting(!!r.checks?.answered && !!agentOf(known.agents, r.persona)?.asks); free(); changed(); }
      }, mine.signal);
    } catch (e) {
      if (!mine.signal.aborted) setError((e as Error).message);
    } finally {
      if (stop.current === mine) setSetting(false);
      free();
      patch(() => ({ draft: false }));
    }
  }

  const asks = (question?: string) => (question ? agentOf(agents, asker(turns, question)?.persona) : undefined); // the agent that a question belongs to
  const waits = picked ?? openQuestion(turns), by = asks(waits), open = agents.length && (!who || (by ? by.id === who.id : who.asks)) ? waits : undefined; // another agent has nothing to do with it

  /** A text while a question of the interviewer is open goes with that question, and the server finds out whether it explains or asks. `reads` says it in place of the server. */
  function ask(question: string, reads?: { reply_to: string; read_as: "question" | "explanation" }, length?: { persona: string; talk: string }) {
    question = question.trim();
    if (!question || busy) return;
    const thread = turns.find((t) => t.id)?.id, history = turns.filter((t) => t.done && !t.checks?.marked).slice(-2).map((t) => ({ question: t.question, answer: t.answer }));
    setTurns((all) => [...all, { question, answer: "", draft: true, steps: [], sources: [], since: Date.now() }]);
    setText("");
    setPicked(undefined);
    follow.current = true;
    const to = length ? undefined : reads ?? (open ? { reply_to: open } : undefined), whom = asks(to?.reply_to)?.id ?? who?.id; // a reply goes to the one who asked
    void receive(turns.length, thread, (on, signal) => askStream({ question, document_id: scope, notebook_id: notebook, thread_id: thread, page, history, ...(whom ? { persona: whom } : {}), ...(who ? { talk } : {}), ...length, ...to }, on, signal));
  }

  /** Leaving the page does not stop an answer. This does. */
  function halt() {
    const id = turns.at(-1)?.id;
    if (id) api(`/runs/${id}/stop`, { body: {} }).catch(() => {});
    stop.current?.abort();
    setBusy(false);
  }

  useEffect(() => {
    if (!initial || !ready) return; // who can be asked has to be known first
    const t = setTimeout(() => ask(initial)); // deferred so a remount cancels it instead of asking twice
    return () => { clearTimeout(t); stop.current?.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial, ready]);

  useEffect(() => {
    if (!run) return;
    let live = true;
    Promise.all([api<(Run & { feedback: number | null })[]>(`/threads/${run}`), loadAgents()]).then(([all, known]) => {
      if (!live) return;
      setAgent(agentOf(known.agents, all.at(-1)?.persona)?.id ?? "");
      const at = all.length - 1, going = all[at].answer === null; // or it was cut off, which the answer service knows
      setTurns(all.map((r, i) => ({ question: r.question, answer: r.answer ?? "", blocks: r.answer_blocks, steps: r.steps, sources: r.sources, checks: r.answer === null ? undefined : r.checks, id: r.id, ms: r.latency_ms, draft: going && i === at, done: r.answer !== null, vote: r.feedback ?? 0, persona: r.persona })));
      if (going) void receive(at, run, (on, signal) => readAlong(all[at].id, on, signal));
    }, (e) => live && setError(e.message));
    return () => { live = false; stop.current?.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run]);

  // Leaving ends the conversation in the record, when that is on. It stops no answer, and the next question opens the conversation again.
  const thread = useRef<string>(undefined);
  useEffect(() => { thread.current = turns.find((t) => t.id)?.id; }, [turns]);
  useEffect(() => {
    const leave = () => { if (thread.current) navigator.sendBeacon(`/api/conversations/${thread.current}/close`, new Blob(["{}"], { type: "application/json" })); };
    addEventListener("pagehide", leave);
    return () => { removeEventListener("pagehide", leave); leave(); };
  }, []);

  // A new question rises to the top while its answer grows, and then stays there. The first move of the reader ends it, so nobody is pulled away from what they read.
  useEffect(() => { if (follow.current && busy) [...(whole.current?.querySelectorAll(".turn") ?? [])].at(-1)?.scrollIntoView({ block: "start" }); }, [turns, busy]);
  useEffect(() => {
    const kinds = ["wheel", "touchmove", "pointerdown", "keydown"] as const, end = () => { follow.current = false; };
    for (const k of kinds) addEventListener(k, end, { capture: true, passive: true });
    return () => { for (const k of kinds) removeEventListener(k, end, { capture: true }); };
  }, []);

  // On paper the sources are shown, and nothing links to this server, whose address is nobody else's business.
  const [printing, setPrinting] = useState(false);
  useEffect(() => {
    const on = () => flushSync(() => setPrinting(true)), off = () => setPrinting(false);
    addEventListener("beforeprint", on); addEventListener("afterprint", off);
    return () => { removeEventListener("beforeprint", on); removeEventListener("afterprint", off); };
  }, []);

  const done = turns.filter((t) => t.done);
  const next = busy ? [] : followUps(turns.at(-1)?.steps.find((s) => s.name === "suggest"));
  const choices = busy ? [] : turns.at(-1)?.steps.find((s) => s.choices)?.choices ?? [];
  const last = agentOf(agents, turns.at(-1)?.persona), more = open && by?.shows ? another(turns.at(-1), open) : undefined;
  const explain = (busy || !agents.length || !turns.length ? [] : plain(turns.at(-1)!)).filter((q) => q.question !== open);
  const other = busy || !last?.talk?.length ? undefined : last.talk.find((l) => l.value === otherLength(turns));
  return (
    <div ref={whole} className={`ask ${look.ask} ${scope ? look.panel : look.page}`} data-surface={scope ? "read.ask" : "ask"}>
      {turns.map((t, i) => <Answer key={i} t={t} onCite={onCite} compact={!!scope} again={busy ? undefined : () => ask(t.question)} printing={printing} by={t.persona ? names[t.persona] ?? t.persona : ""} voice={agentOf(agents, t.persona)?.who} open={open} onAnswer={busy || i < turns.length - 1 ? undefined : setPicked} onRead={busy ? undefined : (r) => ask(t.question, r)} extra={!busy && i === turns.length - 1 && <Export turns={done} pdf={!scope} />} />)}
      {choices.length > 0 && <ul className={look.people} aria-label="Which author do you mean?">{choices.map((c) => <li key={c.name}>
        <button type="button" data-click="author" onClick={() => ask(c.question)}><b>{c.name}</b>{c.count > 0 && <span>{c.count} {c.count === 1 ? "book" : "books"}</span>}</button>
        {c.books.length > 0 && <details><summary>Show books</summary><ul>{c.books.map((b) => <li key={b.id}><Link href={`/doc/${b.id}`}>{b.title}</Link></li>)}{c.count > c.books.length && <li>{c.count - c.books.length} more</li>}</ul></details>}
      </li>)}</ul>}
      {next.length > 0 && turns.at(-1)?.closing && <p className={look.lead}>{turns.at(-1)!.closing!.lead}</p>}
      {next.length > 0 && <ul className={look.next} aria-label="Questions to ask next">{next.map((q) => <li key={q.query}><button type="button" data-click="follow-up" title={q.query} onClick={() => ask(q.query)}><Icon name="follow" />{q.label}</button></li>)}</ul>}
      {setting && !turns.at(-1)?.steps.some((s) => s.name === "suggest") && <p className={look.setting} role="status">{last?.who ? `A question from ${last.who} follows` : "Setting a question to practise"}</p>}
      {!busy && !printing && agents.length > 0 && !last?.shows && turns.at(-1)?.checks?.marked && turns.at(-1)?.id && <KeepForPractice key={turns.at(-1)!.id} run={turns.at(-1)!.id!} blocks={turns.at(-1)!.blocks} />}
      {other && <ul className={look.next} aria-label="How long to speak"><li><button type="button" data-click="coach.length" onClick={() => ask(turns.at(-1)!.question, undefined, { persona: last!.id, talk: other.value })}><Icon name="again" />Say it in {other.name}</button></li></ul>}
      {explain.length > 0 && !last?.shows && <p className={look.lead}>Likely follow-ups</p>}
      {explain.length > 0 && <ul className={look.next} aria-label="Questions to explain">{explain.map((q) => <li key={q.question}><button type="button" data-click="coach.explain" aria-pressed={open === q.question} onClick={() => setPicked(q.question)}><b>{last?.shows ? "Also asked" : "Explain this"}</b>{q.question}</button></li>)}</ul>}
      <Problem text={error} />
      {!scope && !busy && <NameCheck text={text} notebook={notebook} onUse={setText} />}
      {open && !busy && <div className={look.open}>
        <div className={look.asks}><p><span>{upper(by?.who ?? "the interviewer")} asks</span> {open}</p>
          {by?.shows && <div><button type="button" className="link" data-click="exec.show" onClick={() => ask(SHOW, { reply_to: open, read_as: "explanation" })}>{SHOW}</button>{more && <button type="button" className="link" data-click="exec.another" onClick={() => setPicked(more)}>Ask me another</button>}</div>}</div>
        <button type="button" className="plain" data-click="coach.close" aria-label="Do not answer this" title="Do not answer this" onClick={() => setPicked("")}><Icon name="close" /></button>
      </div>}
      <form className={look.box} onSubmit={(e) => { e.preventDefault(); ask(text); }}>
        {call.lead}
        <textarea ref={field} rows={1} value={text} {...call.field} onChange={(e) => { setText(e.target.value); call.moved(e.target); }} onSelect={(e) => call.moved(e.currentTarget)} aria-label="Question"
          placeholder={open ? by?.shows ? "Answer in your own words, or ask a question" : "Explain it in your own words, or ask a question" : turns.length ? "Ask a follow-up" : scope ? "Ask about this document" : "Ask your library a question"}
          onKeyDown={(e) => { if (!call.key(e) && e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); ask(text); } }} />
        {busy ? <button type="button" className="main round" data-click="stop" aria-label="Stop" title="Stop" onClick={halt}><Icon name="stop" /></button>
          : <button className="main round" data-click="ask" aria-label="Ask" title="Ask" disabled={!text.trim()}><Icon name="send" /></button>}
      </form>
    </div>
  );
}

export function Answer({ t, onCite, compact, again, printing, extra, by, voice = "the interviewer", open: waiting, onAnswer, onRead }: { t: Turn; onCite?: (s: Source) => void; compact: boolean; again?: () => void; printing: boolean; extra: ReactNode; /** The name of the agent that wrote it */ by?: string; /** How the one who asks is called */ voice?: string; /** The question of the interviewer that is open */ open?: string; onAnswer?: (question: string) => void; onRead?: (r: { reply_to: string; read_as: "question" | "explanation" }) => void }) {
  const [show, setShow] = useState<"" | "list" | "text">(""); // the sources stay folded, so that the answer is easy to read
  const at = (n?: number) => t.sources.find((x) => x.n === n);
  const blocks = drawable(t.blocks), { of, list } = notes(t.answer, blocks, t.sources);
  const cite = (n: number, key: string, before?: number) => {
    const s = at(n), no = of.get(n);
    if (!s) return <span key={key} className="cite bad">{n}</span>;
    if (before !== undefined && before !== n && of.get(before) === no) return null; // two passages of one page
    if (printing) return <span key={key} className="cite">{no}</span>;
    return <Cite key={key} s={s} no={compact ? undefined : no} onCite={onCite} />;
  };
  const h = heard(t), x = exercise(t);
  const gone = (of?: "diagram" | "brief") => t.checks?.withdrawn?.filter((w) => w.of === of).length ?? 0, arrows = gone("diagram"), left = gone("brief"), entries = gone(), taken = arrows + left + entries; // the badge says what was taken out too: "8 of 8" beside a note on two empty entries read as a contradiction
  const c = t.checks, fine = !!c?.answered && !!c.complete && !c.unsupported.length;
  const whole = () => { const { answer, sources } = withPractice(numbered(t)); return [answer, sources.length ? `Sources\n${sources.map((s) => `[${s.n}] ${s.title}, page ${s.page}`).join("\n")}` : ""].filter(Boolean).join("\n\n"); };
  return (
    <section className="turn">
      <h2>{t.question}</h2>
      {by && t.done && <p className={look.by}><Icon name="user" />{by}</p>}
      {h?.read && t.done && t.question !== SHOW && <p className={look.read}>{h.read === "explanation" ? `Taken as your answer to ${voice}.` : `Answered as a question of yours. The question from ${voice} is still open.`} {onRead && <button type="button" className="link" data-click="coach.read" onClick={() => onRead({ reply_to: h.reply_to!, read_as: h.read === "explanation" ? "question" : "explanation" })}>{h.read === "explanation" ? "I was asking a question, answer it" : "That was my answer, mark it"}</button>}</p>}
      {t.opening && !c?.outside && <p className={look.warm}>{t.opening.text}</p>}
      <Work t={t} />
      {t.draft && t.opening && !t.answer && !t.blocks?.length && <Waiting since={t.since} opening={t.opening} />}
      <div aria-live="polite" aria-busy={t.draft}>{blocks ? <Blocks blocks={blocks} cite={cite} small={compact} /> : <Prose text={t.answer} cite={cite} small={compact} />}</div>
      {!t.draft && !t.done && <p className={look.cut}>{t.sorry ?? "This answer was not finished."} {again && <button type="button" className="link" data-click="again" onClick={again}>Ask again</button>}</p>}
      {c?.answered && !fine && <p className={look.part}>{!c.complete ? "The support check did not finish, so verify the citations yourself." : `${c.supported} of ${c.claims} statements are backed by the passages they cite. ${c.unsupported.length === 1 ? "This one is not" : "These are not"}:`}</p>}
      {!c?.marked && entries > 0 && <p className={look.part}>{entries === 1 ? "One table entry was" : `${entries} table entries were`} not backed by the passage {entries === 1 ? "it cites" : "they cite"}, so the table says Not covered there.</p>}
      {arrows > 0 && <p className={look.part}>{arrows === 1 ? "One arrow was" : `${arrows} arrows were`} not backed by the passage {arrows === 1 ? "it cites" : "they cite"}, so the diagram leaves {arrows === 1 ? "it" : "them"} out.</p>}
      {left > 0 && <p className={look.part}>{left === 1 ? "One statement was" : `${left} statements were`} left out, because no page backs {left === 1 ? "it" : "them"} as written.</p>}
      {!!c?.unsupported.length && <ul className={look.unsupported}>{c.unsupported.map((u, i) => <li key={i}>{u.text} <em>{u.reason}</em></li>)}</ul>}
      {t.done && t.closing && <p className={look.warm}>{t.closing.text}</p>}
      {t.done && t.id && !c?.asked_back && <div className={look.actions}>
        <Copy text={whole} label="Copy answer" />
        <Feedback run={t.id} page={compact ? "reader" : "ask"} vote={t.vote} />
        {list.length > 0 && !compact && <button type="button" className={look.toggle} data-click="sources" aria-expanded={show === "list"} onClick={() => setShow(show === "list" ? "" : "list")}><Icon name="book" />{list.length === 1 ? "Source" : "Sources"}</button>}
        {list.length > 0 && !compact && <button type="button" className={look.toggle} data-click="passages" aria-expanded={show === "text"} onClick={() => setShow(show === "text" ? "" : "text")}><Icon name="library" />{list.length === 1 ? "Passage" : "Passages"}</button>}
        {extra}
        {!compact && <Link className={look.toggle} href={`/quality?tab=answers&run=${t.id}`}><Icon name="quality" />Scores</Link>}
        {fine && c.claims > 0 && <span className={look.backed} title="Each statement was compared with the passage it cites"><Icon name="check" />{c.claims === 1 && !taken ? "Backed by its source" : `${c.supported} of ${c.claims} ${taken ? "shown " : ""}statements backed${taken ? `, ${taken} taken out` : ""}`}</span>}
      </div>}
      {t.done && list.length > 0 && (printing || (show && !compact)) && <section className={look.sources} aria-label="Sources"><h3>Sources</h3><ol>{list.map((s, i) => (
        <li key={s.n}><span className="cite">{i + 1}</span><div>{printing ? <b>{s.title}, page {s.page}</b> : <Link href={readHref(s, "answer")}>{s.title}, page {s.page}</Link>} <Type of={s.doc_type} />{(show === "text" || printing) && <p>{shorten(s.text, 220)}</p>}</div></li>
      ))}</ol></section>}
      {t.done && !printing && t.steps.some((s) => s.name === "stories") && <StoriesFor question={t.question} />}
      {t.done && x && <Practice x={x} open={waiting === x.question} onAnswer={onAnswer && (() => onAnswer(x.question))} />}
    </section>
  );
}

/** One line, once, when an answer takes long. It goes when the answer begins. */
function Waiting({ since, opening }: { since?: number; opening: Opening }) {
  const [due, setDue] = useState(false);
  useEffect(() => { const t = setTimeout(() => setDue(true), Math.max(0, (since ?? Date.now()) + opening.after * 1000 - Date.now())); return () => clearTimeout(t); }, [since, opening.after]);
  return due ? <p className={look.wait}>{opening.wait}</p> : null;
}

const ICONS: Record<string, IconName> = { guard: "check", author: "library", plan: "list", act: "search", reflect: "again", write: "notes", verify: "check", hear: "user", mark: "notes", stories: "user" };
const NOW: Record<string, string> = { guard: "Reading your question", author: "Planning the search", plan: "Searching your library", act: "Reading what was found", reflect: "Looking further", write: "Writing the answer", verify: "Finishing", hear: "Searching your library", mark: "Comparing your reply with the pages", stories: "Finishing" };
const SHOWN = 4;
const time = (ms: number) => { const s = Math.max(1, Math.round(ms / 1000)); return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`; };

/** What the agent did. Open while it searches, and one line that can be opened again once the answer starts. */
function Work({ t }: { t: Turn }) {
  const [now, setNow] = useState(Date.now), [open, setOpen] = useState<boolean | null>(null);
  useEffect(() => { if (!t.draft) return; const i = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(i); }, [t.draft]);
  const steps = t.steps.filter((s) => s.name !== "suggest"), last = steps.at(-1), shown = open ?? (t.draft && !t.answer && !t.blocks?.length);
  if (!t.draft && !steps.length) return null;
  const doing = !last ? "Planning the search" : last.name === "reflect" && !last.text.startsWith("Still") ? "Writing the answer" : last.name === "write" && (t.answer || t.blocks) ? "Writing and checking the answer" : NOW[last.name];
  return (
    <div className={look.work}>
      <button type="button" className={look.head} data-click="steps" aria-expanded={shown} onClick={() => setOpen(!shown)}>
        {t.draft && <i className={look.pulse} />}<span role="status">{t.draft ? doing : t.ms ? `Worked for ${time(t.ms)}` : "Stopped"}</span>{t.draft && t.since && <span className={look.clock}>{time(now - t.since)}</span>}<Icon name="next" />
      </button>
      {shown && steps.length > 0 && <ol className={look.steps}>{steps.map((s, i) => <li key={i}>
        <Icon name={ICONS[s.name] ?? "list"} />
        <div>
          {s.name === "plan" && (s.parts?.length ?? 0) > 1 ? <>Looking for {s.parts!.length} things<ul>{s.parts!.map((p, n) => <li key={n}>{p}</li>)}</ul></> : <span>{s.text}</span>}
          {s.query && <q>{s.query}</q>}
          {s.found !== undefined && !s.books?.length && <span className={look.clock}>{s.found ? `${s.found} new passages` : "nothing new"}</span>}
          {!!s.books?.length && <p className={look.books}>{s.books.slice(0, SHOWN).map((b) => t.draft ? <span key={b.id}><Icon name="book" /><b>{b.title}</b></span> : <Link key={b.id} href={`/doc/${b.id}`} title={b.title}><Icon name="book" /><b>{b.title}</b></Link>)}{s.books.length > SHOWN && <span>{s.books.length - SHOWN} more</span>}</p>}
        </div>
      </li>)}</ol>}
    </div>
  );
}
