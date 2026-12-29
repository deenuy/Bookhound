"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Icon, Logo } from "@/components/Icon";
import { Slide } from "@/components/Shelf";
import { Age } from "@/components/Tip";
import { Problem, useApi } from "@/components/ui";
import { api, onlineStream } from "@/lib";
import s from "@/components/OnlineSearch.module.css";

type Known = { title: string; authors: string[]; year: number | null; link: string };
/** `n` is the place in the search, and `cover` a temporary picture that goes when this list is closed. */
type Book = Known & { n?: number; cover?: string; saved?: number | null; state: "" | "owned" | "older_edition" | "other_edition"; document: { id: number } | null };
type Result = { id: string; query: string; covers: string; results: Book[]; notes: string[]; failed: boolean };
type Kept = Known & { id: number; saved: boolean; at: string };
type Mine = { searches: { id: string; query: string; at: string; books: number }[]; saved: Kept[]; opened: Kept[] };
type Status = { enabled: boolean; sources: { id: string; name: string; on: boolean }[] };

const SHORTEST = 4; // letters and digits. The server has the same rule
const enough = (x: string) => (x.match(/[\p{L}\p{N}]/gu)?.length ?? 0) >= SHORTEST;
const PLACES = Array.from({ length: 10 }, (_, i) => i);
const by = (b: Known) => (b.authors.length > 2 ? `${b.authors[0]} and ${b.authors.length - 1} others` : b.authors.join(", "));

