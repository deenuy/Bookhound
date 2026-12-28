// Notifications for one reader: the bell, the list, reminders to read, and the settings for each kind.
// Every query filters by the reader, and every title goes through VISIBLE, so a notice can not say more than the reader may see.
// The writes that come from the pipeline are in SQL (see upload_outcome in schema.sql). The scheduler is in notify-jobs.ts.
import { PassThrough } from "node:stream";
import { randomUUID } from "node:crypto";
import type { FastifyInstance, FastifyRequest } from "fastify";
import { type Clock, canonicalZone, instantOf, knownZone, nextOccurrence, parseClock, type Repeat } from "./clock.ts";
import { pool, rows, VISIBLE } from "./db.ts";
import { type Kind, type NoticeRow, type FileRow, describe } from "./notify-text.ts";

export type Queryable = { query(sql: string, params?: unknown[]): Promise<{ rows: any[] }> };
export class NoticeError extends Error {
  statusCode: number;
  constructor(message: string, statusCode = 400) { super(message); this.statusCode = statusCode; }
}

export const KINDS: Kind[] = ["upload", "reminder", "digest", "import", "stalled", "paused", "failures", "disk", "added"];
export const CAP_PER_HOUR = 40; // automatic notices per reader and hour. An upload is an action the reader took, so it is not capped
export type Prefs = { kinds: Record<Kind, boolean>; quiet: { on: boolean; from: string; to: string }; digest: { at: string }; zone: string };
export const DEFAULT_PREFS: Prefs = {
  kinds: { upload: true, reminder: true, digest: false, import: true, stalled: true, paused: true, failures: true, disk: true, added: true },
  quiet: { on: false, from: "22:00", to: "07:00" }, digest: { at: "08:00" }, zone: "UTC",
};

/** The stored choices, with anything the reader has not chosen filled in from the defaults. */
export async function prefsOf(q: Queryable, user: string): Promise<Prefs> {
  const [r] = (await q.query(`SELECT prefs FROM notification_prefs WHERE user_id = $1`, [user])).rows;
  const p = (r?.prefs ?? {}) as Partial<Prefs>;
  return { kinds: { ...DEFAULT_PREFS.kinds, ...p.kinds }, quiet: { ...DEFAULT_PREFS.quiet, ...p.quiet }, digest: { ...DEFAULT_PREFS.digest, ...p.digest }, zone: p.zone || DEFAULT_PREFS.zone };
}

/**
 * Writes one notice. The dedupe key makes a repeated event a no-op, so a retry or a second scheduler can not send it twice.
 * Returns the new id, null when the key was already there, or "capped" when the reader has had too many this hour.
 * Call it inside the transaction of the change it reports, and with a cap only inside a transaction (the lock is per transaction).
 */
export async function addNotice(q: Queryable, n: { user: string; kind: Kind; key: string; document?: number | null; facts?: object; sealed?: boolean; cap?: number }): Promise<number | "capped" | null> {
  if (n.cap) {
    await q.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [`notices:${n.user}`]);
    const [{ count }] = (await q.query(`SELECT count(*)::int AS count FROM notices WHERE user_id = $1 AND created_at > now() - interval '1 hour'`, [n.user])).rows;
    if (count >= n.cap) return "capped";
  }
  const [r] = (await q.query(`INSERT INTO notices (user_id, kind, dedupe_key, document_id, facts, sealed) VALUES ($1, $2, $3, $4, $5, $6)
    ON CONFLICT (user_id, dedupe_key) DO NOTHING RETURNING id`,
    [n.user, n.kind, n.key, n.document ?? null, JSON.stringify(n.facts ?? {}), n.sealed ?? true])).rows;
  return r?.id ?? null;
}

/** Notices of kinds the reader has switched off are kept, but not shown and not counted. */
const shown = (prefs: Prefs) => Object.entries(prefs.kinds).filter(([, on]) => !on).map(([k]) => k);

