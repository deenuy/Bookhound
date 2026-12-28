// What a notice says. The words are made here, when the notice is read, from codes, counts and the current title.
// A title is only used when the reader may still open the document, so access withdrawn later hides it at once.
export type Kind = "upload" | "reminder" | "digest" | "import" | "stalled" | "paused" | "failures" | "disk" | "added";
export type NoticeRow = {
  id: number; kind: Kind; facts: Record<string, any>; document_id: number | null; sealed: boolean;
  created_at: Date; read_at: Date | null; dismissed_at: Date | null; updated_at: Date;
};
export type FileRow = { n: number; name: string; state: string; reason: string | null; document_id: number | null };
export type Context = { visible: Map<number, string>; files: FileRow[]; zone: string };
export type Described = {
  title: string; body: string; href: string | null;
  files: { n: number; name: string; label: string; href: string | null; failed: boolean }[];
  actions: ("snooze" | "done")[];
};

/** Why a file failed, and what to do next. Codes come from the pipeline and the upload route, never from raw errors. */
export const REASONS: Record<string, string> = {
  unsupported: "This kind of file is not supported. Use PDF, EPUB, text, Markdown, HTML or email.",
  too_large: "This file is larger than 2 GB. Split it, or add it from a folder on this computer.",
  interrupted: "The upload was interrupted. Add the file again.",
  write_failed: "The file could not be saved. Check that the disk has room, then add it again.",
  not_added: "It could not be added. Ask the owner of the library if you expect it to be there.",
  not_picked_up: "The library did not take it in. Add it again from the Add page.",
  removed: "It was removed from the library before it was ready.",
  identify: "Bookhound could not work out what this file is. It may be damaged or unusual.",
  extract: "Bookhound could not read its text. It may be a scan, which needs a vision model. See the Add page.",
  embed: "Its text could not be indexed. Try again from the Add page.",
  other: "Something went wrong while it was added. Try again from the Add page.",
};
const STATE_LABEL: Record<string, string> = {
  received: "Arrived, waiting to be read", queued: "In the queue", processing: "Being read", already: "Already in your library",
};

