"use client";
import Link from "next/link";
import { useEffect } from "react";
import { TAKEN } from "@/clicks";
import { type Doc } from "@/lib";
import { Cover, Slide } from "./Shelf";
import { Age } from "./Tip";
import { useApi } from "./ui";
import look from "./Opened.module.css";

type Item = Doc & { at: string };

/** The books opened last, newest first, on a line of ages. The cover carries the title, so it is not written again. It is made from the recorded clicks, so it follows the switch on the Activity page. */
export function Opened() {
  const { data, reload } = useApi<{ recording: boolean; items: Item[] }>("/activity/opened");
  // A book opened in another tab shows up here when its click is stored, or when the reader comes back to this tab.
  useEffect(() => {
    const back = () => { if (document.visibilityState === "visible") reload(); };
    addEventListener(TAKEN, reload); document.addEventListener("visibilitychange", back);
    return () => { removeEventListener(TAKEN, reload); document.removeEventListener("visibilitychange", back); };
  }, [reload]);
  if (!data?.items.length) return null; // nothing opened yet, and a list that can not load must not get in the way of a search
  return (
    <section className="shelf" data-surface="opened">
      <h2>Recently opened</h2>
      <p className="quiet">{data.recording ? "The last books you opened. Choose a cover to open one again." : <>Recording is off, so books you open now are not added. <Link href="/activity">Change this in Activity</Link></>}</p>
      <Slide title="Recently opened" className={look.line} first={data.items[0].id} list>{data.items.map((d) => (
        <li key={d.id}>
          <div className={look.age}><Age at={d.at} /></div>
          <Link href={`/doc/${d.id}`} className={look.book} title={d.title} aria-label={d.title}><Cover d={d} /></Link>
        </li>))}</Slide>
    </section>
  );
}
