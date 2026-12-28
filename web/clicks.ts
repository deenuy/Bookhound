// Notes which link or button was pressed, in ids and codes, and sends the notes in small batches.
// One listener on the page sees every click, so a new page needs nothing. It never delays a click, and if it fails nothing else does.
// Only the path of an address is read. Its query can hold what someone typed. Titles and labels are not read at all.
type Click = { id: string; session_id: string; seq: number; at: number; name: string; surface: string; target?: string; position?: number; document_id?: number; page_no?: number; search_id?: string };

const AFTER = 1500, BATCH = 20, HOLD = 200, AGAIN = 10_000, QUIET = 30 * 60_000, DAY = 86_400_000;
/** Sent when the server has taken a batch, so a list made from clicks can load again. */
export const TAKEN = "bh:clicks-taken";
let queue: Click[] = [], timer = 0, off = false;

/** For the switch on the Activity page. The server refuses clicks as well, so this only saves the traffic. */
export const recording = (on: boolean) => { off = !on; if (off) queue = []; };

/** One tab until it is quiet for half an hour. Counted, so the order survives batches that arrive out of order. */
function session(now: number) {
  let s: { id: string; seq: number; at: number } | null = null;
  try { s = JSON.parse(sessionStorage.getItem("bh:session") ?? "null"); } catch { /* made new below */ }
  s = s && now - s.at < QUIET ? { ...s, seq: s.seq + 1, at: now } : { id: crypto.randomUUID(), seq: 0, at: now };
  sessionStorage.setItem("bh:session", JSON.stringify(s));
  return { session_id: s.id, seq: s.seq };
}

const ids = (path: string) => { const m = /^\/(doc|read)\/(\d+)$/.exec(path); return m && { kind: m[1], id: Number(m[2]) }; };
const documentOf = (a: Element) => ids((a as HTMLAnchorElement).pathname)?.id;

/** What was pressed. `data-surface` names a list, `data-rank` a place in it, `data-search` the search behind it and `data-click` a button. */
export function describe(pressed: Element): Omit<Click, "id" | "session_id" | "seq" | "at"> | null {
  const el = pressed.closest<HTMLElement>("a[href], button, summary");
  if (!el) return null;
  const list = el.closest<HTMLElement>("[data-surface]"), here = ids(location.pathname), page = location.pathname.split("/")[1] || "home";
  const about = { surface: list?.dataset.surface ?? page }, search_id = list?.dataset.search;
  if (!(el instanceof HTMLAnchorElement)) return { ...about, name: "button.click", target: el.dataset.click, document_id: here?.id };
  if (el.origin !== location.origin) return { ...about, name: "link.click", target: "external" };
  const to = ids(el.pathname);
  if (!to) return { ...about, name: "link.click", target: el.pathname.replace(/\d+/g, ":id").slice(0, 60) };
  // A cover and a title that lead to the same document share one place in the list.
  const inside = list ?? el.closest("main"), order = [...new Set([...(inside?.querySelectorAll("a[href]") ?? [])].map(documentOf).filter(Boolean))];
  const position = Number(el.closest<HTMLElement>("[data-rank]")?.dataset.rank) || (order.length > 1 ? order.indexOf(to.id) + 1 : undefined);
  return { ...about, name: to.kind === "doc" ? "document.click" : "page.click", document_id: to.id, page_no: Number(new URLSearchParams(el.search).get("page")) || undefined, position, search_id };
}

function flush(leaving = false) {
  clearTimeout(timer); timer = 0;
  if (!queue.length) return;
  const batch = queue.splice(0, BATCH), now = Date.now();
  // The server's clock is the only one stored. The page says how long ago each click was.
  const body = JSON.stringify({ v: 1, events: batch.map(({ at, ...c }) => ({ ...c, ago: Math.min(Math.max(now - at, 0), DAY) })) });
  const keep = () => { queue = [...batch, ...queue].slice(-HOLD); timer ||= window.setTimeout(flush, AGAIN); };
  // A beacon outlives the page but can not be read or repeated. While the page is open, fetch can do both. A repeat keeps its ids, so it counts once.
  if (leaving) { if (!navigator.sendBeacon("/api/clicks", new Blob([body], { type: "application/json" }))) keep(); }
  else fetch("/api/clicks", { method: "POST", headers: { "content-type": "application/json" }, body, keepalive: true })
    .then(async (r) => { if (r.status >= 500) keep(); else if (r.ok) { if ((await r.json()).recording === false) recording(false); dispatchEvent(new Event(TAKEN)); } }, keep).catch(() => {});
  if (queue.length && !timer) flush(leaving);
}

/** Starts listening. Returns what stops it. */
export function capture() {
  const press = (e: MouseEvent) => {
    if (off || (e.type === "auxclick" && e.button !== 1)) return; // the middle button opens a tab, the right one a menu
    try {
      const what = e.target instanceof Element && describe(e.target), now = Date.now();
      if (!what) return;
      queue.push({ ...what, id: crypto.randomUUID(), ...session(now), at: now });
      if (queue.length >= BATCH) flush(); else timer ||= window.setTimeout(flush, AFTER);
    } catch { /* a click that can not be described is not worth an error */ }
  };
  const hide = () => { if (document.visibilityState === "hidden") flush(true); };
  addEventListener("click", press, true); addEventListener("auxclick", press, true); document.addEventListener("visibilitychange", hide); addEventListener("pagehide", hide);
  return () => { removeEventListener("click", press, true); removeEventListener("auxclick", press, true); document.removeEventListener("visibilitychange", hide); removeEventListener("pagehide", hide); flush(); };
}
