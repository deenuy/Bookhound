"use client";
import { useEffect, useRef, useState } from "react";
import { numbered } from "@/answer";
import { withPractice } from "@/coach";
import type { Step } from "@/lib";
import { fileName, toMarkdown } from "@/markdown";
import { Icon } from "./Icon";
import look from "./Ask.module.css";

/** Saves the conversation as a file. Everything is made on this page. A PDF goes through the print window of the browser, so its text can be searched and copied. */
export function Export({ turns, pdf }: { turns: (Parameters<typeof toMarkdown>[0][number] & { blocks?: unknown; steps?: Step[] })[]; pdf: boolean }) {
  const [open, setOpen] = useState(false), box = useRef<HTMLDivElement>(null), button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); button.current?.focus(); } };
    addEventListener("pointerdown", away); addEventListener("keydown", esc);
    return () => { removeEventListener("pointerdown", away); removeEventListener("keydown", esc); };
  }, [open]);

  const name = fileName(turns[0].question);
  const markdown = () => {
    setOpen(false);
    const url = URL.createObjectURL(new Blob([toMarkdown(turns.map((t) => withPractice(numbered(t))))], { type: "text/markdown;charset=utf-8" }));
    Object.assign(document.createElement("a"), { href: url, download: `${name}.md` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  };
  const print = () => {
    setOpen(false);
    const title = document.title; // the browser suggests it as the name of the file
    document.title = name;
    addEventListener("afterprint", () => { document.title = title; }, { once: true });
    setTimeout(() => window.print()); // after the menu has gone
  };
  return (
    <div className={look.export} ref={box}>
      <button type="button" className={look.toggle} data-click="export" aria-expanded={open} ref={button} onClick={() => setOpen(!open)}><Icon name="export" />Export</button>
      {open && <div className={look.choices} role="group" aria-label="Export this conversation">
        {pdf && <button type="button" data-click="export.pdf" onClick={print}><b>PDF</b><span>Choose Save as PDF in the print window</span></button>}
        <button type="button" data-click="export.markdown" onClick={markdown}><b>Markdown</b><span>With its tables, code and formulas</span></button>
      </div>}
    </div>
  );
}
