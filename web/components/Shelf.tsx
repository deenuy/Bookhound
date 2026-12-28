"use client";
import Link from "next/link";
import { type ReactNode, type RefObject, useEffect, useRef, useState } from "react";
import { api, changed, CHANGED, type Doc } from "@/lib";
import { Icon } from "./Icon";
import { Problem, Type, useApi } from "./ui";

export type Mark = "want" | "finished";
type Placed = Doc & { at: string; mark: Mark | null };

const percent = (d: Doc) => (d.last_page && d.page_count ? Math.min(100, Math.max(1, Math.round((d.last_page / d.page_count) * 100))) : 0);

export function Cover({ d }: { d: Doc }) {
  const [none, setNone] = useState(d.stage === "added");
  return none ? <span className="cover blank"><b>{d.title}</b></span> : <img className="cover" src={`/api/covers/${d.id}`} alt="" loading="lazy" onError={() => setNone(true)} />;
}

const Tile = ({ d }: { d: Doc }) => (
  <Link href={`/doc/${d.id}`} className="tile" title={d.title} aria-label={d.title}>
    <Cover d={d} />
    <span className="progress">{percent(d) ? `${percent(d)}%` : ""}</span>
  </Link>
);

/** One document in the catalogue: the cover, who wrote it, where you are, and one press to keep it for later. */
export function Card({ d }: { d: Doc }) {
  const [mark, setLocal] = useState(d.mark ?? null), [error, setError] = useState("");
  useEffect(() => setLocal(d.mark ?? null), [d.mark]);
  const want = mark === "want" ? null : "want";
  return (
    <article className="entry">
      <Link href={`/doc/${d.id}`} className="stand" tabIndex={-1} aria-hidden><Cover d={d} /></Link>
      {mark === "finished" ? <span className="badge" title="Finished"><Icon name="check" /><span className="hidden">Finished</span></span>
        : <button className="plain badge" aria-pressed={mark === "want"} aria-label={`Want to read ${d.title}`} title="Want to read" data-click="want" onClick={() => setMark(d.id, want).then(() => { setLocal(want); setError(""); }, (e) => setError(e.message))}><Icon name="want" /></button>}
      <h3><Link href={`/doc/${d.id}`} title={d.title}>{d.title}</Link></h3>
      <p>{[d.authors.length > 2 ? `${d.authors[0]} and ${d.authors.length - 1} others` : d.authors.join(", "), d.year].filter(Boolean).join(", ")}</p>
      <p><Type of={d.doc_type} />{percent(d) > 0 && mark !== "finished" && <span>{percent(d)}% read</span>}</p>
      <Problem text={error} />
    </article>
  );
}

/** A row that scrolls sideways, by touch, trackpad, keyboard or the arrows. When `first` changes it goes back to the start,
 *  because a browser keeps the old items in place and a new first one would be out of sight. */
