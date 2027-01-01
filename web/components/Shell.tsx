"use client";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { createContext, Suspense, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, CHANGED, changed, recentHref, SIGNED_OUT, type Notebook, type Recent } from "@/lib";
import { readPref, savePref, type Theme } from "@/prefs";
import { capture } from "@/clicks";
import { useAgents } from "./Agents";
import { Banner, Bell, UnreadStatus } from "./Bell";
import { Connection } from "./Connection";
import { DropAnywhere } from "./Drop";
import { Icon, Logo, Wordmark, type IconName } from "./Icon";
import { NotebookDialog } from "./Notebooks";
import { Problem, useApi } from "./ui";
import { Version } from "./Version";

export type Me = { user: string; owner: boolean; name: string; location: string; photo: boolean; password: boolean; signed_in: boolean };
const Account = createContext<{ me: Me; reload: () => void; stamp: number }>(null!);
export const useMe = () => useContext(Account);

/** Everything around the page: who is using it, the sidebar, and sign-in when a password is set. */
export function Shell({ children }: { children: ReactNode }) {
  const { data: me, error, reload } = useApi<Me>("/me");
  const [stamp, setStamp] = useState(0); // makes the browser fetch a changed picture again
  const again = useCallback(() => { setStamp(Date.now()); reload(); }, [reload]);
  useEffect(() => { addEventListener(SIGNED_OUT, reload); return () => removeEventListener(SIGNED_OUT, reload); }, [reload]);
  const inside = !!me?.signed_in;
  useEffect(() => (inside ? capture() : undefined), [inside]);
  if (!me) return error ? <main className="signin"><Logo size={56} /><Problem text={error} /><button onClick={reload}>Try again</button></main> : null;
  return (
    <Account.Provider value={{ me, reload: again, stamp }}>
      <Connection />
      <UnreadStatus />
      {me.signed_in ? <><Suspense><Sidebar /></Suspense><div className="corner"><Bell /></div><main>{children}</main><Banner /><DropAnywhere /></> : <SignIn />}
    </Account.Provider>
  );
}

type Entry = { href: string; label: string; icon: IconName; on: (path: string, q: URLSearchParams) => boolean; owner?: boolean; /** Only when an agent that asks the reader questions is on */ asks?: boolean };
/** What a reader does, above the library, and how Bookhound itself is doing, below it. */
const WORKSPACE: Entry[] = [
  { href: "/", label: "New search", icon: "search", on: (p) => p === "/" },
  { href: "/add", label: "Add documents", icon: "add", on: (p) => p === "/add" },
  { href: "/online", label: "Find books online", icon: "globe", on: (p) => p === "/online" },
  { href: "/practise", label: "Practise", icon: "checks", on: (p) => p === "/practise", asks: true },
];
const MONITOR: Entry[] = [
  { href: "/activity", label: "Activity", icon: "rows", on: (p) => p === "/activity" },
  { href: "/ingestion", label: "Ingestion", icon: "flow", on: (p) => p === "/ingestion" },
  { href: "/quality", label: "Quality", icon: "quality", on: (p) => p === "/quality" || p === "/review" },
  { href: "/usage", label: "AI usage", icon: "usage", on: (p) => p === "/usage" },
  { href: "/services", label: "Services", icon: "services", on: (p) => p === "/services" },
  { href: "/logs", label: "Logs", icon: "list", on: (p) => p === "/logs", owner: true },
];
const at = (key: string, value: string) => (p: string, q: URLSearchParams) => p === "/library" && q.get(key) === value;
const SPECIAL = ["shelf", "tag", "type", "format"];
const LIBRARY: Entry[] = [
  { href: "/library", label: "All", icon: "cards", on: (p, q) => (p === "/library" && !SPECIAL.some((k) => q.get(k))) || p.startsWith("/doc/") },
  { href: "/library?shelf=want", label: "Want to read", icon: "want", on: at("shelf", "want") },
  { href: "/library?shelf=reading", label: "Reading now", icon: "recent", on: at("shelf", "reading") },
  { href: "/library?shelf=finished", label: "Finished", icon: "done", on: at("shelf", "finished") },
  { href: "/library?type=book", label: "Books", icon: "book", on: at("type", "book") },
  { href: "/library?type=paper", label: "Papers", icon: "paper", on: at("type", "paper") },
  { href: "/library?format=pdf", label: "PDFs", icon: "page", on: at("format", "pdf") },
];
const SHOWN = 5, COLLECTIONS = 12; // the rest is one press away, so that the groups below stay in view

