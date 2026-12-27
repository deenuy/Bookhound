"use client";
import { useRouter } from "next/navigation";
import { useEffect, useLayoutEffect, useRef } from "react";
import type { Mark } from "./Reader";
import { Problem, useApi } from "./ui";

const letter = /[\p{L}\p{N}]/u;
type Spot = { node: Text; at: number };

/** Every letter of the chapter with its place in the document, so text from the index can be found on the page. */
function lettersOf(root: HTMLElement) {
  const spots: Spot[] = [];
  let text = "";
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode() as Text | null; n; n = walker.nextNode() as Text | null)
    for (let i = 0; i < n.data.length; i++) if (letter.test(n.data[i])) { const low = n.data[i].toLowerCase(); if (low.length === 1) { text += low; spots.push({ node: n, at: i }); } }
  return { text, spots };
}
const flat = (s: string) => [...s].filter((c) => letter.test(c)).join("").toLowerCase();

/** One EPUB chapter as a scrolling page. Page numbers follow the scroll position, so chat and citations stay in step. */
export function EpubPage({ id, page, zoom, marks, onPage }: { id: number; page: number; zoom: number; marks: Mark[]; onPage: (p: number) => void }) {
  const router = useRouter();
  const range = useRef<{ first: number; last: number } | null>(null);
  // Turning a page inside the chapter must not load it again.
  const wanted = range.current && page >= range.current.first && page <= range.current.last ? range.current.first : page;
  const { data, error } = useApi<{ html: string; first: number; last: number; starts: string[] }>(`/epub/${id}/${wanted}`);
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<ReturnType<typeof lettersOf> | null>(null);
  const tops = useRef<number[]>([]);
  const reported = useRef(0);
  const scroller = () => box.current?.closest<HTMLElement>(".stage") ?? null;

  const rangeOf = (start: string, end: string) => {
    const m = map.current, a = m ? m.text.indexOf(flat(start)) : -1;
    if (!m || a < 0 || !flat(start)) return null;
    const e = m.text.indexOf(flat(end), a), stop = e < 0 ? a + flat(start).length : e + flat(end).length;
    const r = document.createRange();
    r.setStart(m.spots[a].node, m.spots[a].at);
    r.setEnd(m.spots[stop - 1].node, m.spots[stop - 1].at + 1);
    return r;
  };
  const measure = () => {
    const s = scroller();
    if (!s || !data) return;
    const base = s.getBoundingClientRect().top - s.scrollTop;
    tops.current = data.starts.map((t, i) => (i === 0 ? 0 : (rangeOf(t, t)?.getBoundingClientRect().top ?? base) - base));
  };

  useLayoutEffect(() => {
    if (!data || !box.current) return;
    range.current = { first: data.first, last: data.last };
    map.current = lettersOf(box.current);
    reported.current = 0;
    measure();
    const seen = new ResizeObserver(measure); // pictures arrive later and move everything below them
    seen.observe(box.current);
    return () => seen.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  useEffect(() => {
    if (!data || page < data.first || page > data.last || reported.current === page) return;
    reported.current = page;
    scroller()?.scrollTo({ top: Math.max(0, tops.current[page - data.first] - 24) });
  }, [data, page]);

  useEffect(() => {
    const s = scroller();
    if (!s || !data) return;
    const onScroll = () => {
      const i = tops.current.findLastIndex((t) => t <= s.scrollTop + s.clientHeight / 3);
      const now = data.first + Math.max(i, 0);
      if (now !== reported.current) { reported.current = now; onPage(now); }
    };
    s.addEventListener("scroll", onScroll, { passive: true });
    return () => s.removeEventListener("scroll", onScroll);
  }, [data, onPage]);

  const key = JSON.stringify(marks);
  useEffect(() => {
    if (!data || !("highlights" in CSS)) return;
    const found: Range[] = [], mine: Range[] = [];
    for (const m of JSON.parse(key) as Mark[]) { const r = rangeOf(m.start, m.end); if (r) (m.kind === "found" ? found : mine).push(r); }
    CSS.highlights.set("found", new Highlight(...found));
    CSS.highlights.set("mine", new Highlight(...mine));
    if (found[0]) { const s = scroller(); s?.scrollBy({ top: found[0].getBoundingClientRect().top - s.getBoundingClientRect().top - s.clientHeight / 3 }); }
    return () => { CSS.highlights.delete("found"); CSS.highlights.delete("mine"); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, key]);

  if (!data) return <Problem text={error} />;
  // The HTML was sanitised on the server: no scripts, styles, forms or event handlers.
  return <article ref={box} className="chapter" style={{ fontSize: `${zoom * 18}px` }} dangerouslySetInnerHTML={{ __html: data.html }}
    onClick={(e) => { const a = (e.target as HTMLElement).closest("a"); if (!a) return; e.preventDefault(); const to = new URL(a.href, location.href);
      if (to.origin !== location.origin) open(to.href, "_blank", "noopener"); else if (to.pathname === location.pathname) onPage(Number(to.searchParams.get("page"))); else router.push(to.pathname + to.search); }} />;
}