export async function unreadCount(q: Queryable, user: string): Promise<number> {
  const off = shown(await prefsOf(q, user));
  const [r] = (await q.query(`SELECT count(*)::int AS n FROM notices WHERE user_id = $1 AND read_at IS NULL AND dismissed_at IS NULL AND NOT (kind = ANY($2))`, [user, off])).rows;
  return r.n;
}

/** The list the bell shows, with the words made now. Titles are read through VISIBLE, so a withdrawn book shows no name. */
export async function listNotices(q: Queryable, user: string) {
  const prefs = await prefsOf(q, user);
  const items: NoticeRow[] = (await q.query(`SELECT id, kind, facts, document_id, sealed, created_at, read_at, dismissed_at, updated_at FROM notices
    WHERE user_id = $1 AND dismissed_at IS NULL AND NOT (kind = ANY($2)) AND created_at > now() - interval '60 days'
    ORDER BY created_at DESC, id DESC LIMIT 100`, [user, shown(prefs)])).rows;
  const ids = items.map((i) => i.id);
  const files: (FileRow & { notice_id: number })[] = ids.length ? (await q.query(`SELECT notice_id, n, name, state, reason, document_id FROM upload_files WHERE notice_id = ANY($1) ORDER BY notice_id, n`, [ids])).rows : [];
  const booksIn = items.flatMap((i) => (i.kind === "added" ? [...(i.facts?.docs ?? []), ...(i.facts?.faults ?? [])] : []));
  const docIds = [...new Set([...items.map((i) => i.document_id), ...files.map((f) => f.document_id), ...booksIn].filter((x): x is number => x != null))];
  const titles = docIds.length ? (await q.query(`SELECT d.id, d.title FROM documents d WHERE ${VISIBLE} AND d.id = ANY($2)`, [user, docIds])).rows : [];
  const visible = new Map<number, string>(titles.map((t: { id: number; title: string }) => [t.id, t.title]));
  const byNotice = new Map<number, FileRow[]>();
  for (const f of files) byNotice.set(f.notice_id, [...(byNotice.get(f.notice_id) ?? []), f]);
  return {
    unread: await unreadCount(q, user),
    items: items.map((row) => {
      const text = describe(row, { visible, files: byNotice.get(row.id) ?? [], zone: prefs.zone });
      const reminder = row.facts?.reminder ?? null;
      return {
        id: row.id, kind: row.kind, title: text.title, body: text.body, href: text.href, files: text.files, actions: reminder ? text.actions : [],
        reminder, unread: row.read_at == null, at: row.created_at, updated_at: row.updated_at,
      };
    }),
  };
}

export async function markRead(q: Queryable, user: string, ids: number[] | null) {
  await q.query(`UPDATE notices SET read_at = now(), updated_at = now() WHERE user_id = $1 AND read_at IS NULL AND dismissed_at IS NULL AND ($2::bigint[] IS NULL OR id = ANY($2))`, [user, ids]);
}
export async function dismiss(q: Queryable, user: string, ids: number[]) {
  await q.query(`UPDATE notices SET dismissed_at = now(), updated_at = now() WHERE user_id = $1 AND id = ANY($2) AND dismissed_at IS NULL`, [user, ids]);
}
/** Undoes a dismissal made in the last hour. Older ones stay gone. */
export async function undismiss(q: Queryable, user: string, ids: number[]) {
  await q.query(`UPDATE notices SET dismissed_at = NULL, updated_at = now() WHERE user_id = $1 AND id = ANY($2) AND dismissed_at > now() - interval '1 hour'`, [user, ids]);
}

// ---- Reminders

export type Reminder = { id: number; document_id: number; repeat: Repeat; local_time: string; zone: string; due_at: Date; title: string };
const DAY_MS = 86_400_000;