export function Slide({ title, className = "covers", list, first, children }: { title: string; className?: string; list?: boolean; first?: number; children: ReactNode }) {
  const row = useRef<HTMLElement>(null), Row = (list ? "ol" : "div") as "div";
  const [edge, setEdge] = useState({ start: true, end: true });
  const look = () => { const r = row.current; if (r) setEdge({ start: r.scrollLeft < 4, end: r.scrollLeft + r.clientWidth > r.scrollWidth - 4 }); };
  useEffect(() => { look(); const o = new ResizeObserver(look); if (row.current) o.observe(row.current); return () => o.disconnect(); }, [children]);
  useEffect(() => { if (row.current) row.current.scrollLeft = 0; }, [first]);
  const move = (by: number) => row.current?.scrollBy({ left: by * row.current.clientWidth * 0.8, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  return (
    <div className="slide">
      <Row className={className} ref={row as RefObject<HTMLDivElement>} onScroll={look}>{children}</Row>
      {!edge.start && <button className="arrow back" onClick={() => move(-1)} aria-label={`Earlier in ${title}`}><Icon name="back" /></button>}
      {!edge.end && <button className="arrow" onClick={() => move(1)} aria-label={`More in ${title}`}><Icon name="next" /></button>}
    </div>
  );
}

/** One row of covers. */
export function Shelf({ title, note, href, docs, surface }: { title: string; note: string; href: string; docs: Doc[]; surface: string }) {
  return (
    <section className="shelf" data-surface={surface}>
      <h2><Link href={href}>{title}<Icon name="next" /></Link></h2>
      <p className="quiet">{note}</p>
      <Slide title={title}>{docs.map((d) => <Tile key={d.id} d={d} />)}</Slide>
    </section>
  );
}

export const setMark = (id: number, mark: Mark | null) => api(`/library/${id}/mark`, { method: "PUT", body: { mark } }).then(changed);

/** Want to read and finished, for one document. Pressing the chosen one again clears it. */
export function Marks({ id, mark, onChange }: { id: number; mark: Mark | null; onChange: () => void }) {
  const [error, setError] = useState("");
  const press = (m: Mark) => setMark(id, mark === m ? null : m).then(() => { setError(""); onChange(); }, (e) => setError(e.message));
  return <>
    <button data-click="want" aria-pressed={mark === "want"} onClick={() => press("want")}><Icon name="want" />Want to read</button>
    <button data-click="finished" aria-pressed={mark === "finished"} onClick={() => press("finished")}><Icon name="done" />Finished</button>
    <Problem text={error} />
  </>;
}

const SHELVES = {
  want: { title: "Want to read", empty: "Nothing here yet. Open a document and choose Want to read." },
  reading: { title: "Reading now", empty: "Nothing here yet. Open a book or paper and it appears here with your progress." },
  finished: { title: "Finished", empty: "Nothing here yet. Documents appear when you reach the last page or mark them as finished." },
};
export type ShelfName = keyof typeof SHELVES;
export const isShelf = (x: string | null): x is ShelfName => !!x && Object.hasOwn(SHELVES, x);

export function ShelfPage({ name }: { name: ShelfName }) {
  const { data, error, reload } = useApi<{ items: Placed[]; total: number }>(`/shelves/${name}`);
  const [more, setMore] = useState<Placed[]>([]), [problem, setProblem] = useState("");
  useEffect(() => { setMore([]); }, [data]);
  useEffect(() => { addEventListener(CHANGED, reload); return () => removeEventListener(CHANGED, reload); }, [reload]);
  const items = [...(data?.items ?? []), ...more], { title, empty } = SHELVES[name];
  const finish = (id: number) => setMark(id, "finished").then(() => setProblem(""), (e) => setProblem(e.message));
  return (
    <div className="shelfpage">
      <h1>{title}</h1>
      <p className="quiet count">{data ? `${data.total.toLocaleString()} ${data.total === 1 ? "document" : "documents"}` : ""}</p>
      <Problem text={error || problem} />
      {data && !items.length && <p className="empty">{empty}</p>}
      {name === "want" ? <div className="grid">{items.map((d) => <Tile key={d.id} d={d} />)}</div> : (
        <ol className="timeline">{items.map((d) => {
          const day = new Date(d.at), done = d.mark === "finished";
          return (
            <li key={d.id} className={done ? "done" : ""}>
              <time dateTime={d.at}>{day.toLocaleDateString(undefined, { month: "short", day: "numeric" })} <br />{day.getFullYear()}</time>
              <Link href={`/doc/${d.id}`} tabIndex={-1} aria-hidden><Cover d={d} /></Link>
              <div>
                <h2><Link href={`/doc/${d.id}`}>{d.title}</Link></h2>
                {d.authors.length > 0 && <p>{d.authors.slice(0, 3).join(", ")}</p>}
                {name === "reading" && <>
                  <progress value={percent(d)} max={100} aria-label={`${percent(d)}% read`} />
                  <p className="quiet">Page {d.last_page} of {d.page_count}, {percent(d)}%</p>
                </>}
                <p className="actions">
                  {name === "reading" && <Link className="button main" href={`/read/${d.id}?page=${d.last_page}&from=shelf`}>Continue</Link>}
                  {!done && <button onClick={() => finish(d.id)}>Mark finished</button>}
                </p>
              </div>
            </li>);
        })}</ol>)}
      {data && items.length < data.total && <button onClick={() => api<{ items: Placed[] }>(`/shelves/${name}?skip=${items.length}`).then((r) => setMore((m) => [...m, ...r.items]), (e) => setProblem(e.message))}>Show more</button>}
    </div>
  );
}

type Tag = { tag: string; documents: number };
const names = "collection-names";
const Known = () => <datalist id={names}>{useApi<Tag[]>("/tags").data?.map((t) => <option key={t.tag} value={t.tag} />)}</datalist>;

/** The reader's collections that hold this document, and a way to add it to another. */
export function Collections({ id, tags, onChange }: { id: number; tags: string[]; onChange: () => void }) {
  const [error, setError] = useState("");
  const act = (method: "PUT" | "DELETE", tag: string) => api(`/library/${id}/tags`, { method, body: { tag } }).then(() => { setError(""); changed(); onChange(); }, (e) => setError(e.message));
  return (
    <div className="tags">
      {tags.map((t) => <span key={t} className="tag"><Link href={`/library?tag=${encodeURIComponent(t)}`}>{t}</Link><button className="plain" onClick={() => act("DELETE", t)} aria-label={`Take out of ${t}`} title={`Take out of ${t}`}><Icon name="close" /></button></span>)}
      <form onSubmit={(e) => { e.preventDefault(); const f = e.currentTarget; act("PUT", String(new FormData(f).get("tag"))).then(() => f.reset()); }}>
        <input name="tag" list={names} required maxLength={60} placeholder="Add to a collection" aria-label="Add to a collection" autoComplete="off" /><Known />
      </form>
      <Problem text={error} />
    </div>
  );
}

/** Puts everything the library page shows in a collection. */
export function CollectAll({ query, total }: { query: string; total: number }) {
  const [open, setOpen] = useState(false), [said, setSaid] = useState("");
  useEffect(() => { setOpen(false); setSaid(""); }, [query]);
  if (!open) return <p className="collect"><button onClick={() => setOpen(true)}><Icon name="list" />Add {total === 1 ? "this" : `all ${total.toLocaleString()}`} to a collection</button> <span className="quiet" role="status">{said}</span></p>;
  return (
    <form className="collect" onSubmit={(e) => {
      e.preventDefault();
      const tag = String(new FormData(e.currentTarget).get("tag"));
      api<{ added: number }>(`/tags/add?${query}`, { body: { tag } }).then((r) => { setSaid(r.added ? `${r.added.toLocaleString()} added to ${tag}` : `They are all in ${tag} already`); setOpen(false); changed(); }, (x) => setSaid(x.message));
    }}>
      <input name="tag" list={names} required maxLength={60} autoFocus placeholder="Name of the collection" aria-label="Name of the collection" autoComplete="off" /><Known />
      <button className="main">Add</button><button type="button" onClick={() => setOpen(false)}>Cancel</button> <span role="alert">{said}</span>
    </form>
  );
}
