"use client";
import Link from "next/link";
import { type ReactNode, useEffect, useState } from "react";
import { Icon, type IconName } from "@/components/Icon";
import { useMe } from "@/components/Shell";
import { Age, Tip } from "@/components/Tip";
import { Problem, useApi } from "@/components/ui";
import { type Graph, Workflow } from "@/components/Workflow";
import { FAULTS } from "@/lib";
import css from "./page.module.css";

type Book = {
  id: number; title: string; authors: string[]; year: number | null; stage: string; failed_stage: string | null; error: string | null; pages: number; extractor: string | null; faults: string[];
  at: string; working: boolean; ai: boolean; book_vector: boolean; passages: number; vectors: number; missing: string[]; cover: "own" | "drawn" | null; catalogue_model: string | null; embed_model: string | null;
};
type Stats = { types: Record<string, number>; pages: number; passages: number; vectors: number;
  storage?: { files: number; database: number; vectors: number; pictures: number } };
type History = { books: Book[]; counts: Record<string, number>; page: number; metadata: string[]; step: { document: number; name: string } | null };

const STEPS: Record<string, string> = { read_first_pages: "Read the first pages", identify_document: "Identify the book", embed_summary: "Vector of the book", save_catalogue: "Save entry and cover", set_aside_copy: "Set a copy aside",
  read_all_pages: "Read every page", split_passages: "Split into passages", embed_passages: "Vectors of passages", check_book: "Check the book", rules: "Rules", decide_type: "Small decision model", look: "Vision model" };
const ROWS: Record<string, string> = { read_first_pages: "1. Identify", read_all_pages: "2. Read", embed_passages: "3. Make it searchable" };
const GRAPHS: Record<string, string> = { ingestion: "The whole pipeline", identification: "Inside Identify the book" };
const FILTERS = [["", "All", "all"], ["working", "In work", "working"], ["waiting", "Waiting", "waiting"], ["ready", "Ready", "ready"], ["incomplete", "Something missing", "incomplete"], ["failed", "Failed", "failed"]] as const;
const LOOK: Record<string, { word: string; icon: IconName; look?: string }> = {
  working: { word: "In work", icon: "ring", look: css.busy }, waiting: { word: "Waiting", icon: "recent", look: css.waiting }, ready: { word: "Ready", icon: "up" },
  incomplete: { word: "Ready, with gaps", icon: "alert", look: css.gaps }, failed: { word: "Failed", icon: "down", look: css.failed },
};
// What read the pages. The first three take the text that is in the file. The others are text recognition without a language model
const READERS: Record<string, string> = { pdfium: "text in the file", epub: "text in the file", text: "text in the file", ocrmac: "Apple OCR", docling: "Docling", tesseract: "Tesseract" };
const COVERS = { own: "Original", drawn: "Custom" };

const KINDS = [["book", "Books"], ["paper", "Academic papers"], ["article", "Articles"], ["report", "Reports"], ["slides", "Slides"], ["email", "E-mails"], ["other", "Other"]] as const;
const size = (n: number) => { const i = n < 1000 ? 0 : Math.min(4, Math.floor(Math.log10(n) / 3)); return `${(n / 1000 ** i).toLocaleString(undefined, { maximumFractionDigits: n / 1000 ** i < 10 && i ? 1 : 0 })} ${["bytes", "kB", "MB", "GB", "TB"][i]}`; };
const short = (n: number) => (n < 10_000 ? n.toLocaleString() : n.toLocaleString(undefined, { notation: "compact", maximumFractionDigits: 1 }));
const sentence = (t: string) => `${t[0].toUpperCase()}${t.slice(1).replace(/\.$/, "")}.`;

const Tile = ({ n, name, note, href, about }: { n: string; name: string; note?: string; href?: string; about?: string }) => <div className={css.card}><dt>{href ? <Link href={href}>{name}</Link> : name}{about && <Tip label={`About ${name}`}>{about}</Tip>}</dt><dd>{n}</dd>{note && <dd>{note}</dd>}</div>;

