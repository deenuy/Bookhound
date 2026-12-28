"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Icon } from "./Icon";
import { KIND_ICONS, PROBLEMS, ago, markRead, setOnlyUnread, start, useNotices, useOnlyUnread, when, type Notice } from "@/notices";

const RECENT = 8;

/** A round picture of what the notice is about. The words beside it say the same, so it is hidden from a screen reader. */
export const NoticeIcon = ({ kind }: { kind: string }) => <span className={PROBLEMS.includes(kind) ? "notice-icon problem-kind" : "notice-icon"} aria-hidden="true"><Icon name={KIND_ICONS[kind] ?? "bell"} /></span>;

/** The switch above the list, in the panel and on the page. */
export function OnlyUnread() {
  const on = useOnlyUnread();
  return <label className="toggle"><input type="checkbox" role="switch" checked={on} onChange={(e) => setOnlyUnread(e.target.checked)} />Show only unread</label>;
}

/** The bell, at the top right of every page: in the corner on a computer, in the top bar on a phone. It opens the recent notices in place. */
export function Bell() {
  const { listing, error } = useNotices(), path = usePathname(), only = useOnlyUnread();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null), button = useRef<HTMLButtonElement>(null);
  useEffect(() => start(), []);
  useEffect(() => setOpen(false), [path]);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); button.current?.focus(); } };
    addEventListener("pointerdown", away); addEventListener("keydown", esc);
    return () => { removeEventListener("pointerdown", away); removeEventListener("keydown", esc); };
  }, [open]);
  const n = listing?.unread ?? 0, items = (listing?.items ?? []).filter((x) => !only || x.unread).slice(0, RECENT);
  const quietly = (job: Promise<unknown>) => { job.catch(() => {}); }; // the list is read again anyway
  return (
    <div className="bell-box" ref={box}>
      <button ref={button} className="plain bell" aria-expanded={open} aria-label={n ? `Notifications, ${n} unread` : "Notifications"} title="Notifications" onClick={() => setOpen(!open)}>
        <Icon name="bell" />
        {n > 0 && <span className="count" aria-hidden="true">{n > 99 ? "99+" : n}</span>}
      </button>
      {open && (
        <section className="notice-panel" aria-label="Recent notifications">
          <header><h2>Notifications</h2><button className="link" disabled={!n} onClick={() => quietly(markRead(null))}><Icon name="checks" />Mark all as read</button></header>
          <OnlyUnread />
          {!items.length && <p className="quiet">{error && !listing ? error : listing ? (only && listing.items.length ? "Nothing unread." : "You are all caught up.") : "Loading."}</p>}
          <ul>
            {items.map((x) => (
              <li key={x.id} className={x.unread ? "unread" : undefined}>
                <Link href={x.href ?? "/notices"} onClick={() => { setOpen(false); if (x.unread) quietly(markRead([x.id])); }}>
                  <NoticeIcon kind={x.kind} />
                  <span className="words">
                    <b>{x.title}</b>{x.unread && <span className="sr-only"> New.</span>}
                    {x.body && <span>{x.body}</span>}
                    <time dateTime={x.at} title={when(x.at)}>{ago(x.at)}</time>
                  </span>
                </Link>
                {x.unread && <button className="dot" title="Mark as read" aria-label={`Mark as read: ${x.title}`} onClick={() => quietly(markRead([x.id]))} />}
              </li>
            ))}
          </ul>
          <Link href="/notices" className="all" onClick={() => setOpen(false)}>See all notifications</Link>
        </section>
      )}
    </div>
  );
}

/** Read out once when the count changes, wherever the bell is drawn. */
export function UnreadStatus() {
  const { listing } = useNotices();
  const n = listing?.unread ?? 0;
  return <p className="sr-only" role="status">{n ? `${n} unread notification${n === 1 ? "" : "s"}` : ""}</p>;
}

const SHOWN_FOR = 10_000;
// An upload keeps its notice and changes the title, which is news too. A folded book entry grows under the same id, and
// must not pop up again for each book that joins it.
const key = (n: Notice) => (n.kind === "added" ? `${n.id}` : `${n.id} ${n.title}`);

/** Shows a new notice under the bell for a moment. Closing it does not mark it read, so it still waits in the list. */
export function Banner() {
  const { listing } = useNotices(), path = usePathname();
  const seen = useRef<Set<string> | null>(null);
  const [now, setNow] = useState<Notice | null>(null), [held, setHeld] = useState(false);
  useEffect(() => {
    if (!listing) return;
    const unread = listing.items.filter((n) => n.unread), before = seen.current;
    seen.current = new Set([...(before ?? []), ...unread.map(key)]);
    const fresh = before ? unread.find((n) => !before.has(key(n))) : undefined; // what was waiting when the page opened is not news
    if (fresh) setNow(fresh);
    else setNow((n) => unread.find((u) => n && u.id === n.id) ?? null); // read or dismissed elsewhere; otherwise the newest words, as a folded entry grows
  }, [listing]);
  useEffect(() => {
    if (!now || held) return;
    const t = setTimeout(() => setNow(null), SHOWN_FOR);
    return () => clearTimeout(t);
  }, [now, held]);
  if (!now || path === "/notices") return null;
  return (
    <aside className="banner" aria-label="New notification" onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)} onFocus={() => setHeld(true)} onBlur={() => setHeld(false)}>
      <Icon name="bell" />
      <Link href={now.href ?? "/notices"} onClick={() => setNow(null)}><b>{now.title}</b>{now.body && <span>{now.body}</span>}</Link>
      <button className="plain" aria-label="Close this message" onClick={() => setNow(null)}><Icon name="close" /></button>
    </aside>
  );
}
