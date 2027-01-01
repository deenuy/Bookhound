"use client";
import Link from "next/link";
import { useEffect, useRef, useSyncExternalStore, type ReactNode } from "react";
import { Icon } from "@/components/Icon";
import { Tip } from "@/components/Tip";
import { Problem } from "@/components/ui";
import { shortId, type Tone } from "./model";

/** A name with its note. The last word and the "i" stay together, so the icon never drops to a line of its own. */
export function Named({ name, note, label }: { name: string; note?: string; label?: string }) {
  const at = name.lastIndexOf(" ");
  const head = at < 0 ? "" : name.slice(0, at + 1), last = at < 0 ? name : name.slice(at + 1);
  return <>{head}<span className="qp-last">{last}{note && <> <Tip label={label ?? `What ${name.toLowerCase()} means`}>{note}</Tip></>}</span></>;
}

/** One figure, with its name and, on hover, focus or press, what it means. */
export function Stat({ name, value, sub, note }: { name: string; value: ReactNode; sub?: ReactNode; note?: string }) {
  return (
    <div className="qp-stat">
      <dt><Named name={name} note={note} /></dt>
      <dd className={typeof value === "string" && value.startsWith("none") ? "qp-value qp-none" : "qp-value"}>{value}</dd>
      {sub && <dd className="quiet">{sub}</dd>}
    </div>
  );
}

/** One section of the page. All of them look the same, so that a tab reads as one list of answers to one question. */
export function Card({ id, title, side, children }: { id: string; title: string; side?: ReactNode; children: ReactNode }) {
  return (
    <section id={id} className="qp-card" aria-labelledby={`${id}-title`}>
      <header className="qp-head"><h2 id={`${id}-title`}>{title}</h2>{typeof side === "string" ? <span className="quiet">{side}</span> : side}</header>
      {children}
    </section>
  );
}

/** The parts of a tab. One is open at a time, so that a long tab does not have to be scrolled to find the part that is wanted. */
export const Segments = ({ items, on, onPick, side }: { items: readonly (readonly [key: string, name: string, ...rest: unknown[]])[]; on: string; onPick: (key: string) => void; side?: ReactNode }) => (
  <div className="qp-parts">
    <div className="segmented" role="group" aria-label="Parts of this tab">{items.map(([key, name]) => <button key={key} type="button" aria-pressed={on === key} onClick={() => onPick(key)}>{name}</button>)}</div>
    {side && <span className="quiet">{side}</span>}
  </div>
);

/** Filters of a list. A count says how many there are before it is pressed. */
export const Chips = ({ label, items, on, onPick }: { label: string; items: readonly (readonly [key: string, name: string, count?: number, tone?: Tone])[]; on: string; onPick: (key: string) => void }) => (
  <div className="qp-chips" role="group" aria-label={label}>
    {items.map(([key, name, count, tone]) => <button key={key} type="button" className="qp-chip" aria-pressed={on === key} onClick={() => onPick(key)}>{tone && <i className={`qp-dot ${tone}`} aria-hidden="true" />}{name}{count !== undefined && <span className="qp-chip-count">{count}</span>}</button>)}
  </div>
);

/** A question or a search with its id in front, so that two with the same words can be told apart and one can be named exactly. */
export const Asked = ({ id, text }: { id: string; text: string }) => <><code className="qp-id" title={id}>{shortId(id)}</code>: {text}</>;

/** Grey lines in the place of what is still on its way, so that the page does not jump. */
export const Skeleton = ({ lines = 4, what }: { lines?: number; what: string }) => (
  <div className="qp-skeleton" role="status"><span className="sr-only">Loading {what}</span>{Array.from({ length: lines }, (_, i) => <i key={i} aria-hidden="true" />)}</div>
);

/** What went wrong and a way to try again, because most faults here are a service that is just starting. */
export const Retry = ({ text, again }: { text: string; again: () => void }) => <div className="qp-retry"><Problem text={text} /><button type="button" onClick={again}>Try again</button></div>;

const WIDE = "(min-width: 1100px)";
const watch = (tell: () => void) => { const m = matchMedia(WIDE); m.addEventListener("change", tell); return () => m.removeEventListener("change", tell); };
/** Whether a list and its details fit side by side. */
export const useWide = () => useSyncExternalStore(watch, () => matchMedia(WIDE).matches, () => false);

/** The details of what is selected: beside the list on a wide window, and over the page on a narrow one. Escape closes both. */
export function Inspector({ title, wide, onClose, children }: { title: string; wide: boolean; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null), close = useRef(onClose);
  close.current = onClose;
  useEffect(() => { if (!wide) box.current?.showModal(); }, [wide]);
  useEffect(() => {
    if (!wide) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented && !document.querySelector("[role=tooltip], .notice-panel, .menu, dialog[open]")) close.current(); };
    addEventListener("keydown", esc, true);
    return () => removeEventListener("keydown", esc, true);
  }, [wide]);
  const inside = <>
    <header className="qp-head"><h2>{title}</h2><button type="button" className="plain" aria-label={`Close ${title.toLowerCase()}`} title="Close" onClick={onClose}><Icon name="close" /></button></header>
    {children}
  </>;
  return wide ? <aside className="qp-card qp-inspector" aria-label={title}>{inside}</aside>
    : <dialog ref={box} className="qp-drawer" aria-label={title} onCancel={(e) => { e.preventDefault(); onClose(); }} onClick={(e) => e.target === box.current && onClose()}><div>{inside}</div></dialog>;
}

/** What to do when a kind of evaluation has never run. The command is folded away: the page never runs one itself. */
export function Empty({ title, text, command }: { title: string; text: string; command: string }) {
  return (
    <div className="qp-empty">
      <h3>{title}</h3>
      <p className="quiet">{text}</p>
      <details className="qp-dev">
        <summary>For developers</summary>
        <p className="quiet">Run this on the computer that holds the library, in the ai folder of the repository. It can take a long time and uses the model that search and answers share, so run it when nobody is waiting for an answer.</p>
        <pre><code>uv run {command}</code></pre>
      </details>
    </div>
  );
}

/** The developer commands of a section, folded. Shown below the figures they produce, for the person who maintains the library. */
export function Dev({ children }: { children: ReactNode }) {
  return <details className="qp-dev"><summary>For developers</summary><div className="qp-devbody">{children}</div></details>;
}

/** A link to a document, shown as its title in plain text. Titles are never used as markup. */
export const DocLink = ({ id, title }: { id: number; title: string }) => <Link href={`/doc/${id}`}>{title}</Link>;

export const Badge = ({ tone, children }: { tone: Tone; children: ReactNode }) => <span className={`qp-badge ${tone}`}>{children}</span>;
