"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useMe } from "@/components/Shell";
import { Problem, useApi } from "@/components/ui";
import { type Graph, Workflow } from "@/components/Workflow";
import { FAULTS, TYPE_NAMES } from "@/lib";
import css from "./page.module.css";

type Book = {
  id: number; title: string; doc_type: string; file_ext: string; collection: string; stage: string; failed_stage: string | null; error: string | null; pages: number; extractor: string | null; faults: string[];
  at: string; working: boolean; ai: boolean; book_vector: boolean; passages: number; vectors: number; missing: string[]; cover: "own" | "drawn" | "none";
};
type Stats = { types: Record<string, number>; added: { d7: number; d14: number; d30: number; pages: number }; days: { day: string; n: number }[]; passages: number; vectors: number;
  storage?: { files: number; database: number; vectors: number; pictures: number } };
type History = { books: Book[]; counts: Record<string, number>; page: number; metadata: string[]; step: { document: number; name: string } | null };

const STEPS: Record<string, string> = { read_first_pages: "Read the first pages", identify_document: "Identify the book", embed_summary: "Vector of the book", save_catalogue: "Save entry and cover", set_aside_copy: "Set a copy aside",
  read_all_pages: "Read every page", split_passages: "Split into passages", embed_passages: "Vectors of passages", check_book: "Check the book", rules: "Rules", decide_type: "Small decision model", look: "Vision model" };
const ROWS: Record<string, string> = { read_first_pages: "1. Identify", read_all_pages: "2. Read", embed_passages: "3. Make it searchable" };
const GRAPHS: Record<string, string> = { ingestion: "The whole pipeline", identification: "Inside Identify the book" };
const FILTERS = [["", "All", "all"], ["working", "In work", "working"], ["waiting", "Waiting", "waiting"], ["ready", "Ready", "ready"], ["incomplete", "Something missing", "incomplete"], ["failed", "Failed", "failed"]] as const;
const READERS: Record<string, string> = { pdfium: "from the PDF", epub: "from the EPUB" };