function Numbers() {
  const { data: s, error, reload } = useApi<Stats>("/ingestion/stats");
  useEffect(() => { const t = setInterval(() => { if (!document.hidden) reload(); }, 60_000); return () => clearInterval(t); }, [reload]);
  if (!s) return <Problem text={error} />;
  const all = Object.values(s.types).reduce((a, n) => a + n, 0);
  return (
    <section><h2>The library in numbers</h2>
      <div className={css.stats}><dl>
        <Tile n={all.toLocaleString()} name="Documents" note={`${short(s.pages)} pages`} href="/library" />
        {KINDS.filter(([k], i) => i < 4 || s.types[k]).map(([k, name]) => <Tile key={k} n={(s.types[k] ?? 0).toLocaleString()} name={name} href={`/library?type=${k}`} />)}
      </dl>
      <dl>
        <Tile n={short(s.passages)} name="Passages" about="Bookhound cuts each document into short pieces of text, so that a search can find the exact place." />
        <Tile n={short(s.vectors)} name="Vectors" about="Numbers that stand for the meaning of a passage, so that a search finds it in other words too."
          note={s.vectors < s.passages ? `for ${Math.floor((s.vectors / s.passages) * 1000) / 10}% of passages` : undefined} />
        {s.storage && <>
          <Tile n={size(s.storage.vectors)} name="Vector storage" about="The vectors and their index. They are part of the database." />
          <Tile n={size(s.storage.database)} name="Database" about="Text, vectors, indexes and history." />
          <Tile n={size(s.storage.files)} name="Your files" about="The originals. Bookhound never changes them." />
          <Tile n={size(s.storage.files + s.storage.database + s.storage.pictures)} name="Total storage" about={`Your files, the database and ${size(s.storage.pictures)} of cover pictures.`} />
        </>}
      </dl></div>
    </section>
  );
}

const next: Record<string, string> = { added: "to be identified", identified: "to be read", extracted: "for its vectors" };
const state = (b: Book) => (b.working ? "working" : b.stage === "failed" ? "failed" : b.stage !== "ready" ? "waiting" : b.faults.length || !b.passages ? "incomplete" : "ready");
const gaps = (b: Book) => [...b.faults, ...(b.passages || b.faults.includes("no passage") ? [] : ["no passage"])].map((f) => FAULTS[f] ?? f);

/** The model behind the entry, or else the one behind the vectors, and how many more took part. All of them are in the note. */
function Model({ b }: { b: Book }) {
  if (b.stage === "added") return "None yet";
  const reader = b.extractor?.startsWith("vision:") ? b.extractor.slice(7) : "", entry = b.catalogue_model?.split(", ").filter(Boolean) ?? [];
  const used = [...new Set([...entry, b.embed_model ?? "", reader].filter(Boolean))], unknown = b.catalogue_model === null || (b.stage === "ready" && !b.extractor) || (b.vectors > 0 && !b.embed_model);
  const short = used.length ? used[0].replace(/^.*\/|:.*$/g, "") : unknown ? "Not recorded" : "None";
  const all = [`Pages: ${reader || (b.extractor ? READERS[b.extractor] ?? b.extractor : b.stage === "ready" ? "not recorded" : "not read yet")}`,
    `Entry: ${b.catalogue_model === null ? "not recorded" : entry.join(", ") || "rules, no model"}`, `Vectors: ${b.embed_model ?? (b.vectors ? "not recorded" : "none")}`];
  return <Tip label={`Models. ${all.join(". ")}`} face={<span className={css.name}>{short}{used.length > 1 && <span className={css.more}> +{used.length - 1}</span>}</span>}>{all.map((x) => <span key={x} className={css.line}>{x}</span>)}</Tip>;
}
const StateIcon = ({ of }: { of: string }) => <span className={`${css.state} ${LOOK[of].look ?? ""}`}><Icon name={LOOK[of].icon} /></span>;
const Head = ({ name, children }: { name: string; children: ReactNode }) => <th>{name}<Tip label={`About ${name}`}>{children}</Tip></th>;

/** The state as a shape. What it is called, and the step, the gaps or the error, are in its note. */
function State({ b, step }: { b: Book; step?: string }) {
  const s = state(b), { word } = LOOK[s];
  const more = s === "failed" ? b.error : s === "working" ? step : s === "waiting" ? next[b.stage] : gaps(b).join(", ");
  return <Tip label={more ? `${word}: ${more}` : word} face={<StateIcon of={s} />}><b>{word}</b>{more && sentence(more)}</Tip>;
}

