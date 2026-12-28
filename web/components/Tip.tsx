"use client";
import { type CSSProperties, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { age } from "@/age";
import { Icon } from "./Icon";
import css from "./Tip.module.css";

/**
 * A short note on hover, focus or a press. The button shows an "i", or the `face` it is given, such as the icon of a state.
 * With a face, `label` has to say everything, because the note is then not read out a second time.
 * The note is placed on the window and not in the page, so a scrolling table does not cut it off.
 */
export function Tip({ label, face, children }: { label: string; face?: ReactNode; children: ReactNode }) {
  const [at, setAt] = useState<{ x: number; y: number; above: boolean } | null>(null), id = useId(), button = useRef<HTMLButtonElement>(null);
  const show = () => {
    const r = button.current!.getBoundingClientRect(), above = r.bottom > innerHeight * 0.8;
    setAt({ x: r.left + r.width / 2, y: above ? r.top : r.bottom, above });
  };
  const hide = () => setAt(null);
  const open = !!at;
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") hide(); };
    const elsewhere = (e: PointerEvent) => { if (!button.current?.contains(e.target as Node)) hide(); };
    // The Tab key can scroll a table to the button it reaches. The note then goes along, as long as its button can be seen.
    const moved = () => {
      const b = button.current, r = b?.getBoundingClientRect();
      if (b && r && document.activeElement === b && b.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2))) show(); else hide();
    };
    addEventListener("keydown", esc); addEventListener("pointerdown", elsewhere); addEventListener("scroll", moved, true);
    return () => { removeEventListener("keydown", esc); removeEventListener("pointerdown", elsewhere); removeEventListener("scroll", moved, true); };
  }, [open]);
  return (
    <>
      <button ref={button} type="button" className={`plain ${css.tip}`} aria-label={label} aria-describedby={at && !face ? id : undefined} onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide} onClick={show}>{face ?? <Icon name="info" />}</button>
      {at && createPortal(<span role="tooltip" id={id} className={at.above ? `${css.note} ${css.above}` : css.note} style={{ "--x": `${at.x}px`, "--y": `${at.y}px` } as CSSProperties}>{children}</span>, document.body)}
    </>
  );
}

const exact = (at: string) => new Date(at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

/** How long ago, in as few letters as possible or in words. The exact time is in the note. It is as fresh as the last render of the page. */
export function Age({ at, words }: { at: string; words?: boolean }) {
  const a = age(at);
  return <Tip label={`${a.long}, ${exact(at)}`} face={<time dateTime={at}>{words ? a.long : a.short}</time>}>{exact(at)}</Tip>;
}
