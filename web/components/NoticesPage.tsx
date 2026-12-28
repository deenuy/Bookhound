"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { KIND_HELP, KIND_NAMES, OWNER_KINDS, ago, cancel, dismiss, finish, load, loadPrefs, markRead, reminders, savePrefs, snooze, start, undo, useNotices, useOnlyUnread, when, type Notice, type Prefs, type Reminder } from "@/notices";
import { NoticeIcon, OnlyUnread } from "./Bell";
import { Icon } from "./Icon";
import { useMe } from "./Shell";
import { Problem } from "./ui";

const REPEATS = { once: "once", daily: "every day", weekdays: "on weekdays", weekly: "every week" } as const;

/** The list of notices and the reminders to read. Everything is read from the server again after a change. */
export function NoticesPage() {
  const { listing, error, loaded, live } = useNotices();
  const [problem, setProblem] = useState(""), [gone, setGone] = useState<{ ids: number[]; text: string } | null>(null), [items, setItems] = useState<Reminder[]>([]);
  useEffect(() => { start(); reminders().then(setItems, () => {}); }, []);
  const refresh = () => { reminders().then(setItems, () => {}); return load().catch(() => {}); };
  const act = (job: Promise<unknown>) => job.then(() => { setProblem(""); return refresh(); }, (e) => setProblem((e as Error).message));
  const all = listing?.items ?? [], only = useOnlyUnread(), list = all.filter((n) => !only || n.unread);
  const unread = listing?.unread ?? 0;

  return (
    <div className="notices">
      <header className="notices-head">
        <h1>Notifications</h1>
        <p className="quiet">{live ? "Updates as they happen." : "Reconnecting. The list is up to date when the connection returns."}</p>
      </header>
      <div className="notices-tools">
        <OnlyUnread />
        <button onClick={() => act(markRead(null))} disabled={!unread}><Icon name="checks" />Mark all as read</button>
        <button onClick={() => load().catch(() => {})}>Refresh</button>
      </div>
      <Problem text={problem || (loaded && error && !listing ? error : "")} />
      {loaded && error && !listing && <button className="main" onClick={() => load().catch(() => {})}>Try again</button>}
      {gone && <p className="undo" role="status">{gone.text} <button onClick={() => undo(gone.ids).then(() => setGone(null), () => setGone(null))}>Undo</button></p>}
      {!loaded && <p className="quiet">Loading your notifications.</p>}
      {loaded && !!all.length && !list.length && <p className="empty">Nothing unread.</p>}
      {loaded && !error && !all.length && (
        <p className="empty">Nothing new. Notices appear here when a book is ready to search, an upload is finished, a reminder is due, or processing needs you.</p>
      )}
      <ul className="notice-list" aria-label="Notifications">
        {list.map((n) => (
          <NoticeItem key={n.id} n={n}
            onRead={() => act(markRead([n.id]))}
            onSnooze={() => act(snooze(n.reminder!, 10).then(() => markRead([n.id])))}
            onDone={() => act(finish(n.reminder!).then(() => markRead([n.id])))}
            onDismiss={() => act(dismiss([n.id]).then(() => setGone({ ids: [n.id], text: "Notice dismissed." })))} />
        ))}
      </ul>

      <section className="notices-section" aria-labelledby="reminders-title">
        <h2 id="reminders-title">Reminders to read</h2>
        {!items.length && <p className="quiet">No reminders. Open a book in Want to read, or one you are reading, and choose Remind me to read.</p>}
        <ul className="reminder-list">
          {items.map((r) => (
            <li key={r.id}>
              <Link href={`/doc/${r.document_id}`}>{r.title}</Link>
              <span className="quiet"> {REPEATS[r.repeat]} at {r.local_time}. Next {when(r.due_at)}.</span>
              <div className="reminder-actions">
                <button aria-label={`Snooze ${r.title} for 10 minutes`} onClick={() => act(snooze(r.id, 10))}>Snooze 10 minutes</button>
                <button aria-label={`Mark the reminder for ${r.title} done`} onClick={() => act(finish(r.id))}>Done</button>
                <button aria-label={`Cancel the reminder for ${r.title}`} onClick={() => act(cancel(r.id))}>Cancel</button>
              </div>
            </li>
          ))}
        </ul>
      </section>

    </div>
  );
}

/** What to be told about, quiet hours and the digest. It is opened from the profile menu. */
export function NoticeSettings() {
  const { prefs } = useNotices(), { me } = useMe(), [problem, setProblem] = useState("");
  useEffect(() => { loadPrefs().catch((e) => setProblem((e as Error).message)); }, []);
  return (
    <div className="notices">
      <h1>Notification settings</h1>
      <Problem text={problem} />
      {prefs ? <Settings prefs={prefs} owner={me.owner} /> : !problem && <p className="quiet">Loading your settings.</p>}
      <BrowserMessages />
    </div>
  );
}