/** What a reminder may be set on: a book the reader can open, and which they want to read or are reading. */
export async function remindable(q: Queryable, user: string, document: number): Promise<{ title: string }> {
  const [d] = (await q.query(`SELECT d.title, m.mark, EXISTS (SELECT 1 FROM events e WHERE e.user_id = $1 AND e.document_id = d.id AND e.kind = 'read') AS reading
    FROM documents d LEFT JOIN reading_marks m ON m.document_id = d.id AND m.user_id = $1 WHERE ${VISIBLE} AND d.id = $2`, [user, document])).rows;
  if (!d) throw new NoticeError("No such document", 404);
  if (d.mark === "finished") throw new NoticeError("This book is finished, so there is nothing to remind you of. Reminders are for books you want to read or are reading.", 409);
  if (d.mark !== "want" && !d.reading) throw new NoticeError("Mark the book Want to read, or start reading it, to set a reminder.", 409);
  return { title: d.title };
}

export type ReminderInput = { document: number; repeat?: string; time?: string; date?: string; zone?: string };

/** Sets the one active reminder for a book, replacing the old one. Times are checked here, and due_at is worked out once. */
export async function setReminder(q: Queryable, user: string, input: ReminderInput, now = Date.now()): Promise<Reminder> {
  const repeat = (input.repeat ?? "once") as Repeat;
  if (!["once", "daily", "weekdays", "weekly"].includes(repeat)) throw new NoticeError("Choose once, every day, weekdays or every week.");
  const zone = input.zone ?? "";
  if (!knownZone(zone)) throw new NoticeError("This computer does not know your time zone. Reload the page and try again.");
  const at = parseClock(input.time ?? "") as Clock | null;
  if (!at) throw new NoticeError("Give the time as hours and minutes, for example 08:30.");
  await remindable(q, user, input.document);
  let due: number;
  if (repeat === "once") {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(input.date ?? "");
    if (!m) throw new NoticeError("Give the date for the reminder.");
    due = instantOf(+m[1], +m[2], +m[3], at.hour, at.minute, zone);
    if (due <= now) throw new NoticeError("That time has already passed. Choose a later time.");
    if (due > now + 366 * DAY_MS) throw new NoticeError("Choose a date within the next year.");
  } else {
    due = nextOccurrence(repeat, at, zone, now);
  }
  const [r] = (await q.query(`INSERT INTO reminders (user_id, document_id, repeat, local_time, zone, due_at) VALUES ($1, $2, $3, make_time($4, $5, 0), $6, $7)
    ON CONFLICT (user_id, document_id) WHERE status = 'active'
    DO UPDATE SET repeat = excluded.repeat, local_time = excluded.local_time, zone = excluded.zone, due_at = excluded.due_at, updated_at = now()
    RETURNING id, document_id, repeat, to_char(local_time, 'HH24:MI') AS local_time, zone, due_at`,
    [user, input.document, repeat, at.hour, at.minute, zone, new Date(due)])).rows;
  return { ...r, title: "" };
}

/** Changes the active reminder of one reader, if there is one. Returns false when nothing matched. */
async function changeReminder(q: Queryable, user: string, id: number, sql: string): Promise<boolean> {
  const { rows: r } = await q.query(`UPDATE reminders SET ${sql}, updated_at = now() WHERE id = $1 AND user_id = $2 AND status = 'active' RETURNING id`, [id, user]);
  return r.length > 0;
}
export const cancelReminder = (q: Queryable, user: string, id: number) => changeReminder(q, user, id, `status = 'cancelled'`);
export const finishReminder = (q: Queryable, user: string, id: number) => changeReminder(q, user, id, `status = 'done'`);
export async function snoozeReminder(q: Queryable, user: string, id: number, minutes: number): Promise<boolean> {
  if (![10, 60, 1440].includes(minutes)) throw new NoticeError("Snooze for 10 minutes, an hour or a day.");
  const { rows: r } = await q.query(`UPDATE reminders SET due_at = now() + make_interval(mins => $3), updated_at = now() WHERE id = $1 AND user_id = $2 AND status = 'active' RETURNING id`, [id, user, minutes]);
  return r.length > 0;
}

export async function listReminders(q: Queryable, user: string) {
  return (await q.query(`SELECT r.id, r.document_id, r.repeat, to_char(r.local_time, 'HH24:MI') AS local_time, r.zone, r.due_at, d.title
    FROM reminders r JOIN documents d ON d.id = r.document_id WHERE r.user_id = $1 AND r.status = 'active' AND ${VISIBLE} ORDER BY r.due_at LIMIT 200`, [user])).rows;
}

