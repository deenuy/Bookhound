"use client";
import { useEffect, useState } from "react";

const OWN = process.env.VERSION ?? "";
const EVERY = 60_000;

/** The version that the server runs now, small at the foot of the sidebar. A page that stays open through an update shows the new number,
 *  and pressing it loads the new pages, because an open page keeps its old ones. */
export function Version() {
  const [now, setNow] = useState(OWN);
  useEffect(() => {
    let live = true;
    const ask = () => {
      if (document.visibilityState !== "visible") return;
      fetch("/healthz", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).then((d) => { if (live && /^\d+\.\d+\.\d+/.test(d?.version ?? "")) setNow(d.version); }, () => {}); // Connection says when the server is away
    };
    ask();
    const timer = window.setInterval(ask, EVERY);
    document.addEventListener("visibilitychange", ask);
    return () => { live = false; clearInterval(timer); document.removeEventListener("visibilitychange", ask); };
  }, []);
  if (!now) return null;
  return now === OWN ? <small className="version label" title={`Bookhound ${now}`}>v{now}</small>
    : <button className="plain version label fresh" onClick={() => location.reload()} title={`Bookhound ${now} is installed. Press to load it.`} aria-label={`Bookhound ${now} is installed. Load it.`}>v{now}, press to load</button>;
}