/** The title on one line and who wrote it. The full title, every author and the year are in the note, because long ones are cut off. */
function Name({ b }: { b: Book }) {
  const by = b.authors.join(", ") || (b.stage === "added" ? "Not identified yet" : "Author not known");
  return <span className={css.words}>
    <span className={css.title}><Link href={`/doc/${b.id}`}>{b.title}</Link><Tip label={`About ${b.title}`}><b>{b.title}</b><span className={css.line}>{by}</span><span className={css.line}>{b.year ? `Published ${b.year}` : "Year not known"}</span></Tip></span>
    <small>{b.authors.length > 2 ? `${b.authors[0]} and ${b.authors.length - 1} others` : by}</small>
  </span>;
}

function Cover({ b }: { b: Book }) {
  const [none, setNone] = useState(false);
  return none || !b.cover ? <span className={css.cover} /> : <img className={css.cover} src={`/api/covers/${b.id}`} alt="" loading="lazy" onError={() => setNone(true)} />;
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
          <div className={css.pills} role="group" aria-label="State">{FILTERS.map(([k, name, n]) => <button key={k} aria-pressed={filter === k} onClick={() => { setFilter(k); setOffset(0); }}>{k && <StateIcon of={k} />}{name}{data && <span className={css.count}>{` ${(data.counts[n] ?? 0).toLocaleString()}`}</span>}</button>)}</div>
          <input type="search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Find a title" aria-label="Find a title" />
        </div>
        <Problem text={error} />
        {data && (data.books.length ? <div className={css.panel}><table><thead><tr><th><span className={css.first}>Book</span></th><th>State</th><th>Pages</th>
            <Head name="Model">The model behind the catalogue entry, or else the one behind the vectors. +1 means that one more took part. Point at a name or press it to see them all.</Head><th>Vectors</th>
            <Head name="Entry">The catalogue entry. It can hold {data.metadata.join(", ")}. Not every document has them all: a paper has no publisher.</Head>
            <Head name="Cover">Original is the cover of the document itself, and Custom is one that Bookhound drew for it.</Head>
            <th aria-sort="descending">Processed<span className={css.sorted} aria-hidden="true"> ↓</span><Tip label="About Processed">When Bookhound finished with the book. The last one is at the top, under the book in work. Books that wait are at the end.</Tip></th></tr></thead>
          <tbody>{data.books.map((b) => { const has = data.metadata.length - b.missing.length; return <tr key={b.id}>
            <th><span className={css.book}><Cover b={b} /><Name b={b} /></span></th>
            <td><State b={b} step={step?.document === b.id ? STEPS[step.name] : undefined} /></td>
            <td>{b.pages.toLocaleString()}</td>
            <td><Model b={b} /></td>
            <td>{!b.ai ? "Off" : b.passages ? (b.vectors === b.passages ? "All" : `${b.vectors.toLocaleString()} of ${b.passages.toLocaleString()}`) : b.stage === "ready" ? "None" : "None yet"}{b.ai && b.stage === "ready" && !b.book_vector && <Tip label={`About the vectors of ${b.title}`}>There is none for the book as a whole, so suggestions leave it out.</Tip>}</td>
            <td>{b.stage === "added" ? "None yet" : `${has} of ${data.metadata.length}`}{b.stage !== "added" && b.missing.length > 0 && <Tip label={`What the entry of ${b.title} does not have`}>No {b.missing.join(", ")}.</Tip>}</td>
            <td>{b.cover ? COVERS[b.cover] : b.stage === "added" || b.stage === "failed" ? "None yet" : "Not recorded"}</td>
            <td>{b.working ? "Now" : b.stage === "ready" || b.stage === "failed" ? <Age at={b.at} /> : "Not yet"}</td></tr>; })}</tbody></table></div>
          : <p className="empty">{q ? "No title matches." : filter ? "None at the moment." : "No books yet."}</p>)}
        {data && total > data.page && <p className={css.pager}><button disabled={!offset} onClick={() => setOffset(Math.max(0, offset - data.page))}>Newer</button><span>{(offset + 1).toLocaleString()} to {Math.min(offset + data.page, total).toLocaleString()} of {total.toLocaleString()}</span><button disabled={offset + data.page >= total} onClick={() => setOffset(offset + data.page)}>Older</button></p>}
      </section>
    </div>
  );
}