function Sidebar() {
  const { me } = useMe();
  const path = usePathname(), params = useSearchParams(), router = useRouter();
  const [drawer, setDrawer] = useState(false), [creating, setCreating] = useState(false);
  const notebooks = useApi<Notebook[]>("/notebooks"), recent = useApi<Recent[]>("/recent"), tags = useApi<{ tag: string; documents: number }[]>("/tags");
  const [allTags, setAllTags] = useState(false), { agents } = useAgents();
  const reading = path.startsWith("/read/");
  const setNav = (v: string) => { document.documentElement.dataset.nav = v; };
  useEffect(() => { const f = () => { notebooks.reload(); recent.reload(); tags.reload(); }; addEventListener(CHANGED, f); return () => removeEventListener(CHANGED, f); }, [notebooks.reload, recent.reload, tags.reload]);
  // The reader needs the width, so the sidebar steps aside there and comes back afterwards.
  useEffect(() => setNav(reading ? "rail" : readPref("nav") ?? "open"), [reading]);
  useEffect(() => setDrawer(false), [path, params]);
  // In a low window the entry of this page can be below the edge of the menu, and the lists that load later push it there.
  const filled = [notebooks.data, recent.data, tags.data, ...agents].filter(Boolean).length;
  useEffect(() => { document.querySelector(".sidebar nav [aria-current]")?.scrollIntoView({ block: "nearest" }); }, [path, filled]); // in braces: a new browser returns a promise here, and React would call it
  useEffect(() => { if (!drawer) return; const f = (e: KeyboardEvent) => e.key === "Escape" && setDrawer(false); addEventListener("keydown", f); return () => removeEventListener("keydown", f); }, [drawer]);
  const toggle = () => { const v = document.documentElement.dataset.nav === "rail" ? "open" : "rail"; setNav(v); if (!reading) savePref("nav", v); };
  const here = path + (params.size ? `?${params}` : "");
  const entries = (list: Entry[]) => list.filter((n) => (!n.owner || me.owner) && (!n.asks || agents.some((a) => a.asks))).map((n) => <Item key={n.href} href={n.href} label={n.label} icon={n.icon} on={n.on(path, params)} />);
  return (
    <>
      <header className="topbar"><button className="plain" aria-label="Open menu" onClick={() => setDrawer(true)}><Icon name="menu" /></button><Link href="/" className="brand"><Logo size={28} /><Wordmark height={16} /></Link><Bell /></header>
      {drawer && <div className="scrim" onClick={() => setDrawer(false)} />}
      <aside className={drawer ? "sidebar drawn" : "sidebar"} aria-label="Main menu" data-surface="menu">
        <div className="head">
          <Link href="/" className="brand" title="Bookhound"><Logo size={32} /><span className="label"><Wordmark /></span></Link>
          <button className="plain toggle" onClick={toggle} aria-label="Open or close the sidebar" title="Open or close the sidebar"><Icon name="panel" /></button>
          <button className="plain shut" onClick={() => setDrawer(false)} aria-label="Close menu"><Icon name="close" /></button>
        </div>
        <nav>
          <Group name="Workspace">{entries(WORKSPACE)}</Group>
          <Group name="Library">
            <Branch id="library" label="Library" icon="library" href="/library" on={LIBRARY.some((n) => n.on(path, params))}>
              {LIBRARY.map((n) => <Item key={n.href} href={n.href} label={n.label} icon={n.icon} on={n.on(path, params)} />)}
            </Branch>
            <Branch id="collections" label="My collections" icon="list" on={path === "/library" && !!params.get("tag")}>
              {tags.data?.slice(0, allTags ? undefined : COLLECTIONS).map((t) => <Item key={t.tag} href={`/library?tag=${encodeURIComponent(t.tag)}`} label={t.tag} on={path === "/library" && params.get("tag") === t.tag} />)}
              {(tags.data?.length ?? 0) > COLLECTIONS && <button className="item" onClick={() => setAllTags(!allTags)}><Icon name="more" /><span className="label">{allTags ? "Show fewer" : `Show all ${tags.data!.length}`}</span></button>}
              {tags.data?.length === 0 && <p className="hint">Group documents your own way. Open one, or filter the library, and add it to a collection.</p>}
            </Branch>
            <Branch id="notebooks" label="Notebooks" icon="notebook" href="/notebooks" on={path.startsWith("/notebooks")}>
              <button className="item" onClick={() => setCreating(true)}><Icon name="plus" /><span className="label">New notebook</span></button>
              {notebooks.data?.slice(0, SHOWN).map((n) => <Item key={n.id} href={`/notebooks/${n.id}`} label={n.name} on={path === `/notebooks/${n.id}`} />)}
              {(notebooks.data?.length ?? 0) > SHOWN && <Item href="/notebooks" label="All notebooks" icon="more" on={path === "/notebooks"} />}
            </Branch>
            {!!recent.data?.length && <Branch id="recent" label="Recent" icon="recent" start="open" on={recent.data.some((r) => here === recentHref(r))}
              beside={<Link href="/recent" className="plain beside" aria-label="Filter and see all recent questions" title="Filter and see all"><Icon name="filter" /></Link>}>
              {recent.data.slice(0, SHOWN).map((r) => <RecentItem key={`${r.kind}${r.id}/${r.notebook_id}`} r={r} on={here === recentHref(r)} />)}
              {recent.data.length > SHOWN && <Item href="/recent" label="All recent" icon="more" on={path === "/recent"} />}
            </Branch>}
          </Group>
          <Group name="Monitor">{entries(MONITOR)}</Group>
        </nav>
        <div className="foot"><AccountMenu /><Version /></div>
      </aside>
      {creating && <NotebookDialog onClose={() => setCreating(false)} onSaved={(n) => router.push(`/notebooks/${n.id}`)} />}
    </>
  );
}

