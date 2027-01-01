"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Ask } from "@/components/Ask";
import { Composer } from "@/components/Composer";
import { Icon } from "@/components/Icon";
import type { Progress } from "@/components/Drop";
import { Cover } from "@/components/Shelf";
import { Problem, Type, useApi } from "@/components/ui";
import { api, changed, readHref, searchHref, TYPE_NAMES, type Doc, type Notebook, type Passage } from "@/lib";

const MODES = { hybrid: "Both", keyword: "Exact words", meaning: "Meaning" };

function Search() {
  const params = useSearchParams(), router = useRouter();
  const q = params.get("q") ?? "", question = params.get("ask") ?? "", mode = params.get("mode") ?? "hybrid", run = params.get("run") ?? "", agent = params.get("agent") ?? "", type = params.get("type") ?? "", nb = Number(params.get("nb")) || null;
  const notebook = useApi<Notebook>(nb ? `/notebooks/${nb}` : null);
  // The address changes to the saved answer once there is one, so a reload shows it again instead of asking again.
  const saved = useRef("");
  const [talk, setTalk] = useState({ n: 0, question: "", run: "", agent: "" });
  useEffect(() => {
    if (run && run === saved.current) return;
    saved.current = "";
    setTalk((t) => ({ n: t.n + 1, question, run, agent }));
  }, [question, run, agent]);
  const [result, setResult] = useState<{ id: string; passages: Passage[]; documents: Doc[]; about: Record<string, About>; latency_ms: number } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!q) return;
    let live = true;
    setError("");
    setResult(null);
    api("/search", { body: { q, mode, notebook_id: nb, doc_type: type || null } }).then((r) => { if (live) { setResult(r); changed(); } }, (e) => live && setError(e.message));
    return () => { live = false; };
  }, [q, mode, nb, type]);
  const rank = (p?: Passage) => (result && p ? result.passages.indexOf(p) + 1 : 0) || 1; // the place of a passage, which the click on it carries
  const asking = !!(question || run);
  // One entry for each document, in the order of its best passage. A document found by its name comes first, even when no passage in it matched.
  // One that only mentions the words in its summary comes last.
  const groups: { d: About; hits: Passage[] }[] = [];
  if (result) {
    const inside = (id: number) => result.passages.filter((p) => p.document_id === id);
    for (const d of result.documents.filter((x) => x.match === "name").slice(0, 3)) groups.push({ d: result.about[d.id] ?? d, hits: inside(d.id) });
    for (const p of result.passages) if (result.about[p.document_id] && !groups.some((g) => g.d.id === p.document_id)) groups.push({ d: result.about[p.document_id], hits: inside(p.document_id) });
    for (const d of result.documents.filter((x) => x.match === "summary" && !groups.some((g) => g.d.id === x.id)).slice(0, 3)) groups.push({ d: result.about[d.id] ?? d, hits: [] });
  }
  return (
    <div className="results">
      {!asking && <Composer value={q} notebook={nb} mode={params.get("mode") ?? ""} type={type} />}
      {nb && <p className="within">{notebook.data ? <>Only in <Link href={`/notebooks/${nb}`}>{notebook.data.name}</Link>. </> : notebook.error ? "That notebook no longer exists. " : ""}<Link href={searchHref({ q, ask: question, agent, mode: params.get("mode") ?? "" })} hidden={!!run}>Use the whole library</Link></p>}
      <Problem text={error} />
      {asking && talk.n > 0 && <Ask key={talk.n} initial={talk.question} agent={talk.agent} run={talk.run} notebook={nb} onSaved={(id) => { saved.current = id; history.replaceState(null, "", searchHref({ run: id, nb })); }} />}
      {!asking && q && (
        <>
          <div className="modes" role="group" aria-label="Match by">
            {Object.entries(MODES).map(([m, label]) => <button key={m} aria-pressed={mode === m} onClick={() => router.replace(searchHref({ q, mode: m, nb, type }))}>{label}</button>)}
            <select value={type} aria-label="Kind of document" onChange={(e) => router.replace(searchHref({ q, mode, nb, type: e.target.value }))}><option value="">All kinds</option>{Object.entries(TYPE_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
            {result && <span>{result.latency_ms} ms</span>}
          </div>
          {result && (groups.length ? <div data-surface="search" data-search={result.id}>{groups.map((g) => <Group key={g.d.id} q={q} mode={mode} d={g.d} hits={g.hits} rank={rank} />)}</div>
            : <p className="empty">{type ? `Nothing matched in this kind of document. Choose All kinds to search everything.` : "No passage matched. Try fewer words, or switch to Meaning."}<Unread /></p>)}
          {result && <Lost key={q} q={q} />}
        </>
      )}
      {!asking && !q && <p className="empty">Search finds passages and titles together. Ask reads the passages and writes an answer with citations.</p>}
    </div>
  );
}

/** Nothing found can also mean not read yet, so an empty result says how much of the library can be searched in full. */
function Unread() {
  const { data } = useApi<Progress>("/ingestion");
  return data && data.waiting > 0 ? <> Only {(data.counts.ready ?? 0).toLocaleString()} of {data.total.toLocaleString()} documents are read so far. More can be found as the rest are read.</> : null;
}

type Diagnosis = { cause: string; verdict: string; fix: string; steps: { name: string; ok: boolean | null; detail: string }[]; document_id: number | null; trace: Trace | null };
type Trace = {
  passages: number; page: number; in_reach_of_reranker: boolean; positions: Record<"keyword" | "meaning" | "hybrid", number | null>;
  lexical: { terms: { word: string; lexemes: string[]; passages: number | null; idf: number | null; in_document: boolean | null }[]; all_words: number; any_word_used: boolean; rank: number | null };
  semantic: { model: string; cosine: number; page: number; rank: number; best_cosine: number; best_title: string; z: number; floor: number; candidate: boolean } | null;
  fusion: { k: number; keyword_share: number; from_keyword: number; from_meaning: number; score: number; page_needs: number | null; exact_syntax: boolean };
};

/** Traces one missing document through every stage and names the first one that lost it. */
function Lost({ q }: { q: string }) {
  const [d, setD] = useState<Diagnosis | null>(null);
  const [error, setError] = useState("");
  return (
    <section className="lost">
      <h2>Expected a document that is not here?</h2>
      <p>Name it, and Bookhound will trace where it was lost.</p>
      <form onSubmit={(e) => { e.preventDefault(); setError(""); api<Diagnosis>("/diagnose", { body: { q, looking_for: new FormData(e.currentTarget).get("name") } }).then(setD, (x) => setError(x.message)); }}>
        <input name="name" required minLength={2} placeholder="Title or file name" aria-label="Title or file name" /><button>Trace it</button>
      </form>
      <Problem text={error} />
      {d && <><ol>{d.steps.map((s) => <li key={s.name} className={s.ok === false ? "broke" : ""}><span>{s.name}</span><span>{s.detail}</span></li>)}</ol>
        <p className="verdict">{d.verdict}</p><p>{d.fix}</p>
        {d.trace && <Evidence t={d.trace} />}{d.document_id && <p><Link href={`/doc/${d.document_id}`}>Open the document</Link></p>}</>}
    </section>
  );
}

const place = (n: number | null) => n ?? "not found";

/** The retrieval evidence, in the order the engine works: words, meaning, fusion, and each retriever on its own. */
function Evidence({ t }: { t: Trace }) {
  const { lexical: l, semantic: s, fusion: f } = t;
  return (
    <details className="evidence">
      <summary>Show the retrieval evidence</summary>
      <h3>Where it lands with each method</h3>
      <table><thead><tr><th>Exact words only</th><th>Meaning only</th><th>Both combined</th></tr></thead><tbody><tr><td>{place(t.positions.keyword)}</td><td>{place(t.positions.meaning)}</td><td>{place(t.positions.hybrid)}</td></tr></tbody></table>
      <h3>Exact words</h3>
      <table><thead><tr><th>Word</th><th>Indexed as</th><th>Passages with it</th><th>Rarity (IDF)</th><th>In this document</th></tr></thead>
        <tbody>{l.terms.map((x) => <tr key={x.word}><td>{x.word}</td><td>{x.lexemes.join(", ") || "ignored"}</td><td>{x.passages ?? ""}</td><td>{x.idf ?? ""}</td><td>{x.in_document == null ? "" : x.in_document ? "yes" : "no"}</td></tr>)}</tbody></table>
      <p>{l.all_words} of {t.passages.toLocaleString()} passages contain every word.{l.any_word_used && " That is few, so passages with any of the words were added below them, those with the rarest words first."} Rank by words: {place(l.rank)}.</p>
      <h3>Meaning</h3>
      {s ? <p>Its closest passage is on page {s.page} with cosine similarity {s.cosine}, rank {s.rank}. The closest passage overall scores {s.best_cosine}, in {s.best_title}. {s.candidate ? "It is close enough to be considered." : s.cosine < s.floor ? `It is below the floor of ${s.floor}, so it was dropped.` : "It is too far down to be considered."}</p> : <p>This document has no vectors.</p>}
      <h3>Combined</h3>
      <p>{f.exact_syntax ? "The query uses exact syntax, so meaning was not used. " : ""}Score = 1/({f.k} + rank) from each method = {f.from_keyword} + {f.from_meaning} = {f.score}.{f.keyword_share < 1 && ` Its best passage by words does not have every word. Weighed by how rare they are, it has ${Math.round(f.keyword_share * 100)}% of them, so its rank by words counts for that much.`}{f.page_needs != null && ` The last result on the first page has ${f.page_needs}.`}</p>
      {t.positions.hybrid && t.positions.hybrid > t.page && <p>{t.in_reach_of_reranker ? "A reranker would see this document and could move it up." : "It is too low for a reranker to see."}</p>}
    </details>
  );
}

type About = Doc & { passages?: number; chapters?: number };
const chapter = (p: Passage) => p.section.split(" > ")[0];

/** One document with its best passages, and everything else it holds on the same words. */
function Group({ q, mode, d, hits, rank }: { q: string; mode: string; d: About; hits: Passage[]; rank: (p?: Passage) => number }) {
  const [all, setAll] = useState<Passage[] | null>(null), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const n = mode === "meaning" ? 0 : d.passages ?? 0;
  const load = () => { setBusy(true); api<{ passages: Passage[] }>("/search", { body: { q, mode: "keyword", document_id: d.id, k: 50 } }).then((r) => { setAll(r.passages.filter((p) => p.why.words.length).slice(0, n).sort((a, b) => a.page - b.page || a.id - b.id)); setError(""); }, (e) => setError(e.message)).finally(() => setBusy(false)); };
  const chapters = [...new Set(all?.map(chapter))];
  return (
    <article className="hit" data-rank={rank(hits[0])}>
      <Link href={`/doc/${d.id}`} tabIndex={-1} aria-hidden><Cover d={{ ...d, stage: d.stage ?? "ready" }} /></Link>
      <div>
        <h2><Link href={`/doc/${d.id}`}>{d.title}</Link></h2>
        <p className="meta"><Type of={d.doc_type} />{d.year && <span>{d.year}</span>}{d.authors.length > 0 && <span>{d.authors.slice(0, 3).join(", ")}</span>}</p>
        {!hits.length && <p className="summary">{d.summary}</p>}
        {d.stage && d.stage !== "ready" && <p className="why">{d.stage === "failed" ? "This file could not be read, so only its title and summary can be found." : hits.length ? "Waiting to be read again. Until then it is found by its words, not by meaning." : "Waiting to be read. Until then it is found by its title and summary."}</p>}
        {!all && hits.map((p) => <Found key={p.id} p={p} rank={rank(p)} />)}
        {all && chapters.map((c) => <section key={c}>{c && <h3>{c}</h3>}{all.filter((p) => chapter(p) === c).map((p) => <Found key={p.id} p={p} short rank={1} />)}</section>)}
        {all && n > all.length && <p className="quiet">The best {all.length} of {n.toLocaleString()} are shown.</p>}
        {n > hits.length && <button className="expand" aria-expanded={!!all} disabled={busy} onClick={() => (all ? setAll(null) : load())}><Icon name="next" />{all ? "Show only the best" : `${n.toLocaleString()} results${d.chapters ? ` in ${d.chapters} ${d.chapters === 1 ? "chapter" : "chapters"}` : ""}`}</button>}
        <Problem text={error} />
      </div>
    </article>
  );
}

/** One passage. The page number is the link, because the page is what someone came for. */
function Found({ p, short, rank }: { p: Passage; short?: boolean; rank: number }) {
  const { words, keyword_rank, meaning_rank } = p.why, size = short ? 200 : 320;
  const why = words.length ? `Contains ${words.join(", ")}${meaning_rank && meaning_rank <= 5 ? ", and is close in meaning" : ""}` : "No shared words. Matched by meaning only";
  const stems = words.map((w) => w.toLowerCase().replace(/(ing|ed|es|s|e)$/, "")).filter((w) => w.length > 1).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const parts = stems.length ? p.text.split(new RegExp(`\\b((?:${stems.join("|")})\\w*)`, "gi")) : [p.text];
  // Start the snippet near the first match instead of at the top of the passage.
  const match = stems.length ? Math.max(0, p.text.search(new RegExp(`\\b(?:${stems.join("|")})`, "i")) - 80) : 0;
  const first = match ? p.text.indexOf(" ", match) + 1 : 0;
  const cut = p.text.length > first + size ? p.text.lastIndexOf(" ", first + size) : p.text.length;
  let pos = 0;
  return (
    <div className="found-in" data-rank={rank} data-ranks={`${keyword_rank ?? ""}/${meaning_rank ?? ""}`}>
      <p className="snippet"><Link className="pagechip" href={readHref(p, "search")}>Page {p.page}</Link>{first > 0 && "\u2026 "}{parts.map((x, i) => {
        const at = pos; pos += x.length;
        if (at + x.length < first || at > cut) return null;
        return i % 2 ? <mark key={i}>{x}</mark> : x.slice(Math.max(0, first - at), Math.max(0, cut - at));
      })}{cut < p.text.length && " \u2026"}</p>
      {!short && <p className="why">{p.section && <span>{p.section}. </span>}{why}</p>}
    </div>
  );
}
export default () => <Suspense><Search /></Suspense>;
