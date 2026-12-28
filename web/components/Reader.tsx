"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, shorten, type Doc, type Note, type Passage, type Source } from "@/lib";
import { Ask } from "./Ask";
import { EpubPage } from "./EpubPage";
import { PdfPage } from "./PdfPage";
import { Problem, useApi } from "./ui";

type Full = Doc & { file_ext: string; outline: { level: number; title: string; page: number }[] };
export type Mark = { start: string; end: string; kind: "found" | "highlight" };

/** Contents on the left, the page in the middle, questions and notes on the right. */
export function Reader({ id }: { id: number }) {
  const params = useSearchParams();
  const { data: doc, error } = useApi<Full>(`/library/${id}`);
  const notes = useApi<Note[]>(`/annotations?document=${id}`);
  const [page, setPage] = useState(Number(params.get("page")) || 1);
  const [found, setFound] = useState<{ page: number; start: string; end: string } | null>(() => {
    const [start, end] = (params.get("find") ?? "").split("~");
    return start ? { page: Number(params.get("page")) || 1, start, end: end ?? start } : null;
  });
  const [tab, setTab] = useState<"ask" | "notes" | "find">("ask");
  const [view, setView] = useState<"page" | "text">("page");
  const [zoom, setZoom] = useState(1);
  const [selection, setSelection] = useState<{ text: string; x: number; y: number } | null>(null);
  const [problem, setProblem] = useState("");
  const from = params.get("from");
  const pdf = doc?.file_ext === ".pdf", epub = doc?.file_ext === ".epub";
  const total = doc?.page_count ?? 1;
  const turn = useCallback((p: number) => setPage(Math.min(Math.max(1, p || 1), total)), [total]);

  useEffect(() => { api("/events", { body: { document_id: id, kind: "open", source: from } }).catch(() => {}); }, [id, from]);
  // A page counts as read after eight seconds, so paging through does not look like interest.
  useEffect(() => {
    const t = setTimeout(() => api("/events", { body: { document_id: id, kind: "read", page_no: page } }).catch(() => {}), 8000);
    history.replaceState(null, "", `/read/${id}?page=${page}`);
    return () => clearTimeout(t);
  }, [id, page]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea, select")) return;
      if (e.key === "ArrowRight") turn(page + 1);
      if (e.key === "ArrowLeft") turn(page - 1);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [page, turn]);

  const show = (p: { page: number; text: string }) => {
    const w = p.text.split(/\s+/).filter(Boolean);
    setFound({ page: p.page, start: w.slice(0, 8).join(" "), end: w.slice(-8).join(" ") });
    turn(p.page);
  };
  async function annotate(kind: Note["kind"], quote = "") {
    try { await api("/annotations", { body: { document_id: id, kind, page_no: page, quote } }); notes.reload(); setSelection(null); getSelection()?.removeAllRanges(); }
    catch (e) { setProblem((e as Error).message); }
  }
  async function remove(n: Note) { await api(`/annotations/${n.id}`, { method: "DELETE" }).catch((e) => setProblem(e.message)); notes.reload(); }
  const onSelect = () => {
    const s = getSelection(), text = s?.toString().replace(/\s+/g, " ").trim() ?? "";
    if (!s || text.length < 4) return setSelection(null);
    const r = s.getRangeAt(0).getBoundingClientRect();
    setSelection({ text, x: r.left + r.width / 2, y: r.top });
  };

  const here = (notes.data ?? []).filter((n) => n.page_no === page);
  const bookmark = here.find((n) => n.kind === "bookmark");
  // An EPUB shows a whole chapter, so marks from its other pages are visible too.
  const marks: Mark[] = (epub ? notes.data ?? [] : here).filter((n) => n.quote).map((n) => ({ start: n.quote, end: n.quote, kind: "highlight" }));
  if (found && (epub || found.page === page)) marks.push({ ...found, kind: "found" });
  const chapter = doc?.outline.findLast((o) => o.page <= page);
  if (!doc) return <Problem text={error} />;
  return (
    <div className="reader">
      <aside className="contents" data-surface="contents">
        <Link href={`/doc/${id}`} className="title">{doc.title}</Link>
        <ol className="toc">{doc.outline.map((o, i) => <li key={i} style={{ paddingLeft: o.level * 14 }}><button aria-current={o === chapter} onClick={() => turn(o.page)}><span>{o.title}</span><span>{o.page}</span></button></li>)}</ol>
        {!doc.outline.length && <p className="quiet">This file has no contents list.</p>}
      </aside>
      <section className="desk">
        <div className="bar">
          <button data-click="previous" onClick={() => turn(page - 1)} disabled={page <= 1}>Previous</button>
          <label>Page <input key={page} defaultValue={page} inputMode="numeric" onKeyDown={(e) => e.key === "Enter" && turn(Number(e.currentTarget.value))} onBlur={(e) => turn(Number(e.currentTarget.value))} /> of {total}</label>
          <button data-click="next" onClick={() => turn(page + 1)} disabled={page >= total}>Next</button>
          <span className="gap" />
          {pdf && <button aria-pressed={view === "text"} onClick={() => setView(view === "page" ? "text" : "page")}>Text view</button>}
          {(pdf || epub) && <><button aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(0.6, z - 0.2))}>−</button><button aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(2.4, z + 0.2))}>+</button></>}
          <button data-click="bookmark" aria-pressed={!!bookmark} onClick={() => (bookmark ? remove(bookmark) : annotate("bookmark"))}>{bookmark ? "Bookmarked" : "Bookmark"}</button>
        </div>
        <Problem text={problem} />
        <div className="stage" onMouseUp={onSelect}>
          {pdf && view === "page" ? <PdfPage url={`/api/files/${id}`} page={page} zoom={zoom} marks={marks} /> : epub ? <EpubPage id={id} page={page} zoom={zoom} marks={marks} onPage={turn} /> : <TextPage id={id} page={page} marks={marks} />}
        </div>
        {selection && <div className="popup" style={{ left: selection.x, top: selection.y }}><button data-click="highlight" onClick={() => annotate("highlight", selection.text)}>Highlight</button></div>}
      </section>
      <aside className="side">
        <div className="tabs" role="tablist">{(["ask", "notes", "find"] as const).map((t) => <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>{{ ask: "Ask", notes: "Notes", find: "Find" }[t]}</button>)}</div>
        <div hidden={tab !== "ask"}><Ask scope={id} page={page} onCite={(s: Source) => show(s)} /></div>
        {tab === "notes" && <ul className="notes">{notes.data?.map((n) => <NoteItem key={n.id} n={n} open={() => turn(n.page_no)} remove={() => remove(n)} />)}{!notes.data?.length && <li className="quiet">Select text on the page to highlight it.</li>}</ul>}
        {tab === "find" && <Find id={id} onOpen={show} />}
      </aside>
    </div>
  );
}

