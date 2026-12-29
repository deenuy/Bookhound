"use client";
import Link from "next/link";
import { type CSSProperties, useEffect, useId, useState } from "react";
import { createPortal } from "react-dom";
import { brief } from "@/answer";
import { readHref, shorten, type Source } from "@/lib";
import css from "./Cite.module.css";

/**
 * The book and page behind a statement. It opens the page, and shows the passage on hover or focus.
 * `short` leaves the title out: beside an open book, or when the chip before it names the same one.
 */
export function Cite({ s, short, onCite }: { s: Source; short?: boolean; onCite?: (s: Source) => void }) {
  const [at, setAt] = useState<{ x: number; y: number; above: boolean } | null>(null), id = useId(), open = !!at;
  const show = (e: { currentTarget: Element }) => {
    const r = e.currentTarget.getClientRects()[0] ?? e.currentTarget.getBoundingClientRect(), above = r.bottom > innerHeight * 0.6;
    setAt({ x: r.left + r.width / 2, y: above ? r.top : r.bottom, above });
  };
  const hide = () => setAt(null);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") hide(); };
    addEventListener("keydown", esc); addEventListener("scroll", hide, true);
    return () => { removeEventListener("keydown", esc); removeEventListener("scroll", hide, true); };
  }, [open]);
  const more = { className: `cite ${css.chip}`, "aria-label": `${s.title}, page ${s.page}`, "aria-describedby": at ? id : undefined, "data-click": "citation", onMouseEnter: show, onMouseLeave: hide, onFocus: show, onBlur: hide };
  const face = <>{!short && <span>{brief(s.title)}</span>}<b>p.{s.page}</b></>;
  return (
    <>
      {onCite ? <button type="button" {...more} onClick={() => { hide(); onCite(s); }}>{face}</button> : <Link {...more} href={readHref(s, "answer")}>{face}</Link>}
      {at && createPortal(<span role="tooltip" id={id} className={at.above ? `${css.card} ${css.above}` : css.card} style={{ "--x": `${at.x}px`, "--y": `${at.y}px` } as CSSProperties}>
        <b>{s.title}</b><i>Page {s.page}{s.section ? `, ${s.section}` : ""}</i><span>{shorten(s.text, 320)}</span></span>, document.body)}
    </>
  );
}