// ---- Uploads. The browser says which batch a file belongs to, and how many files it means to send.

const BATCH = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
export type Batch = { id: string; n: number; of: number; single: boolean };
/** A file without a batch is a batch of one, so every upload has a notification. */
export function batchOf(query: { batch?: string; n?: string; of?: string }): Batch {
  const n = Number(query.n), of = Number(query.of);
  if (!BATCH.test(query.batch ?? "") || !Number.isInteger(n) || !Number.isInteger(of) || n < 1 || of < n || of > 1000)
    return { id: randomUUID(), n: 1, of: 1, single: true };
  return { id: query.batch!, n, of, single: false };
}
const batchKey = (b: Batch) => `upload:${b.id}`;

/** A file has arrived and is saved. Its content is checked against the library at once, so a copy is known before the next scan. */
export async function fileArrived(q: Queryable, user: string, b: Batch, name: string, sha: string) {
  const [{ id }] = (await q.query(`INSERT INTO notices (user_id, kind, dedupe_key, sealed, facts) VALUES ($1, 'upload', $2, $3, jsonb_build_object('of', $4::int))
    ON CONFLICT (user_id, dedupe_key) DO UPDATE SET updated_at = now() RETURNING id`, [user, batchKey(b), b.single, b.of])).rows;
  await q.query(`INSERT INTO upload_files (notice_id, n, name, sha256) VALUES ($1, $2, $3, $4)
    ON CONFLICT (notice_id, n) DO UPDATE SET name = excluded.name, sha256 = excluded.sha256, state = 'received', reason = NULL, document_id = NULL, received_at = now(), updated_at = now()`,
    [id, b.n, name.slice(0, 150), sha]);
  if (b.single) await q.query(`UPDATE notices SET sealed = true WHERE id = $1`, [id]);
  await q.query(`SELECT upload_duplicate($1, d.id) FROM documents d WHERE d.sha256 = $1 LIMIT 1`, [sha]);
}

/** A file that could not be received. The reader sees why, and what to do. */
export async function fileFailed(q: Queryable, user: string, b: Batch, name: string, reason: string) {
  const [{ id }] = (await q.query(`INSERT INTO notices (user_id, kind, dedupe_key, sealed, facts) VALUES ($1, 'upload', $2, $3, jsonb_build_object('of', $4::int))
    ON CONFLICT (user_id, dedupe_key) DO UPDATE SET updated_at = now() RETURNING id`, [user, batchKey(b), b.single, b.of])).rows;
  await q.query(`INSERT INTO upload_files (notice_id, n, name, sha256, state, reason) VALUES ($1, $2, $3, '', 'failed', $4)
    ON CONFLICT (notice_id, n) DO UPDATE SET state = 'failed', reason = excluded.reason, updated_at = now()`, [id, b.n, name.slice(0, 150), reason]);
  if (b.single) await q.query(`UPDATE notices SET sealed = true WHERE id = $1`, [id]);
  await q.query(`SELECT upload_touch(ARRAY[$1::bigint])`, [id]);
}

/** The browser has sent its last file. Until then the batch stays open, so its summary is not final. */
export async function sealBatch(q: Queryable, user: string, batch: string) {
  await q.query(`UPDATE notices SET sealed = true, updated_at = now(), read_at = NULL WHERE user_id = $1 AND dedupe_key = $2 AND NOT sealed`, [user, `upload:${batch}`]);
}

// ---- Books that are ready. A book is announced once, to each reader who may open it. Books that arrive close together
// fold into one entry that updates itself, so a large import makes one entry, not hundreds. The scheduler calls this
// (announceBooks in notify-jobs.ts), never the pipeline, so a notice can not slow or fail a book.

/** Books that arrive this close together share one entry. A longer quiet time starts a new entry. */
export const FOLD_GAP_MINUTES = 30;
type Folded = { docs: number[]; faults: number[]; last: string }; // newest first. Ids only: titles are read on each request

