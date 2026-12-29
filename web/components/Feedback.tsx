"use client";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "@/lib";
import look from "./Feedback.module.css";
import { Icon } from "./Icon";
import { Problem } from "./ui";

const REASONS = { out_of_date: "Out of date", inaccurate: "Inaccurate", wrong_sources: "Wrong sources", too_long: "Too long", too_short: "Too short" };
type Verdict = { good: boolean | null; reasons?: string[]; comment?: string; correction?: string };

/** Thumbs up or down on one answer. The press is saved at once, and a thumb down also asks why, which can be skipped. Pressing the chosen one again takes it back. */
export function Feedback({ run, page, vote = 0 }: { run: string; page: "ask" | "reader"; vote?: number }) {
  const [now, setNow] = useState(vote), [open, setOpen] = useState(false), [said, setSaid] = useState(""), [problem, setProblem] = useState("");
  const box = useRef<HTMLDivElement>(null), down = useRef<HTMLButtonElement>(null), order = useRef<Promise<unknown>>(Promise.resolve());
  useEffect(() => setNow(vote), [vote]);
  useEffect(() => { if (!said) return; const t = setTimeout(() => setSaid(""), 4000); return () => clearTimeout(t); }, [said]);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    addEventListener("pointerdown", away); addEventListener("keydown", esc);
    return () => { removeEventListener("pointerdown", away); removeEventListener("keydown", esc); };
  }, [open]);

  const close = () => { setOpen(false); down.current?.focus(); };
  // One after the other, so that the reasons can not arrive before the thumb that they explain.
  const save = (v: Verdict) => {
    setProblem(""); setSaid("");
    const sent = order.current.then(() => api(`/runs/${run}/feedback`, { body: { ...v, page } }));
    order.current = sent.catch(() => {});
    return sent;
  };
  const press = (value: 1 | -1) => {
    const before = now, next = now === value ? 0 : value;
    setNow(next); setOpen(next === -1);
    save({ good: next ? next === 1 : null }).then(() => setSaid(next ? "Thanks, saved" : "Taken back"), (e) => { setNow(before); setOpen(false); setProblem(e.message); });
  };
  return (
    <div className={look.feedback} data-surface="feedback" ref={box}>
      <button type="button" className={look.thumb} data-click="feedback.good" aria-pressed={now === 1} aria-label="Good answer" title="Good answer" onClick={() => press(1)}><Icon name="good" /></button>
      <button type="button" className={look.thumb} data-click="feedback.bad" aria-pressed={now === -1} aria-expanded={open} aria-label="Bad answer" title="Bad answer" ref={down} onClick={() => press(-1)}><Icon name="bad" /></button>
      <span className={look.said} role="status">{said}</span>
      {open && <Why onClose={close} onSend={(reasons, comment, correction) => save({ good: false, reasons, comment, correction }).then(() => { close(); setSaid("Thanks, saved"); })} />}
      <Problem text={problem} />
    </div>
  );
}

function Why({ onClose, onSend }: { onClose: () => void; onSend: (reasons: string[], comment: string, correction: string) => Promise<void> }) {
  const [reasons, setReasons] = useState<string[]>([]), [comment, setComment] = useState(""), [correction, setCorrection] = useState(""), [busy, setBusy] = useState(false), [problem, setProblem] = useState("");
  const panel = useRef<HTMLDivElement>(null);
  // Above the thumbs. Below them when a short answer leaves no room, and moved to the left when it would run off a narrow screen.
  useLayoutEffect(() => {
    const p = panel.current!, room = scroller(p);
    if (p.getBoundingClientRect().top - room.getBoundingClientRect().top + room.scrollTop < 8) p.dataset.below = "";
    const { left, right } = p.getBoundingClientRect(), edge = document.documentElement.clientWidth - 8;
    if (right > edge) p.style.left = `${Math.max(edge - right, 8 - left)}px`;
    p.scrollIntoView({ block: "nearest" });
    p.focus({ preventScroll: true });
  }, []);
  const toggle = (r: string) => setReasons((all) => (all.includes(r) ? all.filter((x) => x !== r) : [...all, r]));
  const send = () => { setBusy(true); setProblem(""); onSend(reasons, comment, correction).catch((x) => { setBusy(false); setProblem(x.message); }); };
  return (
    <div ref={panel} className={look.why} role="dialog" aria-labelledby="feedback-why" tabIndex={-1}>
      <header><b id="feedback-why">What was wrong?</b> <span>(optional)</span><button type="button" className="plain" data-click="feedback.close" aria-label="Close" title="Close" onClick={onClose}><Icon name="close" /></button></header>
      <div className={look.reasons}>{Object.entries(REASONS).map(([code, text]) => <button key={code} type="button" data-click="feedback.reason" aria-pressed={reasons.includes(code)} onClick={() => toggle(code)}>{text}</button>)}</div>
      <textarea rows={2} maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="Add a comment" aria-label="Comment" />
      <textarea rows={2} maxLength={4000} value={correction} onChange={(e) => setCorrection(e.target.value)} placeholder="What should it have said?" aria-label="Your correction" />
      <Problem text={problem} />
      <button type="button" className="main" data-click="feedback.send" onClick={send} disabled={busy || !(reasons.length || comment.trim() || correction.trim())}>Send</button>
    </div>
  );
}

/** What scrolls around an element: the panel beside a book, or the page itself. */
function scroller(el: HTMLElement): Element {
  for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) if (/auto|scroll/.test(getComputedStyle(p).overflowY)) return p;
  return document.scrollingElement!;
}
