"use client";
import Link from "next/link";
import { useEffect } from "react";
import { TAKEN } from "@/clicks";
import { searchHref, type Doc } from "@/lib";
import { Cover, Slide } from "./Shelf";
import { useApi } from "./ui";
import look from "./Opened.module.css";

type Item = Doc & { at: string; query: string | null; notebook_id: number | null };

/** Today and Yesterday by the reader's own calendar, and the date for anything older. The year only when it is another one. */
export function dayOf(at: Date, now = new Date()) {
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime(), days = Math.round((start(now) - start(at)) / 86_400_000);
  return days === 0 ? "Today" : days === 1 ? "Yesterday" : at.toLocaleDateString(undefined, { day: "numeric", month: "short", year: at.getFullYear() === now.getFullYear() ? undefined : "numeric" });
}

/** The books opened last, newest first, on a line of dates. It is made from the recorded clicks, so it follows the switch on the Activity page. */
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
      <p className="quiet">{data.recording ? "The last books you opened, and the search that led to each." : <>Recording is off, so books you open now are not added. <Link href="/activity">Change this in Activity</Link></>}</p>
      <Slide title="Recently opened" className={look.line} first={data.items[0].id} list>{data.items.map((d) => {
        const at = new Date(d.at);
        return (
          <li key={d.id}>
            <time dateTime={d.at}><b>{dayOf(at)}</b> {at.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}</time>
            <Link href={`/doc/${d.id}`} className={look.book} title={d.title}><Cover d={d} /><span>{d.title}</span></Link>
            {d.query && <p>Search: <Link href={searchHref({ q: d.query, nb: d.notebook_id })} title={d.query}>{d.query}</Link></p>}
          </li>);
      })}</Slide>
    </section>
  );
}
