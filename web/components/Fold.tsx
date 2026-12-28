"use client";
import { type ReactNode, useEffect, useState } from "react";
import { readPref, savePref } from "@/prefs";
import { Icon } from "./Icon";
import css from "./Fold.module.css";

/** A part of a page that can be folded away under its heading. Which ones are folded is remembered on this device. */
export function Fold({ name, id, children }: { name: string; id: string; children: ReactNode }) {
  const [open, setOpen] = useState(true);
  useEffect(() => setOpen(readPref(`fold_${id}`) !== "shut"), [id]);
  const turn = () => { savePref(`fold_${id}`, open ? "shut" : "open"); setOpen(!open); };
  return (
    <section>
      <div className={css.head}><h2>{name}</h2><button type="button" className={`plain ${css.turn}`} aria-expanded={open} aria-controls={`fold-${id}`} aria-label={`${open ? "Hide" : "Show"} ${name}`} onClick={turn}>{open ? "Hide" : "Show"}<Icon name="next" /></button></div>
      <div id={`fold-${id}`} hidden={!open}>{open && children}</div>
    </section>
  );
}