export function OnlineSearch() {
  const status = useApi<Status>("/online/status"), mine = useApi<Mine>("/online/mine");
  const box = useRef<HTMLInputElement>(null), run = useRef<AbortController | null>(null), covers = useRef("");
  const [text, setText] = useState(""), [asked, setAsked] = useState(""), [step, setStep] = useState(""), [error, setError] = useState("");
  const [early, setEarly] = useState<Book[] | null>(null), [result, setResult] = useState<Result | null>(null);
  const busy = !!step;

  /** Ends the search that runs and lets the server throw this list's covers away. `keepalive` lets the request outlive the page. */
  const close = useCallback(() => {
    run.current?.abort(); run.current = null;
    if (covers.current) void fetch(`/api/online/covers/${covers.current}`, { method: "DELETE", keepalive: true }).catch(() => {});
    covers.current = "";
  }, []);
  const clear = useCallback(() => { close(); setResult(null); setEarly(null); setStep(""); setError(""); setAsked(""); }, [close]);
  useEffect(() => {
    // A page that the browser keeps for the back button comes back without covers, so it starts empty.
    const back = (e: PageTransitionEvent) => { if (e.persisted) clear(); };
    addEventListener("pagehide", close); addEventListener("pageshow", back);
    return () => { removeEventListener("pagehide", close); removeEventListener("pageshow", back); close(); };
  }, [close, clear]);

  const show = (r: Result) => { covers.current = r.covers; setResult(r); setEarly(null); setStep(""); mine.reload(); };
  const start = (words: string) => { clear(); setText(words); setAsked(words); return (run.current = new AbortController()); };
  const search = async (words: string) => {
    const mineOnly = start(words);
    setStep("Starting");
    try {
      await onlineStream(words, (e) => {
        if (mineOnly.signal.aborted) return;
        if (e.type === "step") setStep(e.text);
        else if (e.type === "books") setEarly(e.books);
        else if (e.type === "done") show(e);
        else if (e.type === "error") { setError(e.text); setStep(""); setEarly(null); }
      }, mineOnly.signal);
    } catch (e) { if (!mineOnly.signal.aborted) { setError((e as Error).message); setStep(""); setEarly(null); } }
  };
  const reopen = async (id: string, words: string) => {
    const mineOnly = start(words);
    setStep("Opening your search");
    try {
      const r = await api<Result>(`/online/searches/${id}/open`, { method: "POST" });
      if (mineOnly.signal.aborted) void fetch(`/api/online/covers/${r.covers}`, { method: "DELETE" }).catch(() => {}); else show(r);
    } catch (e) { if (!mineOnly.signal.aborted) { setError((e as Error).message); setStep(""); } }
  };

  const fail = (e: Error) => setError(e.message);
  /** Notes that a book of this list was opened, or saves it. The server knows the book by its place, so nothing about it is sent. */
  const note = (b: Book, save: boolean) => api<Kept>("/online/books", { body: { search: result!.id, n: b.n, covers: result!.covers, save } }).then((k) => {
    if (save) setResult((r) => r && { ...r, results: r.results.map((x) => (x.n === b.n ? { ...x, saved: k.id } : x)) });
    mine.reload();
  }, fail);
  const takeOut = (id: number, saved: boolean) => api(`/online/books/${id}?saved=${saved}`, { method: "DELETE" }).then(() => {
    if (saved) setResult((r) => r && { ...r, results: r.results.map((x) => (x.saved === id ? { ...x, saved: null } : x)) });
    mine.reload();
  }, fail);
  const forget = (id?: string) => api(`/online/searches${id ? `/${id}` : ""}`, { method: "DELETE" }).then(mine.reload, fail);

  if (!status.data) return <div className="home"><Problem text={status.error} /></div>;
  const names = status.data.sources.filter((x) => x.on).map((x) => (x.id === "web" ? "a web search" : x.name)), on = status.data.enabled && names.length > 0;
  const books = result?.results ?? early, m = mine.data;

  return (
    <div className="home">
      <section className={`hero ${asked ? s.up : ""}`}>
        <Logo size={52} />
        <h1>Which book are you looking for?</h1>
        {on ? <>
          <form className="composer" role="search" onSubmit={(e) => { e.preventDefault(); if (enough(text)) void search(text.trim()); }}>
            <input ref={box} value={text} onChange={(e) => setText(e.target.value)} placeholder="A subject, a title, an author or an ISBN" aria-label="Find books online" maxLength={200} autoComplete="off" spellCheck={false} autoFocus />
            {asked && <button type="button" className="plain round" onClick={() => { clear(); setText(""); box.current?.focus(); }} aria-label="Close these results" title="Close these results"><Icon name="close" /></button>}
            <button className="main round" data-click="online.go" disabled={!enough(text) || busy} aria-label="Search online" title="Search online"><Icon name="search" /></button>
          </form>
          <p className={s.leaves} aria-live="polite"><Icon name="globe" />{text.trim() && !enough(text) ? `Type at least ${SHORTEST} letters. ` : ""}Your words go to {names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0]}. Nothing from your library does.</p>
        </> : <p className="quiet">Online search is turned off on this library. Nothing is sent anywhere. The owner can turn it on in the settings file.</p>}
      </section>
      <Problem text={error} />

      {asked && !error && (
        <section className={s.results} aria-label={`Books for ${asked}`} aria-busy={busy}>
          <p className={s.step} role="status">{busy ? <><span className={s.dot} />{step}</> : result && !result.failed ? `${result.results.length} ${result.results.length === 1 ? "book" : "books"} for “${result.query}”` : ""}</p>
          {result?.notes.map((n) => <p key={n} className="quiet">{n}</p>)}
          {result && !result.failed && !result.results.length && <p className="empty">No books matched. Try fewer words, the author&apos;s surname, or the ISBN.</p>}
          {(busy || !!books?.length) && <ol className={s.shelf}>
            {books ? books.map((b, i) => <Entry key={`${b.title}-${i}`} b={b} src={b.cover ? `/api/online/covers/${b.cover}` : ""} waiting={!result} onOpen={result ? () => void note(b, false) : undefined}
              onHeart={result ? () => void (b.saved ? takeOut(b.saved, true) : note(b, true)) : undefined} hearted={!!b.saved} />)
              : PLACES.map((i) => <li key={i} className={s.empty} aria-hidden><span /><i /><i /></li>)}
          </ol>}
        </section>)}

      {!asked && m && <>
        {!!m.saved.length && <Row title="Saved to buy" note="Books you want to get. Press the heart again to take one out.">{m.saved.map((b) => <Entry key={b.id} b={b} src={`/api/online/books/${b.id}/cover`} hearted onHeart={() => void takeOut(b.id, true)} />)}</Row>}
        {!!m.opened.length && <Row title="Recently opened" note="Books you looked at here.">{m.opened.map((b) => <Entry key={b.id} b={b} src={`/api/online/books/${b.id}/cover`} age={b.at} onRemove={() => void takeOut(b.id, false)} />)}</Row>}
        {!!m.searches.length && (
          <section className={`shelf ${s.searches}`} aria-labelledby="searches">
            <h2 id="searches">Recent searches</h2>
            <p className="quiet">Your last {m.searches.length === 1 ? "search" : `${m.searches.length} searches`}. Opening one asks nobody again. <button className={s.link} onClick={() => void forget()}>Clear all</button></p>
            <ul>{m.searches.map((x) => (
              <li key={x.id}>
                <button onClick={() => void reopen(x.id, x.query)}><Icon name="recent" /><span>{x.query}</span><small>{x.books}</small></button>
                <button className="plain" onClick={() => void forget(x.id)} aria-label={`Forget ${x.query}`} title="Forget this search"><Icon name="close" /></button>
              </li>))}</ul>
          </section>)}
      </>}
    </div>
  );
}