export function NoteItem({ n, open, remove }: { n: Note; open: () => void; remove: () => void }) {
  return (
    <li>
      <button className="link" onClick={open}>{n.kind === "bookmark" ? "Bookmark, page" : "Page"} {n.page_no}</button>
      {n.quote && <blockquote>{n.quote}</blockquote>}
      <input defaultValue={n.note} placeholder="Add a note" aria-label="Note" onBlur={(e) => e.target.value !== n.note && api(`/annotations/${n.id}`, { method: "PATCH", body: { note: e.target.value } }).catch(() => {})} />
      <button className="link quiet" onClick={remove}>Remove</button>
    </li>
  );
}

function Find({ id, onOpen }: { id: number; onOpen: (p: Passage) => void }) {
  const [hits, setHits] = useState<Passage[] | null>(null);
  const [error, setError] = useState("");
  return (
    <div className="find">
      <form onSubmit={(e) => { e.preventDefault(); setError(""); api("/search", { body: { q: new FormData(e.currentTarget).get("q"), document_id: id } }).then((r) => setHits(r.passages), (x) => setError(x.message)); }}>
        <input name="q" required placeholder="Find in this document" aria-label="Find in this document" /><button>Find</button>
      </form>
      <Problem text={error} />
      {hits?.map((p) => <button key={p.id} className="findhit" onClick={() => onOpen(p)}><b>Page {p.page}</b> {shorten(p.text, 160)}</button>)}
      {hits?.length === 0 && <p className="quiet">Nothing found in this document.</p>}
    </div>
  );
}

function TextPage({ id, page, marks }: { id: number; page: number; marks: Mark[] }) {
  const { data, error } = useApi<{ text: string }>(`/pages/${id}/${page}`);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { box.current?.querySelector("mark")?.scrollIntoView({ block: "center" }); }, [data, marks.length]);
  if (!data) return <Problem text={error} />;
  const paras = data.text.split(/\n\s*\n|(?<=[.!?:])\n/).filter((p) => p.trim());
  const flat = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  return <div className="textpage" ref={box}>{paras.map((p, i) => {
    const f = flat(p), hit = marks.find((m) => f.includes(flat(m.start)) || f.includes(flat(m.end)) || (f.length > 20 && flat(m.start).includes(f)));
    return <p key={i}>{hit ? <mark className={hit.kind}>{p}</mark> : p}</p>;
  })}</div>;
}