function NoticeItem({ n, onRead, onSnooze, onDone, onDismiss }: { n: Notice; onRead: () => void; onSnooze: () => void; onDone: () => void; onDismiss: () => void }) {
  return (
    <li className={n.unread ? "notice unread" : "notice"}>
      <div className="notice-head">
        <NoticeIcon kind={n.kind} />
        <h3>{n.href ? <Link href={n.href}>{n.title}</Link> : n.title}</h3>
        {n.unread ? <span className="tag">New</span> : null}
        <time dateTime={n.at} title={when(n.at)}>{ago(n.at)}</time>
      </div>
      {n.body && <p>{n.body}</p>}
      {!!n.files.length && (
        <ul className="notice-files">
          {n.files.map((f) => (
            <li key={f.n} className={f.failed ? "failed" : undefined}>
              <span className="file-name">{f.name}</span>
              <span>{f.failed ? <><Icon name="close" /> <b>Failed.</b> </> : null}{f.label}</span>
              {f.href && <Link href={f.href}>Open</Link>}
            </li>
          ))}
        </ul>
      )}
      <div className="notice-actions">
        {n.unread && <button onClick={onRead}>Mark as read</button>}
        {n.reminder && n.actions.includes("snooze") && <button onClick={onSnooze}>Snooze 10 minutes</button>}
        {n.reminder && n.actions.includes("done") && <button onClick={onDone}>Done</button>}
        <button onClick={onDismiss}>Dismiss</button>
      </div>
    </li>
  );
}

function Settings({ prefs, owner }: { prefs: Prefs; owner: boolean }) {
  const [draft, setDraft] = useState(prefs), [message, setMessage] = useState(""), [problem, setProblem] = useState("");
  useEffect(() => setDraft(prefs), [prefs]);
  const kinds = Object.keys(KIND_NAMES).filter((k) => owner || !OWNER_KINDS.includes(k));
  const save = () => savePrefs(draft).then(() => { setMessage("Settings saved."); setProblem(""); }, (e) => { setProblem((e as Error).message); setMessage(""); });
  return (
    <form className="settings" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <fieldset>
        <legend>What to tell me about</legend>
        {kinds.map((k) => (
          <label key={k} className="check">
            <input type="checkbox" checked={draft.kinds[k] !== false} onChange={(e) => setDraft({ ...draft, kinds: { ...draft.kinds, [k]: e.target.checked } })} />
            <span><b>{KIND_NAMES[k]}</b><small className="quiet"> {KIND_HELP[k]}</small></span>
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend>Quiet hours</legend>
        <label className="check"><input type="checkbox" checked={draft.quiet.on} onChange={(e) => setDraft({ ...draft, quiet: { ...draft.quiet, on: e.target.checked } })} /><span>Hold reminders during quiet hours, and send them when they end</span></label>
        <div className="row-inputs">
          <label>From<input type="time" value={draft.quiet.from} onChange={(e) => setDraft({ ...draft, quiet: { ...draft.quiet, from: e.target.value } })} /></label>
          <label>Until<input type="time" value={draft.quiet.to} onChange={(e) => setDraft({ ...draft, quiet: { ...draft.quiet, to: e.target.value } })} /></label>
        </div>
      </fieldset>
      <fieldset>
        <legend>Daily digest</legend>
        <label className="check"><input type="checkbox" checked={draft.kinds.digest === true} onChange={(e) => setDraft({ ...draft, kinds: { ...draft.kinds, digest: e.target.checked } })} /><span>Send a short note once a day, only when something waits</span></label>
        <label>Time<input type="time" value={draft.digest.at} onChange={(e) => setDraft({ ...draft, digest: { at: e.target.value } })} /></label>
      </fieldset>
      <p className="quiet">Times use {draft.zone}. <Link href="/account">Change the time zone</Link> on your Account page.</p>
      <Problem text={problem} />
      <p role="status" className="quiet">{message}</p>
      <button className="main" type="submit">Save settings</button>
    </form>
  );
}

/** Browser messages are asked for only when the reader presses the button. Nothing is sent to a server by this. */
function BrowserMessages() {
  const [perm, setPerm] = useState<string>("unsupported");
  useEffect(() => setPerm(typeof Notification === "undefined" ? "unsupported" : Notification.permission), []);
  const ask = () => { void Notification.requestPermission().then((p) => setPerm(p)); };
  const words = { granted: "Allowed. A message appears while Bookhound is open in a tab on this computer.", denied: "Blocked in the browser settings. Allow notifications for this site to use them.", default: "Not asked yet.", unsupported: "This browser does not show messages from web pages." } as Record<string, string>;
  return (
    <div className="browser-messages">
      <h3>Messages on this computer</h3>
      <p className="quiet">{words[perm]} A message can not arrive when the tab is closed, because that needs a service run by Google, Apple or Mozilla. Bookhound does not use one, so that private reading stays private.</p>
      {perm === "default" && <button onClick={ask}>Allow messages on this computer</button>}
    </div>
  );
}