/**
 * Tells each reader who may open the book, except the one who uploaded it: that reader already has the upload notice, which
 * says the same. Joins the reader's newest open entry when its last book came less than the gap before, otherwise starts one.
 * Returns who was told and whether the entry is new or was folded. Call it inside the transaction that marks the book announced.
 */
export async function announceBook(q: Queryable, book: { id: number; faults: string[] }, readers: string[], now = Date.now()): Promise<{ user: string; outcome: "new" | "folded" | "capped" }[]> {
  // The rule of VISIBLE, for many readers at once: an empty collection is open to every reader in the list.
  const told: { user_id: string }[] = (await q.query(`SELECT u.user_id FROM unnest($2::text[]) AS u(user_id)
    WHERE EXISTS (SELECT 1 FROM documents d WHERE d.id = $1 AND d.collection IN (SELECT name FROM collections WHERE members = '{}' OR u.user_id = ANY(members)))
      AND NOT EXISTS (SELECT 1 FROM upload_files f JOIN notices n ON n.id = f.notice_id WHERE f.document_id = $1 AND n.user_id = u.user_id)
    ORDER BY u.user_id`, [book.id, readers])).rows;
  const out: { user: string; outcome: "new" | "folded" | "capped" }[] = [];
  for (const { user_id: user } of told) {
    // The lock is per reader, so two books that finish together fold into one entry, not two.
    await q.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [`added:${user}`]);
    const [open] = (await q.query(`SELECT id, facts FROM notices WHERE user_id = $1 AND kind = 'added' AND dismissed_at IS NULL ORDER BY id DESC LIMIT 1`, [user])).rows;
    const fault = book.faults.length ? [book.id] : [];
    const folds = !!open && now - Date.parse(open.facts.last) < FOLD_GAP_MINUTES * 60_000;
    if (folds) {
      const f = open.facts as Folded;
      // Unread again, so the new count is news. The banner keys on the entry, so it does not pop up again for each book.
      await q.query(`UPDATE notices SET facts = $2, read_at = NULL, updated_at = now() WHERE id = $1`,
        [open.id, JSON.stringify({ docs: [book.id, ...f.docs], faults: [...fault, ...f.faults], last: new Date(now).toISOString() })]);
    } else {
      // The key is the first book of the entry, so it is unique for this reader and a repeat changes nothing. A new entry
      // is an automatic notice, so it counts against the hourly cap like the others. Joining one never does.
      const made = await addNotice(q, { user, kind: "added", key: `added:${book.id}`, facts: { docs: [book.id], faults: fault, last: new Date(now).toISOString() }, cap: CAP_PER_HOUR });
      out.push({ user, outcome: made === "capped" ? "capped" : "new" });
      continue;
    }
    out.push({ user, outcome: "folded" });
  }
  return out;
}

// ---- Routes

