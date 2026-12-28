"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { recording } from "@/clicks";
import { Problem, Row, useApi } from "@/components/ui";
import { api, type Doc } from "@/lib";

type Line = { n: number; at: string; name: string; surface: string; target: string | null; position: number | null; document_id: number | null; page_no: number | null; title: string | null };
type Day = { day: string; clicks: number; documents: number; pages: number };
type Activity = { recording: boolean; streaming: boolean; days: Day[]; surfaces: { surface: string; clicks: number; position: number | null }[]; trending: (Doc & { this_week: number; week_before: number })[]; recent: Line[] };

const PLACES: Record<string, string> = { search: "Search results", next: "Read next", continue: "Continue reading", similar: "Close to this", trending: "What you come back to", contents: "Contents list", menu: "Menu",
  "shelf.new": "Recently added", "shelf.want": "Want to read", opened: "Recently opened", home: "Home", library: "Library", doc: "Document page", read: "Reader", ask: "Ask Bookhound", "read.ask": "Ask, beside a book", feedback: "Thumbs under an answer", activity: "Activity", usage: "AI usage", ingestion: "Ingestion" };
const place = (s: string) => PLACES[s] ?? s.charAt(0).toUpperCase() + s.slice(1);
const count = (n: number, one: string) => `${n.toLocaleString()} ${n === 1 ? one : `${one}s`}`;
const date = (day: string) => new Date(`${day}T12:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

export default function Page() {
  const { data, error, reload } = useApi<Activity>("/activity");
  const [lines, setLines] = useState<Line[]>([]), [joined, setJoined] = useState(false), [problem, setProblem] = useState(""), [said, setSaid] = useState("");
  // New clicks arrive on this stream. The totals follow a moment later, once for a burst.
  useEffect(() => {
    let timer = 0;
    const live = new EventSource("/api/activity/live");
    live.onopen = () => setJoined(true);
    live.onerror = () => setJoined(false);
    live.onmessage = (e) => { const line: Line = JSON.parse(e.data); setLines((l) => [line, ...l.filter((x) => x.n !== line.n)].slice(0, 30)); timer ||= window.setTimeout(() => { timer = 0; reload(); }, 800); };
    return () => { live.close(); clearTimeout(timer); };
  }, [reload]);
  if (!data) return <Problem text={error} />;
  const recent = [...lines, ...data.recent.filter((r) => !lines.some((l) => l.n === r.n))].slice(0, 30), top = Math.max(1, ...data.days.map((d) => d.clicks)), total = data.days.reduce((a, d) => a + d.clicks, 0);
  const turn = (on: boolean) => api("/activity/recording", { method: "PUT", body: { on } }).then(() => { recording(on); setProblem(""); reload(); }, (e) => setProblem(e.message));
  return (
    <div className="quality activity">
      <h1>Activity</h1>
      <p className="quiet">What you press in Bookhound, kept on the computer that holds your library. Only you can see it. It notes documents, page numbers and places in a list, never the text of a page or what you type.</p>
      <label className="switch"><input type="checkbox" checked={data.recording} onChange={(e) => turn(e.target.checked)} /> Record what I press</label>
      {!data.recording && <p className="quiet">Nothing new is recorded. Your place in each book is still kept, so that you can continue reading.</p>}
      <Problem text={problem || error} />
      <section data-surface="trending">
        <h2>What you come back to</h2>
        {data.trending.length ? data.trending.map((d) => <Row key={d.id} d={d}><p className="why">{d.this_week ? `On ${count(d.this_week, "day")} this week` : "Not this week"}, {d.week_before ? `${count(d.week_before, "day")} the week before` : "none the week before"}</p></Row>)
          : <p className="empty">Open a few documents and the ones you return to appear here. Recent days count more, and a day counts half after a week.</p>}
      </section>
      <section>
        <h2>Last 30 days</h2>
        <p className="quiet">{count(total, "click")}. The busiest day had {top === 1 && !total ? 0 : top.toLocaleString()}.</p>
        <div className="bars" role="img" aria-label={`Clicks on each of the last 30 days, ${total} in all. The table below has the numbers.`}>
          {data.days.map((d) => <span key={d.day} data-tip={`${date(d.day)}: ${count(d.clicks, "click")}, ${count(d.documents, "document")}, ${count(d.pages, "page")} read`}><i style={{ height: `${(d.clicks / top) * 100}%` }} /></span>)}
        </div>
        <p className="ends quiet"><span>{date(data.days[0].day)}</span><span>Today</span></p>
        <details><summary>Show the numbers</summary><table><thead><tr><th>Day</th><th>Clicks</th><th>Documents</th><th>Pages read</th></tr></thead>
          <tbody>{data.days.filter((d) => d.clicks || d.pages).reverse().map((d) => <tr key={d.day}><th>{date(d.day)}</th><td>{d.clicks}</td><td>{d.documents}</td><td>{d.pages}</td></tr>)}</tbody></table></details>
      </section>
      {data.surfaces.length > 0 && <section>
        <h2>Where you press</h2>
        <table><thead><tr><th>Place</th><th>Clicks</th><th>Typical position in the list</th></tr></thead>
          <tbody>{data.surfaces.map((s) => <tr key={s.surface}><th>{place(s.surface)}</th><td>{s.clicks.toLocaleString()}</td><td>{s.position ?? ""}</td></tr>)}</tbody></table>
      </section>}
      <section>
        <h2>As it happens</h2>
        <p className="quiet" role="status">{joined ? "Connected. New clicks appear here by themselves" : "Connecting"}{data.streaming ? ", through the event stream." : ", straight from the database."}</p>
        <ol className="feed">{recent.map((c) => <li key={c.n}><time dateTime={c.at}>{new Date(c.at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" })}</time><span>{what(c)}</span><span className="quiet">{place(c.surface)}{c.position ? `, number ${c.position}` : ""}</span></li>)}</ol>
        {!recent.length && <p className="empty">Nothing recorded yet.</p>}
      </section>
      <section>
        <h2>Keep it or delete it</h2>
        <p><a href="/api/activity/export" download>Download everything recorded</a></p>
        <form onSubmit={(e) => {
          e.preventDefault();
          const reading = new FormData(e.currentTarget).has("reading");
          if (!confirm(reading ? "Delete your recorded activity and your place in every book? This can not be undone." : "Delete your recorded activity? This can not be undone.")) return;
          api<{ clicks: number }>(`/activity${reading ? "?reading=1" : ""}`, { method: "DELETE" }).then((r) => { setLines([]); setSaid(`${count(r.clicks, "click")} deleted.`); setProblem(""); reload(); }, (x) => setProblem(x.message));
        }}>
          <label className="switch"><input type="checkbox" name="reading" /> Also delete my reading progress</label>
          <p className="quiet">Notes, highlights, notebooks, collections and earlier questions stay, with the thumbs you gave the answers. Suggestions start again from nothing.</p>
          <p className="actions"><button data-click="delete">Delete my activity</button> <span className="quiet" role="status">{said}</span></p>
        </form>
      </section>
    </div>
  );
}

/** One click in words. The title comes from the catalogue under the permission rule, not from the click. */
function what(c: Line) {
  const title = c.document_id ? <Link href={`/doc/${c.document_id}`}>{c.title}</Link> : null;
  if (c.name === "page.click") return <>Opened {title}{c.page_no ? ` at page ${c.page_no}` : ""}</>;
  if (c.name === "document.click") return <>Looked at {title}</>;
  if (c.name === "link.click") return <>Went to {c.target === "external" ? "another site" : c.target === "/" ? "the home page" : (c.target ?? "").replace(/^\/|\/:id$/g, "") || "a page"}</>;
  return <>Pressed {c.target ? `"${c.target}"` : "a button"}{title && <> in {title}</>}</>;
}