const KINDS = [["book", "Books"], ["paper", "Academic papers"], ["article", "Articles"], ["report", "Reports"], ["slides", "Slides"], ["email", "E-mails"], ["other", "Other"]] as const;
const size = (n: number) => { const i = n < 1000 ? 0 : Math.min(4, Math.floor(Math.log10(n) / 3)); return `${(n / 1000 ** i).toLocaleString(undefined, { maximumFractionDigits: n / 1000 ** i < 10 && i ? 1 : 0 })} ${["bytes", "kB", "MB", "GB", "TB"][i]}`; };
const short = (n: number) => (n < 10_000 ? n.toLocaleString() : n.toLocaleString(undefined, { notation: "compact", maximumFractionDigits: 1 }));
const date = (day: string) => new Date(`${day}T12:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function Numbers() {
  const { data: s, error, reload } = useApi<Stats>("/ingestion/stats");
  useEffect(() => { const t = setInterval(() => { if (!document.hidden) reload(); }, 60_000); return () => clearInterval(t); }, [reload]);
  if (!s) return <Problem text={error} />;
  const all = Object.values(s.types).reduce((a, n) => a + n, 0), top = Math.max(1, ...s.days.map((d) => d.n));
  const Tile = ({ n, name, note, href }: { n: string; name: string; note?: string; href?: string }) => <div className={css.card}><dt>{href ? <Link href={href}>{name}</Link> : name}</dt><dd>{n}</dd>{note && <dd>{note}</dd>}</div>;
  return (
    <>
      <section><h2>The library in numbers</h2>
        <div className={css.stats}><dl>
          <Tile n={all.toLocaleString()} name="Documents" note={`${short(s.added.pages)} pages`} href="/library" />
          {KINDS.filter(([k], i) => i < 4 || s.types[k]).map(([k, name]) => <Tile key={k} n={(s.types[k] ?? 0).toLocaleString()} name={name} href={`/library?type=${k}`} />)}
        </dl>
        <dl>
          <Tile n={short(s.passages)} name="Passages" note="pieces that search can find" />
          <Tile n={short(s.vectors)} name="Vectors" note={s.passages ? `for ${s.vectors === s.passages ? "all" : `${Math.floor((s.vectors / s.passages) * 1000) / 10}% of`} passages` : undefined} />
          {s.storage && <>
            <Tile n={size(s.storage.vectors)} name="Vector storage" note="vectors and their index, in the database" />
            <Tile n={size(s.storage.database)} name="Database" note="text, vectors, indexes and history" />
            <Tile n={size(s.storage.files)} name="Your files" note="the originals, never changed" />
            <Tile n={size(s.storage.files + s.storage.database + s.storage.pictures)} name="Total storage" note={`with ${size(s.storage.pictures)} of cover pictures`} />
          </>}
        </dl></div>
      </section>
      <section><h2>Added</h2>
        <dl className="tiles big"><Tile n={s.added.d7.toLocaleString()} name="Last 7 days" /><Tile n={s.added.d14.toLocaleString()} name="Last 14 days" /><Tile n={s.added.d30.toLocaleString()} name="Last 30 days" /></dl>
        <div className="bars" role="img" aria-label={`Documents that became ready on each of the last 30 days, ${s.added.d30.toLocaleString()} in all.`}>{s.days.map((d) => <span key={d.day} data-tip={`${date(d.day)}: ${d.n.toLocaleString()} ready`}><i style={{ height: `${(d.n / top) * 100}%` }} /></span>)}</div>
        <p className="ends quiet"><span>{date(s.days[0].day)}</span><span>Today</span></p>
      </section>
    </>
  );
}

const when = (at: string) => new Date(at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const state = (b: Book) => (b.working ? "In work" : b.stage === "failed" ? "Failed" : b.stage !== "ready" ? "Waiting" : b.faults.length ? "Ready, with gaps" : "Ready");
const next: Record<string, string> = { added: "to be identified", identified: "to be read", extracted: "for its vectors" };
const readBy = (x: string | null) => (!x ? "" : x.startsWith("vision:") ? `read by ${x.slice(7)}` : (READERS[x] ?? x));

function Cover({ b }: { b: Book }) {
  const [none, setNone] = useState(false);
  return none || b.cover === "none" ? <span className={css.cover} /> : <img className={css.cover} src={`/api/covers/${b.id}`} alt="" loading="lazy" onError={() => setNone(true)} />;
}

export default function Page() {
  const { me } = useMe();
  const [filter, setFilter] = useState(""), [typed, setTyped] = useState(""), [q, setQ] = useState(""), [offset, setOffset] = useState(0), [shown, setShown] = useState("ingestion");
  const graphs = useApi<Graph[]>("/ingestion/graphs");
  const { data, error, reload } = useApi<History>(`/ingestion/books?state=${filter}&q=${encodeURIComponent(q)}&offset=${offset}`);
  useEffect(() => { const t = setTimeout(() => { setQ(typed.trim()); setOffset(0); }, 300); return () => clearTimeout(t); }, [typed]);
  useEffect(() => { const t = setInterval(() => { if (!document.hidden) reload(); }, 5000); return () => clearInterval(t); }, [reload]);
  const graph = graphs.data?.find((g) => g.name === shown), step = data?.step, busy = data?.books.find((b) => b.id === step?.document);
  const total = data ? (data.counts[filter || "all"] ?? 0) : 0;
  return (
    <div className={`ingestion ${css.page}`}>
      <h1>Ingestion</h1>
      <p className={css.note}>How a file becomes a book that you can search and ask, and what became of each one.{me.owner && <> <Link href="/add">Add documents</Link></>}</p>
      <Numbers />
      <section>
        <h2>Workflow</h2>
        <Problem text={graphs.error} />
        <div className={css.box}>
        {graphs.data && <div className={css.pills} role="group" aria-label="Which graph">{graphs.data.map((g) => <button key={g.name} aria-pressed={shown === g.name} onClick={() => setShown(g.name)}>{GRAPHS[g.name] ?? g.name}</button>)}</div>}
        {graph && <>
          <p className={css.now} aria-live="polite">{step && busy ? <>Now: {STEPS[step.name] ?? step.name}, for <Link href={`/doc/${busy.id}`}>{busy.title}</Link>{step.name === "embed_passages" && busy.passages > 0 && `, ${busy.vectors.toLocaleString()} of ${busy.passages.toLocaleString()} passages`}</> : data ? data.counts.waiting ? `${data.counts.waiting.toLocaleString()} waiting. No step is running at this moment.` : "Nothing is waiting." : ""}</p>
          <Workflow graph={graph} names={STEPS} rows={ROWS} now={step?.name} />
          <p className={css.foot}>The LangGraph graph <code>{graph.name}</code> from <code>{graph.file}</code>, drawn from the code that runs. A dashed line is taken only sometimes: a collection without AI skips every step that makes a vector.</p>
          <details><summary>Show the steps as a list</summary><ol>{graph.nodes.filter((n) => !n.startsWith("__")).map((n) => <li key={n}>{STEPS[n] ?? n} <code>{n}</code></li>)}</ol></details>
        </>}
        </div>
      </section>
      <section>
        <h2>History</h2>
        <div className={css.controls}>
          <div className={css.pills} role="group" aria-label="State">{FILTERS.map(([k, name, n]) => <button key={k} aria-pressed={filter === k} onClick={() => { setFilter(k); setOffset(0); }}>{name}{data && <span className={css.count}>{` ${(data.counts[n] ?? 0).toLocaleString()}`}</span>}</button>)}</div>
          <input type="search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Find a title" aria-label="Find a title" />
        </div>
        <Problem text={error} />
        {data && (data.books.length ? <div className={css.panel}><table><thead><tr><th>Book</th><th>State</th><th>Pages</th><th>Passages</th><th>Vectors</th><th>Catalogue entry</th><th>Cover</th><th>Last step</th></tr></thead>
          <tbody>{data.books.map((b) => { const has = data.metadata.length - b.missing.length; return <tr key={b.id}>
            <th><span className={css.book}><Cover b={b} /><span><Link href={`/doc/${b.id}`}>{b.title}</Link><small>{TYPE_NAMES[b.doc_type]}, {b.file_ext.slice(1).toUpperCase()}, {b.collection}</small></span></span></th>
            <td><span className={`${css.state} ${b.working ? css.busy : b.stage === "failed" ? css.failed : b.stage !== "ready" ? css.waiting : b.faults.length ? css.gaps : ""}`}>{state(b)}</span>
              <small>{b.stage === "failed" ? b.error : b.working ? (step?.document === b.id ? STEPS[step.name] : "") : b.stage !== "ready" ? next[b.stage] : b.faults.map((f) => FAULTS[f] ?? f).join(", ")}</small></td>
            <td>{b.pages.toLocaleString()}<small>{readBy(b.extractor)}</small></td>
            <td>{b.passages.toLocaleString()}</td>
            <td>{!b.ai ? "off" : b.passages ? (b.vectors === b.passages ? "all" : `${b.vectors.toLocaleString()} of ${b.passages.toLocaleString()}`) : b.stage === "ready" ? "none" : "none yet"}<small>{b.ai && b.stage === "ready" && !b.book_vector ? "none for the book itself" : ""}</small></td>
            <td className={css.entry}>{b.stage === "added" ? "none yet" : `${has} of ${data.metadata.length}`}<small>{b.stage !== "added" && b.missing.length > 0 && `no ${b.missing.join(", ")}`}</small></td>
            <td>{{ own: "its own", drawn: "drawn", none: "none yet" }[b.cover]}</td>
            <td><time dateTime={b.at}>{when(b.at)}</time></td></tr>; })}</tbody></table></div>
          : <p className="empty">{q ? "No title matches." : filter ? "None at the moment." : "No books yet."}</p>)}
        {data && total > data.page && <p className={css.pager}><button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - data.page))}>Newer</button><span>{(offset + 1).toLocaleString()} to {Math.min(offset + data.page, total).toLocaleString()} of {total.toLocaleString()}</span><button disabled={offset + data.page >= total} onClick={() => setOffset(offset + data.page)}>Older</button></p>}
        <p className={css.foot}>A catalogue entry can hold {data?.metadata.join(", ") ?? "several things"}. Not every document has them all: a paper has no publisher. A drawn cover is made by Bookhound when a document has none.</p>
      </section>
    </div>
  );
}