export async function notify(app: FastifyInstance) {
  const body = <T>(req: FastifyRequest): T => (req.body ?? {}) as T;
  const ids = (x: unknown): number[] | null => (Array.isArray(x) ? x.map(Number).filter((n) => Number.isInteger(n) && n > 0).slice(0, 500) : null);

  app.get("/notices", async (req) => listNotices(pool, req.user));
  app.post<{ Body: { ids?: number[] } }>("/notices/read", async (req) => { await markRead(pool, req.user, ids(body<{ ids?: number[] }>(req).ids)); return { ok: true }; });
  app.post<{ Body: { ids?: number[] } }>("/notices/dismiss", async (req, reply) => {
    const list = ids(body<{ ids?: number[] }>(req).ids);
    if (!list?.length) return reply.code(400).send({ error: "Choose the notices to dismiss." });
    await dismiss(pool, req.user, list);
    return { ok: true };
  });
  app.post<{ Body: { ids?: number[] } }>("/notices/undo", async (req, reply) => {
    const list = ids(body<{ ids?: number[] }>(req).ids);
    if (!list?.length) return reply.code(400).send({ error: "Choose the notices to bring back." });
    await undismiss(pool, req.user, list);
    return { ok: true };
  });

  app.get("/notices/settings", async (req) => prefsOf(pool, req.user));
  // The zone is chosen on the Account page and kept there. The browser's zone is only a first guess, used until a zone is stored.
  app.put<{ Body: Partial<Prefs> & { zone_guess?: string } }>("/notices/settings", async (req) => {
    const next = body<Partial<Prefs> & { zone_guess?: string }>(req), current = await prefsOf(pool, req.user);
    const [stored] = (await pool.query(`SELECT prefs ? 'zone' AS chosen FROM notification_prefs WHERE user_id = $1`, [req.user])).rows;
    const guess = canonicalZone(String(next.zone_guess ?? ""));
    const merged: Prefs = {
      kinds: { ...current.kinds, ...pick(next.kinds, KINDS) },
      quiet: { ...current.quiet, ...next.quiet },
      digest: { ...current.digest, ...next.digest },
      zone: stored?.chosen ? current.zone : guess ?? current.zone,
    };
    for (const t of [merged.quiet.from, merged.quiet.to, merged.digest.at]) if (!parseClock(t)) throw new NoticeError("Give times as hours and minutes, for example 07:00.");
    await pool.query(`INSERT INTO notification_prefs (user_id, prefs) VALUES ($1, $2) ON CONFLICT (user_id) DO UPDATE SET prefs = excluded.prefs, updated_at = now()`, [req.user, JSON.stringify(merged)]);
    return merged;
  });

  app.get("/reminders", async (req) => listReminders(pool, req.user));
  app.post<{ Body: ReminderInput }>("/reminders", async (req) => {
    const r = await setReminder(pool, req.user, body<ReminderInput>(req));
    return { ...r, title: (await remindable(pool, req.user, r.document_id)).title };
  });
  app.delete<{ Params: { id: string } }>("/reminders/:id", async (req, reply) => (await cancelReminder(pool, req.user, Number(req.params.id))) ? { ok: true } : reply.code(404).send({ error: "No such reminder" }));
  app.post<{ Params: { id: string } }>("/reminders/:id/done", async (req, reply) => (await finishReminder(pool, req.user, Number(req.params.id))) ? { ok: true } : reply.code(404).send({ error: "No such reminder" }));
  app.post<{ Params: { id: string }; Body: { minutes?: number } }>("/reminders/:id/snooze", async (req, reply) => {
    if (!(await snoozeReminder(pool, req.user, Number(req.params.id), Number(body<{ minutes?: number }>(req).minutes)))) return reply.code(404).send({ error: "No such reminder" });
    return { ok: true };
  });

  // The bell's live update. The page is sent a short message when something changed; it then asks for the list again.
  // Polling is cheap here (one index lookup a few seconds), and it works through any proxy that passes a stream.
  app.get("/notices/live", async (req, reply) => {
    const out = new PassThrough();
    let last: string | null = (req.headers["last-event-id"] as string | undefined) ?? null;
    const check = async () => {
      const [r] = await rows(`SELECT coalesce(max(updated_at)::text, '') AS at FROM notices WHERE user_id = $1`, [req.user]);
      if (r.at === last) return;
      last = r.at;
      out.write(`id: ${last}\nevent: changed\ndata: ${JSON.stringify({ unread: await unreadCount(pool, req.user) })}\n\n`);
    };
    const poll = setInterval(() => check().catch(() => out.end()), 3000);
    const beat = setInterval(() => out.write(": still here\n\n"), 20_000);
    reply.raw.on("close", () => { clearInterval(poll); clearInterval(beat); out.destroy(); });
    out.write("retry: 3000\n\n");
    void check().catch(() => out.end());
    return reply.type("text/event-stream").header("cache-control", "no-cache").send(out);
  });
}

function pick<T extends string>(value: Partial<Record<T, boolean>> | undefined, keys: T[]): Partial<Record<T, boolean>> {
  const out: Partial<Record<T, boolean>> = {};
  for (const k of keys) if (typeof value?.[k] === "boolean") out[k] = value[k];
  return out;
}
