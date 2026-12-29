"use client";
import { useState } from "react";
import type { Block } from "@/answer";
import { type Exercise, marked, returns } from "@/coach";
import { api } from "@/lib";
import css from "./Practice.module.css";

/** One question about a small table. The words above the table say that its data is made up, on the screen and on paper. */
export function Practice({ x, open, onAnswer }: { x: Exercise; open: boolean; onAnswer?: () => void }) {
  return (
    <section className={css.practice} aria-label="A question to practise">
      <p className={css.label}>{x.label}</p>
      <p>{x.setting}</p>
      <div className={css.scroll}><table>
        <thead><tr>{x.columns.map((c, i) => <th key={i} scope="col">{c}</th>)}</tr></thead>
        <tbody>{x.rows.map((r, i) => <tr key={i}>{r.map((c, k) => (k ? <td key={k}>{c}</td> : <th key={k} scope="row">{c}</th>))}</tr>)}</tbody>
      </table></div>
      <p className={css.question}>{x.question}</p>
      {!open && onAnswer && <button type="button" data-click="coach.answer" onClick={onAnswer}>Answer this</button>}
    </section>
  );
}

/** Keeps the question of a marked reply, so that it comes back on another day. */
export function KeepForPractice({ run, blocks }: { run: string; blocks?: Block[] | null }) {
  const [said, setSaid] = useState(""), [busy, setBusy] = useState(false);
  if (!marked(blocks)) return null;
  const keep = () => { setBusy(true); api<{ due: string }>("/practice", { body: { run } }).then((q) => setSaid(`${returns(q.due)} It is on the page Practise.`), (e) => { setSaid(e.message); setBusy(false); }); };
  return <p className={css.keep}><button type="button" data-click="practice.keep" disabled={busy} onClick={keep}>Practise this again</button> <span className="quiet" role="status">{said}</span></p>;
}
