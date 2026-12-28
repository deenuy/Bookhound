// Uploads and drops, shared by the Add page and the drop area that covers every page.
import { useSyncExternalStore } from "react";
import { api } from "./lib";

/** What the desktop app adds to the page. Undefined in a browser. `remote` means the library is on another computer. */
export type Desktop = { chooseFolder(): Promise<string | null>; pathOf(file: File): string; remote: boolean; retry(): Promise<void> };
declare global { interface Window { bookhound?: Desktop } }

export const KINDS = [".pdf", ".epub", ".txt", ".md", ".html", ".htm", ".eml"];
type Upload = { total: number; done: number; name: string; skipped: number; error: string };
let state: Upload | null = null;
const listeners = new Set<() => void>();
const set = (s: Upload | null) => { state = s; listeners.forEach((f) => f()); };
export const useUpload = () => useSyncExternalStore((f) => { listeners.add(f); return () => listeners.delete(f); }, () => state, () => null);

type Item = { file: File; name: string };

/** Everything inside a dropped folder, with its path kept so subfolders become collections. */
async function walk(entry: FileSystemEntry, prefix = ""): Promise<Item[]> {
  if (entry.name.startsWith(".")) return [];
  if (entry.isFile) return [{ file: await new Promise<File>((ok, no) => (entry as FileSystemFileEntry).file(ok, no)), name: prefix + entry.name }];
  const reader = (entry as FileSystemDirectoryEntry).createReader(), out: Item[] = [];
  for (;;) { // readEntries returns at most a hundred at a time
    const batch = await new Promise<FileSystemEntry[]>((ok, no) => reader.readEntries(ok, no));
    if (!batch.length) return out;
    for (const e of batch) out.push(...(await walk(e, `${prefix}${entry.name}/`)));
  }
}

export async function addDropped(data: DataTransfer) {
  // Entries are only readable during the event, so collect them before the first await.
  const dropped = [...data.items].filter((i) => i.kind === "file").map((i) => ({ entry: i.webkitGetAsEntry(), file: i.getAsFile() }));
  const files: Item[] = [];
  try {
    for (const { entry, file } of dropped) {
      // A folder on this computer cannot be watched by a library that runs elsewhere, so its files are copied instead.
      const path = file && !window.bookhound?.remote && window.bookhound?.pathOf(file);
      // The desktop app can watch the folder where it is. A browser can only copy its files.
      if (entry?.isDirectory && path) await api("/folders", { body: { path } });
      else if (entry) files.push(...(await walk(entry)));
      else if (file) files.push({ file, name: file.name });
    }
  } catch (e) {
    return set({ total: 0, done: 0, name: "", skipped: 0, error: (e as Error).message });
  }
  if (files.length) await upload(files);
}

export async function upload(items: Item[]) {
  const kinds = items.map((i) => KINDS.some((k) => i.name.toLowerCase().endsWith(k)));
  const wanted = kinds.filter(Boolean).length;
  // One batch for the whole drop, so the bell shows one summary. A file that is not supported is sent with no content, so it is recorded and not copied.
  const batch = crypto.randomUUID(), of = items.length;
  let s: Upload = { total: wanted, done: 0, name: "", skipped: items.length - wanted, error: "" };
  set(s);
  const failed: string[] = [];
  for (const [i, { file, name }] of items.entries()) {
    const supported = kinds[i];
    if (supported) set((s = { ...s, name: file.name }));
    try {
      const res = await fetch(`/api/uploads?name=${encodeURIComponent(name)}&batch=${batch}&n=${i + 1}&of=${of}`, { method: "PUT", headers: { "content-type": "application/octet-stream" }, body: supported ? file : new Blob([]) });
      if (!res.ok && supported) throw new Error((await res.json().catch(() => null))?.error ?? "The upload stopped");
    } catch (e) {
      if (supported) failed.push(`${file.name}. ${(e as Error).message}`);
    }
    if (!supported) continue;
    set((s = { ...s, done: s.done + 1 }));
    // Start processing early on, instead of after the last of ten thousand files.
    if (s.done % 50 === 0) api("/uploads/done", { method: "POST", body: { batch, last: false } }).catch(() => {});
  }
  if (wanted > failed.length) await api("/uploads/done", { method: "POST", body: { batch, last: true } }).catch((e) => failed.push(e.message));
  set({ ...s, name: "", error: failed.length ? `${failed.length} could not be added. ${failed.slice(0, 3).join(" ")}` : "" });
}