const when = (d: Date | string, zone: string) => new Intl.DateTimeFormat("en-GB", { timeZone: zone, weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(d));
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const join = (parts: string[]) => parts.filter(Boolean).map((p) => p.replace(/\.$/, "")).join(". ") + (parts.some(Boolean) ? "." : "");

/** The text, link and actions of one notice. Pure: the same inputs always give the same words. */
export function describe(n: NoticeRow, ctx: Context): Described {
  const f = n.facts ?? {};
  const base = { href: null as string | null, files: [] as Described["files"], actions: [] as Described["actions"] };
  const docTitle = n.document_id != null ? ctx.visible.get(n.document_id) : undefined;
  const docHref = n.document_id != null && docTitle !== undefined ? `/doc/${n.document_id}` : null;

  switch (n.kind) {
    case "upload": return describeUpload(n, ctx, docHref);
    case "added": return describeAdded(n, ctx);
    case "reminder": {
      const actions: Described["actions"] = ["snooze", "done"];
      if (docTitle === undefined) return { ...base, title: "Time to read a book", body: join([`The reminder was due at ${when(f.due, ctx.zone)}, and the book is no longer open to you`]), actions: [] };
      const late = Number(f.late_minutes ?? 0) > 10;
      return {
        ...base, title: `Time to read: ${docTitle}`, href: docHref, actions,
        body: late ? join([`This reminder was due at ${when(f.due, f.zone || ctx.zone)} while this computer was off or asleep`]) : join([`Due at ${when(f.due, f.zone || ctx.zone)}`]),
      };
    }
    case "digest": {
      const parts = [f.want ? `${plural(f.want, "book")} in Want to read` : "", f.reading ? `${plural(f.reading, "book")} you are reading` : "", f.reminders ? `${plural(f.reminders, "reminder")} set` : ""];
      return { ...base, title: "What is waiting", href: "/library?shelf=want", body: join(parts) };
    }
    case "import": return {
      ...base, title: "A library import finished", href: "/add",
      body: join([`${plural(f.total ?? 0, "document")} were added: ${f.ready ?? 0} ready and ${f.failed ?? 0} failed`, f.incomplete ? `${plural(f.incomplete, "document")} can be searched but something is missing` : "", f.failed || f.incomplete ? "Open the Add page to see which" : ""]),
    };
    case "stalled": return {
      ...base, title: "Processing has stopped", href: "/add",
      body: join([f.reason === "models" ? "The models are not downloaded, so new documents wait" : "No document has moved for fifteen minutes", `${plural(f.waiting ?? 0, "document")} waiting`, "Open the Add page to see what is happening"]),
    };
    case "paused": return { ...base, title: "Processing is paused", href: "/add", body: join(["Documents are waiting and nothing is moving", "Resume from the Add page when you are ready"]) };
    case "failures": {
      const stage = { identify: "being identified", extract: "being read", embed: "being indexed" }[String(f.stage ?? "")] ?? "in the pipeline";
      return { ...base, title: `${plural(f.failed ?? 0, "document")} failed in the last half hour`, href: "/add", body: join([`Most failed while ${stage}`, "Open the Add page to see why, then retry"]) };
    }
    case "disk": return { ...base, title: "Little space is left on this computer", href: "/add", body: join([`About ${f.free_gb ?? 0} GB is free`, "Bookhound needs room for new documents and their indexes. Free some space or move the library"]) };
  }
  return { ...base, title: "Notice", body: "" };
}

/**
 * One book that became ready, or an entry that folds several. Only the books the reader may open now are named or counted,
 * newest first, so a book that was withdrawn leaves no name and no count behind.
 */
function describeAdded(n: NoticeRow, ctx: Context): Described {
  const f = n.facts ?? {};
  const base = { href: null as string | null, files: [] as Described["files"], actions: [] as Described["actions"] };
  const docs: number[] = f.docs ?? [], missing = new Set<number>(f.faults ?? []);
  const seen = docs.filter((id) => ctx.visible.has(id));
  const title = (id: number) => ctx.visible.get(id) ?? "";
  if (!seen.length) return { ...base, title: docs.length === 1 ? "A book is ready to search" : "Books are ready to search", body: join([docs.length === 1 ? "It is no longer open to you" : "Some of them are no longer open to you"]) };
  if (docs.length === 1) return { ...base, title: `Ready to search: ${title(seen[0])}`, href: `/doc/${seen[0]}`, body: missing.has(seen[0]) ? join(["This book can be searched but something is missing"]) : "" };
  const incomplete = seen.filter((id) => missing.has(id)).length, names = seen.slice(0, 3).map(title), more = seen.length - names.length;
  return {
    ...base, title: `${plural(seen.length, "book")} ${seen.length === 1 ? "was" : "were"} added`, href: "/library?sort=newest",
    body: join([`The newest: ${names.join(", ")}${more ? `, and ${more} more` : ""}`, incomplete ? `${plural(incomplete, "book")} can be searched but something is missing` : ""]),
  };
}

function describeUpload(n: NoticeRow, ctx: Context, docHref: string | null): Described {
  const f = n.facts ?? {};
  const files = ctx.files;
  const count = (s: string) => files.filter((x) => x.state === s).length;
  const ready = count("ready"), already = count("already"), failed = count("failed"), open = files.filter((x) => ["received", "queued", "processing"].includes(x.state)).length;
  const total = Number(f.of ?? files.length), arrived = files.length;
  const stopped = !!f.stopped;
  const described = files.map((x) => {
    const href = x.state === "ready" && x.document_id != null && ctx.visible.has(x.document_id) ? `/doc/${x.document_id}` : null;
    const label = x.state === "ready" ? "Ready to search" : x.state === "failed" ? (REASONS[x.reason ?? "other"] ?? REASONS.other) : STATE_LABEL[x.state] ?? x.state;
    return { n: x.n, name: x.name, label, href, failed: x.state === "failed" };
  });
  const summary = [ready && `${ready} ready`, already && `${already} already in your library`, failed && `${failed} failed`, open && `${open} still being added`].filter(Boolean).join(", ");
  const tail = stopped ? `${arrived} of ${total} ${total === 1 ? "file" : "files"} arrived. The rest were not sent, so add them again` : "";

  if (total === 1 && files.length === 1) {
    const x = files[0], bookTitle = x.document_id != null ? ctx.visible.get(x.document_id) : undefined;
    const one = {
      ready: { title: bookTitle ? `Ready to search: ${bookTitle}` : "Ready to search", body: "", href: bookTitle ? `/doc/${x.document_id}` : null },
      already: { title: "Already in your library", body: "This file matches a book the library already has.", href: null },
      failed: { title: "Could not add the file", body: REASONS[x.reason ?? "other"] ?? REASONS.other, href: null },
    }[x.state] ?? { title: stopped ? "Upload stopped" : "Adding a file", body: stopped ? tail : STATE_LABEL[x.state] ?? "", href: null };
    return { ...one, files: described, actions: [] };
  }
  const title = stopped ? "Upload stopped" : open ? `Adding ${plural(total, "file")}` : failed ? `${plural(total, "file")} added, with problems` : `${plural(total, "file")} added`;
  return { title, body: join([summary, tail]), href: null, files: described, actions: [] };
}