/** A part of the menu under its name. */
const Group = ({ name, children }: { name: string; children: ReactNode }) => <section aria-label={name}><h2 aria-hidden="true">{name}</h2>{children}</section>;

/** A menu item with a submenu, as the reader left it. While it is folded it takes over the highlight, so it stays clear where you are. `beside` is one more button in its row. */
function Branch({ id, label, icon, href, on, start = "folded", beside, children }: { id: string; label: string; icon: IconName; href?: string; on: boolean; start?: "open" | "folded"; beside?: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(() => (readPref(`menu_${id}`) ?? start) === "open");
  const fold = (o: boolean) => { setOpen(o); savePref(`menu_${id}`, o ? "open" : "folded"); };
  const inside = <><Icon name={icon} /><span className="label">{label}</span></>;
  return (
    <div className={href ? "branch" : "branch wide"} data-on={on || undefined} data-open={open || undefined}>
      {href ? <Link href={href} className="item" aria-label={label} title={label}>{inside}</Link> : <button className="item" aria-expanded={open} onClick={() => fold(!open)}>{inside}</button>}
      {beside}
      <button className="plain fold" aria-expanded={open} aria-label={`${open ? "Fold" : "Unfold"} ${label}`} title={open ? "Fold" : "Unfold"} onClick={() => fold(!open)}><Icon name="next" /></button>
      {open && <div className="twigs" role="group" aria-label={label}>{children}</div>}
    </div>
  );
}

const Item = ({ href, label, icon, on }: { href: string; label: string; icon?: IconName; on: boolean }) => (
  <Link href={href} className="item" aria-current={on ? "page" : undefined} aria-label={label} title={label}>{icon && <Icon name={icon} />}<span className="label">{label}</span></Link>
);

/** An earlier question or search, with a pin and a way to forget it. */
export function RecentItem({ r, on, detail }: { r: Recent; on?: boolean; detail?: string }) {
  const act = (what: string, body: object = {}) => api(`/recent/${what}`, { body: { kind: r.kind, id: r.id, notebook_id: r.notebook_id, ...body } }).then(changed, () => {});
  return (
    <div className={r.pinned ? "recent-item pinned" : "recent-item"}>
      <Link href={recentHref(r)} className="item" aria-current={on ? "page" : undefined} title={r.text}><span className="label">{r.text}</span>{detail && <span className="when">{detail}</span>}</Link>
      <button className="plain" onClick={() => act("pin", { pinned: !r.pinned })} aria-pressed={r.pinned} aria-label={`${r.pinned ? "Unpin" : "Pin"} ${r.text}`} title={r.pinned ? "Unpin" : "Pin"}><Icon name="pin" /></button>
      <button className="plain" onClick={() => act("remove")} aria-label={`Remove ${r.text}`} title="Remove"><Icon name="close" /></button>
    </div>
  );
}

/** The first letters of the first and the last name. An e-mail address gives one letter. */
const initials = (name: string) => { const w = name.trim().split(/\s+/); return (w.length > 1 ? [w[0], w[w.length - 1]] : w).map((x) => [...x][0] ?? "").join("").toUpperCase(); };

/** The picture, or the initials. `blank` shows the initials before a removed picture is saved. */
export function Avatar({ size = 36, blank = false }: { size?: number; blank?: boolean }) {
  const { me, stamp } = useMe();
  return <span className="avatar" style={{ width: size, height: size, fontSize: size * 0.4 }}>{me.photo && !blank ? <img src={`/api/account/photo?${stamp}`} alt="" /> : initials(me.name)}</span>;
}

export function Appearance() {
  const [theme, setTheme] = useState<Theme | "">("");
  useEffect(() => setTheme((readPref("theme") as Theme) ?? "light"), []);
  return <div className="segmented" role="group" aria-label="Colours">{(["light", "dark", "system"] as const).map((t) => (
    <button key={t} aria-pressed={theme === t} onClick={() => { setTheme(t); savePref("theme", t); document.documentElement.dataset.theme = t; }}>{{ light: "Light", dark: "Dark", system: "Match system" }[t]}</button>))}</div>;
}

function AccountMenu() {
  const { me, reload } = useMe();
  const [open, setOpen] = useState(false);
  const { data: ask } = useApi<{ on: boolean }>(open ? "/preferences" : null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node)) setOpen(false); };
    addEventListener("pointerdown", away); addEventListener("keydown", away);
    return () => { removeEventListener("pointerdown", away); removeEventListener("keydown", away); };
  }, [open]);
  return (
    <div className="account" ref={box}>
      {open && <div className="menu">
        <div className="who"><Avatar size={40} /><p><b>{me.name}</b><small>{me.user === "local" ? "On this computer" : me.user}</small></p></div>
        <hr />
        <Link href="/account" className="item" onClick={() => setOpen(false)}><Icon name="user" /><span>Account</span></Link>
        <Link href="/account#preferences" className="item" onClick={() => setOpen(false)}><Icon name="settings" /><span>Preferences</span></Link>
        {ask?.on && <Link href="/account/personalise" className="item" onClick={() => setOpen(false)}><Icon name="spark" /><span>Personalise Ask</span></Link>}
        <Link href="/account/notifications" className="item" onClick={() => setOpen(false)}><Icon name="bell" /><span>Notifications</span></Link>
        <a href="https://github.com/deenuy/Bookhound#readme" target="_blank" rel="noreferrer" className="item" onClick={() => setOpen(false)}><Icon name="help" /><span>Help</span></a>
        {me.password && <><hr /><button className="item" onClick={() => api("/signout", { method: "POST", body: {} }).then(reload)}><Icon name="out" /><span>Sign out</span></button></>}
      </div>}
      <button className="item me" aria-expanded={open} aria-label={`Account, ${me.name}`} onClick={() => setOpen(!open)}><Avatar /><span className="label"><b>{me.name}</b><small>{me.user === "local" ? "On this computer" : me.owner ? "Owner" : "Reader"}</small></span><Icon name="more" /></button>
    </div>
  );
}

function SignIn() {
  const { me, reload } = useMe();
  const [error, setError] = useState(""), [busy, setBusy] = useState(false);
  return (
    <main className="signin">
      <Logo size={72} />
      <h1>Sign in to Bookhound</h1>
      <p className="quiet">Finds the right data in your own books and documents.</p>
      <div className="who"><Avatar size={40} /><span>{me.name}</span></div>
      <form onSubmit={(e) => { e.preventDefault(); const form = e.currentTarget; setError(""); setBusy(true); api("/signin", { body: { password: new FormData(form).get("password") } }).then(reload, (x) => { setError(x.message); form.reset(); form.querySelector("input")?.focus(); }).finally(() => setBusy(false)); }}>
        <label>Password<input name="password" type="password" autoComplete="current-password" required autoFocus /></label>
        <Problem text={error} />
        <button className="main" disabled={busy}>Sign in</button>
      </form>
    </main>
  );
}
