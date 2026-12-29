"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib";
import { open, type Spelling, use, worth } from "@/names";
import look from "./NameCheck.module.css";

const PAUSE = 700; // ms without a key before the question is looked at

/** Offers the right spelling of an author or a title while a question is written. It never changes the text by itself, and when the check fails nothing is shown. */
export function NameCheck({ text, notebook, onUse }: { text: string; notebook?: number | null; onUse: (text: string) => void }) {
  const [found, setFound] = useState<Spelling[]>([]), [kept, setKept] = useState<string[]>([]);
  useEffect(() => {
    if (!worth(text)) return;
    let live = true;
    const t = setTimeout(() => api<{ suggestions: Spelling[] }>("/names/check", { body: { text, notebook_id: notebook ?? null } }).then((r) => live && setFound(r.suggestions), () => live && setFound([])), PAUSE);
    return () => { live = false; clearTimeout(t); };
  }, [text, notebook]);
  const s = open(found, text, kept);
  return (
    <div role="status" className={look.check}>
      {s && <p>Did you mean <b>{s.to}</b>?
        <button type="button" data-click="names.use" onClick={() => onUse(use(text, s))}>Use it</button>
        <button type="button" className="plain" data-click="names.keep" onClick={() => setKept([...kept, s.from])}>Keep mine</button>
      </p>}
    </div>
  );
}
