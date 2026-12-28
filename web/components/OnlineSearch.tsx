"use client";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Icon } from "@/components/Icon";
import { Problem, useApi } from "@/components/ui";
import { api } from "@/lib";
import s from "@/components/OnlineSearch.module.css";

type Edition = { year: number | null; publisher: string; isbn: string; source: string; link: string };
type Book = {
  title: string; authors: string[]; year: number | null; publisher: string; isbns: string[]; pages: number | null; description: string;
  language: string; link: string; cover: string; kind: "book" | "web"; source_name: string; found_by: string[];
  state: "" | "owned" | "older_edition" | "other_edition"; document: { id: number; title: string; year: number | null } | null; editions: Edition[];
};
type Outcome = { id: string; name: string; outcome: string; count: number; ms: number };
type Result = { query: { kind: string; text: string }; results: Book[]; sources: Outcome[]; notes: string[]; failed: boolean; latency_ms: number };
type Status = { enabled: boolean; sources: { id: string; name: string; on: boolean; reason: string }[] };

// What each outcome says to the reader. Plain words, and never the raw code.
const OUTCOME: Record<string, string> = {
  timeout: "did not answer in time", rate_limited: "asked us to slow down",
  unavailable: "could not be reached", bad_response: "sent an answer we could not read", blocked: "sent a link we skipped",
  not_set_up: "is not set up", error: "failed",
};

const line = (o: Outcome) => {
  if (o.outcome !== "ok" && o.outcome !== "cached") return OUTCOME[o.outcome] ?? "failed";
  return o.count === 0 ? "no matches" : `${o.count} ${o.count === 1 ? "result" : "results"}${o.outcome === "cached" ? ", from a recent search" : ""}`;
};

const details = (b: Book) => [b.year, b.publisher, b.pages ? `${b.pages} pages` : "", b.language].filter(Boolean);

export function OnlineSearch() {
  const status = useApi<Status>("/online/status");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [asked, setAsked] = useState("");
  const names = (status.data?.sources ?? []).filter((x) => x.on).map((x) => x.name);

  const search = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const words = q.trim();
    if (!words || busy) return;
    setBusy(true);
    setError("");
    setResult(null);
    setAsked(words);
    api<Result>("/online/search", { body: { q: words } })
      .then(setResult, (x) => setError(x.message))
      .finally(() => setBusy(false));
  };

  if (!status.data) return <div className={s.page}><h1>Find books online</h1><Problem text={status.error} /></div>;

  return (
    <div className={s.page}>
      <h1>Find books online</h1>
      <p>Look for a book you do not have yet. Results show a cover, the details and a link to where it can be found.</p>
      <aside className={s.notice} aria-labelledby="leaves">
        <strong id="leaves">These words leave this computer.</strong>{" "}
        {status.data.enabled && names.length
          ? <>When you press Search online, the words you type, and nothing else, are sent over the internet to {names.join(", ")}. Your library, your name and this computer&apos;s address are not sent. Nothing is searched until you press the button.</>
          : <>Online search is turned off on this library. Nothing is sent anywhere.</>}
      </aside>
      {status.data.enabled && (
        <form className={s.form} role="search" onSubmit={search}>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Title, author or ISBN" aria-label="Title, author or ISBN"
            maxLength={200} required autoComplete="off" spellCheck={false} />
          <button disabled={busy || !q.trim()}>{busy ? "Searching..." : "Search online"}</button>
        </form>
      )}
      <div aria-live="polite">
        {busy && <p className={s.status} role="status">Searching {names.length ? names.join(" and ") : "the sources"} for &ldquo;{asked}&rdquo;...</p>}
        <Problem text={error} />
        {result && <Results result={result} />}
      </div>
    </div>
  );
}

function Results({ result }: { result: Result }) {
  const shown = result.results.length;
  return (
    <section aria-label="Results">
      <ul className={s.sources} aria-label="What each source said">
        {result.sources.map((o) => <li key={o.id}>{o.name}: {line(o)}</li>)}
      </ul>
      {result.notes.length > 0 && <div className={s.notes} role="note">{result.notes.map((n) => <p key={n}>{n}</p>)}</div>}
      {result.failed && <p className={s.status}>Nothing could be searched. Check the internet connection, then try again.</p>}
      {!result.failed && shown === 0 && <p className={s.status}>No books matched. Try fewer words, the author&apos;s surname, or the ISBN.</p>}
      {shown > 0 && <h2 className={s.srOnly}>{shown} {shown === 1 ? "result" : "results"}</h2>}
      <ul className={s.list}>
        {result.results.map((b, i) => <BookCard key={`${b.title}-${i}`} b={b} />)}
      </ul>
    </section>
  );
}

function BookCard({ b }: { b: Book }) {
  const [broken, setBroken] = useState(false);
  const from = b.found_by.length ? `Found at ${b.found_by.join(", ")}` : "";
  return (
    <li className={s.card}>
      <div className={s.cover} aria-hidden>
        {b.cover && !broken ? <img src={`/api/online/covers/${b.cover}`} alt="" loading="lazy" onError={() => setBroken(true)} /> : <Icon name={b.kind === "web" ? "globe" : "book"} />}
      </div>
      <div>
        <h3 className={s.title}>{b.link ? <a className={s.link} href={b.link} target="_blank" rel="noopener noreferrer">{b.title}</a> : b.title}</h3>
        {b.authors.length > 0 && <p className={s.meta}>{b.authors.join(", ")}</p>}
        {details(b).length > 0 && <p className={s.meta}>{details(b).join(" · ")}</p>}
        {b.isbns[0] && <p className={s.meta}>ISBN {b.isbns[0]}</p>}
        {b.description && <p className={s.description}>{b.description}</p>}
        {b.state && b.document && (
          <p className={s.owned}>
            {b.state === "owned" && <>In your library. <Link className={s.link} href={`/doc/${b.document.id}`}>Open it</Link></>}
            {b.state === "older_edition" && <>An older edition is in your library: <Link className={s.link} href={`/doc/${b.document.id}`}>{b.document.title}{b.document.year ? ` (${b.document.year})` : ""}</Link></>}
            {b.state === "other_edition" && <>Another edition is in your library. <Link className={s.link} href={`/doc/${b.document.id}`}>Open it</Link></>}
          </p>
        )}
        {b.editions.length > 0 && <p className={s.meta}>{b.editions.length} other {b.editions.length === 1 ? "edition" : "editions"} found</p>}
        <p className={s.found}>
          {b.link && <a className={s.link} href={b.link} target="_blank" rel="noopener noreferrer">Open at {b.source_name || "the source"}</a>}
          {b.link && from && " · "}{from}
        </p>
      </div>
    </li>
  );
}