const Row = ({ title, note, children }: { title: string; note: string; children: ReactNode }) => (
  <section className="shelf">
    <h2>{title}</h2>
    <p className="quiet">{note}</p>
    <Slide title={title} className={s.row} list>{children}</Slide>
  </section>
);

/** One book: its cover, title, author and year. The cover opens its page at the source, or your own copy when the library has it. */
function Entry({ b, src, waiting, hearted, age, onOpen, onHeart, onRemove }: { b: Known & Partial<Pick<Book, "state" | "document">>; src: string; waiting?: boolean; hearted?: boolean; age?: string; onOpen?: () => void; onHeart?: () => void; onRemove?: () => void }) {
  const [broken, setBroken] = useState(false), own = b.state && b.document;
  const face = <>{src && !broken ? <img className="cover" src={src} alt="" onError={() => setBroken(true)} /> : <span className={`cover blank ${waiting ? s.waiting : ""}`}><b>{b.title}</b></span>}</>;
  return (
    <li className={s.book}>
      <div className={s.stand}>
        {own ? <Link href={`/doc/${b.document!.id}`} aria-label={`${b.title}, in your library`}>{face}</Link>
          : b.link ? <a href={b.link} target="_blank" rel="noopener noreferrer" onClick={onOpen} onAuxClick={(e) => e.button === 1 && onOpen?.()} aria-label={`${b.title}, opens in a new tab`}>{face}</a> : face}
        {own && <span className={s.own}><Icon name="check" />{b.state === "owned" ? "In your library" : b.state === "older_edition" ? "You have an older edition" : "You have another edition"}</span>}
        {onHeart && <button className={s.heart} aria-pressed={!!hearted} onClick={onHeart} aria-label={`Save ${b.title} to buy later`} title={hearted ? "Saved to buy. Press to take it out" : "Save to buy later"}><Icon name="heart" /></button>}
        {onRemove && <button className={s.heart} onClick={onRemove} aria-label={`Take ${b.title} out of this list`} title="Take out of this list"><Icon name="close" /></button>}
      </div>
      <h3 title={b.title}>{b.title}</h3>
      {b.authors.length > 0 && <p>{by(b)}</p>}
      {b.year && <p>{b.year}</p>}
      {age && <div className={s.age}><Age at={age} /></div>}
    </li>
  );
}
