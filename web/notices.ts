// Notices for the bell and the notifications page. One live connection serves every component: it asks again for the list
// whenever the server says something changed, and again after any reconnect, so nothing stays stale after a sleep or a dropped network.
import { useSyncExternalStore } from "react";
import type { IconName } from "./components/Icon";
import { api } from "./lib";

export type Action = "snooze" | "done";
export type NoticeFile = { n: number; name: string; label: string; href: string | null; failed: boolean };
export type Notice = {
  id: number; kind: string; title: string; body: string; href: string | null; files: NoticeFile[]; actions: Action[];
  reminder: number | null; unread: boolean; at: string; updated_at: string;
};
export type Listing = { unread: number; items: Notice[] };
export type Prefs = {
  kinds: Record<string, boolean>; quiet: { on: boolean; from: string; to: string }; digest: { at: string }; zone: string;
};
export type Reminder = { id: number; document_id: number; repeat: "once" | "daily" | "weekdays" | "weekly"; local_time: string; zone: string; due_at: string; title: string };

export const KIND_NAMES: Record<string, string> = {
  upload: "Uploads", reminder: "Reminders to read", digest: "Daily digest of what waits", import: "A large import finished",
  stalled: "Processing has stopped", paused: "Processing is paused", failures: "A group of failures", disk: "Little free space",
  added: "Books that are ready to search",
};
export const KIND_HELP: Record<string, string> = {
  upload: "One message for each upload, updated as its files are read.", reminder: "When a book you want to read is due.",
  digest: "Once a day, a short note of what waits. Off unless you turn it on.", import: "The library finished adding many documents at once.",
  stalled: "Documents are waiting and nothing has moved for a while.", paused: "You paused processing and it has been paused for a while.",
  failures: "Several documents failed together, so a person should look.", disk: "This computer is nearly out of space.",
  added: "A book you may open is ready. Books that arrive close together are one entry that updates.",
};
export const OWNER_KINDS = ["import", "stalled", "paused", "failures", "disk"];

// The picture beside a notice says what it is about. The kinds in PROBLEMS ask a person to look, so they have the colour of a problem.
export const KIND_ICONS: Record<string, IconName> = {
  upload: "add", reminder: "recent", digest: "list", import: "library", stalled: "alert", paused: "pause", failures: "alert", disk: "database", added: "book",
};
export const PROBLEMS = ["stalled", "failures", "disk"];

type State = { listing: Listing | null; error: string; loaded: boolean; live: boolean; prefs: Prefs | null };
let state: State = { listing: null, error: "", loaded: false, live: false, prefs: null };
const listeners = new Set<() => void>();
const set = (next: Partial<State>) => { state = { ...state, ...next }; listeners.forEach((f) => f()); };
const snapshot = () => state;

let source: EventSource | null = null, retry = 0;

/** Asks for the list. A failure keeps what was shown and says so. */
export async function load() {
  try {
    const listing = await api<Listing>("/notices");
    set({ listing, error: "", loaded: true });
    return listing;
  } catch (e) {
    set({ error: (e as Error).message || "The notices could not be loaded.", loaded: true });
    throw e;
  }
}

/** One connection for the whole page. It is opened on first use and comes back by itself after an error. */
function connect() {
  if (source || typeof EventSource === "undefined") return;
  const live = new EventSource("/api/notices/live");
  source = live;
  live.onopen = () => { retry = 0; set({ live: true }); load().catch(() => {}); };
  live.addEventListener("changed", () => { load().catch(() => {}); });
  live.onerror = () => {
    set({ live: false });
    live.close();
    source = null;
    // Back off a little, so a stopped service is not asked again every second.
    retry = Math.min(retry + 1, 6);
    setTimeout(connect, 2000 * retry);
  };
}

export function useNotices(): State {
  const s = useSyncExternalStore((f) => { listeners.add(f); return () => listeners.delete(f); }, snapshot, snapshot);
  return s;
}

/** Starts the connection and the first load. Safe to call from every component that needs the list. */
export function start() {
  if (!state.loaded) load().catch(() => {});
  connect();
}

export async function loadPrefs() {
  const prefs = await api<Prefs>("/notices/settings");
  set({ prefs });
  return prefs;
}

export async function savePrefs(next: Partial<Prefs>) {
  const prefs = await api<Prefs>("/notices/settings", { method: "PUT", body: { ...next, zone_guess: Intl.DateTimeFormat().resolvedOptions().timeZone } });
  set({ prefs });
  return prefs;
}

export const markRead = (ids: number[] | null) => api("/notices/read", { body: { ids: ids ?? undefined } }).then(() => load());
export const dismiss = (ids: number[]) => api("/notices/dismiss", { body: { ids } }).then(() => load());
export const undo = (ids: number[]) => api("/notices/undo", { body: { ids } }).then(() => load());

export const reminders = () => api<Reminder[]>("/reminders");
export const snooze = (id: number, minutes: number) => api(`/reminders/${id}/snooze`, { body: { minutes } });
export const finish = (id: number) => api(`/reminders/${id}/done`, { body: {} });
export const cancel = (id: number) => api(`/reminders/${id}`, { method: "DELETE" });
export const setReminder = (body: { document: number; repeat: string; time: string; date?: string }) =>
  api<Reminder>("/reminders", { body: { ...body, zone: Intl.DateTimeFormat().resolvedOptions().timeZone } });

const AGES: [Intl.RelativeTimeFormatUnit, number][] = [["year", 31_536_000], ["month", 2_592_000], ["week", 604_800], ["day", 86_400], ["hour", 3600], ["minute", 60]];
/** How long ago, in short: "6d ago". The exact time belongs in a tooltip. */
export function ago(iso: string, now = Date.now()) {
  const s = (now - Date.parse(iso)) / 1000, [unit, size] = AGES.find(([, n]) => s >= n) ?? [];
  return unit && size ? new Intl.RelativeTimeFormat("en", { style: "narrow" }).format(-Math.floor(s / size), unit) : "Just now";
}

// The filter is one choice for the panel and the page, and this browser remembers it.
const ONLY = "bookhound.notices.unread";
let only: boolean | null = null;
const onlyNow = () => { if (only === null) { try { only = localStorage.getItem(ONLY) === "1"; } catch { only = false; } } return only; };
export const useOnlyUnread = () => useSyncExternalStore((f) => { listeners.add(f); return () => listeners.delete(f); }, onlyNow, () => false);
export function setOnlyUnread(on: boolean) {
  only = on;
  try { localStorage.setItem(ONLY, on ? "1" : "0"); } catch { /* private window: the choice lasts until the page closes */ }
  listeners.forEach((f) => f());
}

/** Local date and time of a stored instant, as the reader's own zone shows it. */
export const when = (iso: string) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
