"use client";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import { Icon } from "@/components/Icon";
import { Card, CollectAll, isShelf, ShelfPage } from "@/components/Shelf";
import { Problem, Row, useApi } from "@/components/ui";
import { api, changed, TYPE_NAMES, type Doc } from "@/lib";
import { readPref, savePref } from "@/prefs";

type Facet = { name: string; n: number };
type Result = { items: Doc[]; total: number; facets: { types: Facet[]; topics: Facet[]; collections: Facet[] } };

const FEW = 10;
/** A list of filters that can be folded away. A long one starts with the most common. */
function Group({ title, children }: { title: string; children: ReactNode[] }) {
  const [all, setAll] = useState(false), [open, setOpen] = useState(true);
  useEffect(() => { if (matchMedia("(max-width: 900px)").matches) setOpen(false); }, []); // on a phone the documents come first
  return (
    <details className="filter" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}><summary>{title}<Icon name="next" /></summary>
      <div role="group" aria-label={title}>{all ? children : children.slice(0, FEW)}{children.length > FEW && <button className="more" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${children.length}`}</button>}</div>
    </details>
  );
}

function Library() {
  const params = useSearchParams(), router = useRouter();
  const [more, setMore] = useState<Doc[]>([]);
  const [end, setEnd] = useState(false), [problem, setProblem] = useState("");
  const { data, error } = useApi<Result>("/library?" + params);
  useEffect(() => { setMore([]); setEnd(false); }, [params]);
  const set = (k: string, v: string) => {
    const p = new URLSearchParams(params);
    if (!v || p.get(k) === v) p.delete(k); else p.set(k, v);
    router.replace("/library?" + p, { scroll: false });
  };
  const typing = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(typing.current), []);
  const filter = (v: string) => { const p = new URLSearchParams(location.search); if (v.trim()) p.set("q", v.trim()); else p.delete("q"); router.replace("/library?" + p, { scroll: false }); };
  const group = (key: string, title: string, items: Facet[] = []) => items.length > 0 && (
    <Group title={title}>{items.map((f) => (
      <button key={f.name} aria-pressed={params.get(key) === f.name} onClick={() => set(key, f.name)}><span>{key === "type" ? TYPE_NAMES[f.name] : f.name}</span><span>{f.n.toLocaleString()}</span></button>))}
    </Group>
  );
  const [view, setView] = useState("cards");
  useEffect(() => setView(readPref("view") ?? "cards"), []);
  const show = (v: string) => { setView(v); savePref("view", v); };
  const items = [...(data?.items ?? []), ...more];
  const tag = params.get("tag");
  const move = (to: string) => api("/tags/rename", { body: { from: tag, to } }).then(() => { changed(); router.replace(to ? `/library?tag=${encodeURIComponent(to)}` : "/library"); }, (e) => setProblem(e.message));
  const remove = () => { if (confirm(`Remove the collection ${tag}?\n\nIts documents stay in your library.`)) void move(""); };
  async function next() {
    const p = new URLSearchParams(params);
    p.set("after", String(items.at(-1)!.id));
    const r = await api<{ items: Doc[] }>("/library?" + p);
    setMore((m) => [...m, ...r.items]);
    setEnd(r.items.length < 48);
  }
  return (
    <div className="browse">
      <aside>
        <input type="search" defaultValue={params.get("q") ?? ""} placeholder="Filter by title" aria-label="Filter by title" onChange={(e) => { const v = e.target.value; clearTimeout(typing.current); typing.current = setTimeout(() => filter(v), 300); }} />
        {group("type", "Kind", data?.facets.types)}{group("topic", "Topic", data?.facets.topics)}{group("collection", "Folder", data?.facets.collections)}
      </aside>
      <section>
        <h1>{tag ?? (params.get("type") === "paper" ? "Papers" : params.get("type") === "book" ? "Books" : params.get("format") === "pdf" ? "PDFs" : "Library")}</h1>
        <div className="layout">
          <label>Sort <select value={params.get("sort") ?? "newest"} onChange={(e) => { const p = new URLSearchParams(params); if (e.target.value === "newest") p.delete("sort"); else p.set("sort", e.target.value); router.replace("/library?" + p, { scroll: false }); }}><option value="newest">Newest first</option><option value="ready">Ready to search last</option><option value="title">Title</option><option value="year">Year</option></select></label>
          <div className="segmented" role="group" aria-label="Layout"><button aria-pressed={view === "cards"} onClick={() => show("cards")} aria-label="Covers" title="Covers"><Icon name="cards" /></button><button aria-pressed={view === "rows"} onClick={() => show("rows")} aria-label="List" title="List"><Icon name="rows" /></button></div>
        </div>
        <p className="quiet count">{data ? `${data.total.toLocaleString()} ${data.total === 1 ? "document" : "documents"}` : ""}</p>
        {tag && <form key={tag} className="collect" onSubmit={(e) => { e.preventDefault(); const to = String(new FormData(e.currentTarget).get("to")).trim(); if (to && to !== tag) void move(to); }}>
          <input name="to" defaultValue={tag} required maxLength={60} aria-label="Name of this collection" autoComplete="off" /><button>Rename</button><button type="button" onClick={remove}>Remove collection</button></form>}
        {!tag && !!data?.total && [...params.keys()].some((k) => k !== "sort") && <CollectAll query={params.toString()} total={data.total} />}
        <Problem text={error || problem} />
        {data && !items.length && <p className="empty">Nothing matches these filters. Remove one to widen the list.</p>}
        {view === "cards" ? <div className="catalogue">{items.map((d) => <Card key={d.id} d={d} />)}</div> : items.map((d) => <Row key={d.id} d={d}><p className="summary">{d.summary}</p></Row>)}
        {data && !end && items.length >= 48 && <button onClick={next}>Show more</button>}
      </section>
    </div>
  );
}
function Page() {
  const shelf = useSearchParams().get("shelf");
  return isShelf(shelf) ? <ShelfPage key={shelf} name={shelf} /> : <Library />;
}
export default () => <Suspense><Page /></Suspense>;
