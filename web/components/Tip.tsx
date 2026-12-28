"use client";
import { useEffect, useId, useState, type ReactNode } from "react";
import { Icon } from "./Icon";

/** An "i" that shows a short note on hover, focus or tap. It is placed on the window, so a scrolling table does not cut it off. */
export function Tip({ label, children }: { label: string; children: ReactNode }) {
  const [at, setAt] = useState<{ x: number; y: number } | null>(null), id = useId();
  const show = (e: { currentTarget: HTMLElement }) => {
    const r = e.currentTarget.getBoundingClientRect();
    setAt({ x: Math.min(Math.max(r.left + r.width / 2, 140), innerWidth - 140), y: r.bottom + 8 });
  };
  const hide = () => setAt(null);
  useEffect(() => {
    if (!at) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") hide(); };
    addEventListener("keydown", esc); addEventListener("scroll", hide, true);
    return () => { removeEventListener("keydown", esc); removeEventListener("scroll", hide, true); };
  }, [at]);
  return (
    <>
      <button type="button" className="plain tip" aria-label={label} aria-describedby={at ? id : undefined} onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide} onClick={show}><Icon name="info" /></button>
      {at && <span role="tooltip" id={id} className="tooltip" style={{ left: at.x, top: at.y }}>{children}</span>}
    </>
  );
}
