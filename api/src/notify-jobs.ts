// The notification scheduler. It runs in the api, not in the worker: the worker can be busy for hours with one large PDF,
// and a reminder must not wait behind it. Every job is safe to run twice, and two api processes may run at once:
// reminders and ready books are claimed with FOR UPDATE SKIP LOCKED, and the pipeline pass holds one advisory lock.
import { statfs, stat } from "node:fs/promises";
import { dirname, join } from "node:path";
import { homedir } from "node:os";
import type { FastifyInstance } from "fastify";
import type pg from "pg";
import { dateOf, inQuiet, nextOccurrence, parseClock, wallAt, type Repeat } from "./clock.ts";
import { pool, VISIBLE } from "./db.ts";
import { addNotice, announceBook, CAP_PER_HOUR, prefsOf, type Queryable } from "./notify.ts";

const TICK = 30_000, MIN = 60_000;
/** Thresholds, each with its reason in docs/NOTIFICATIONS-GUIDE.md. */
export const IMPORT_MIN = 20;          // a smaller batch is not worth a message: the Add page already shows it
export const FAILURES_MIN = 5;         // in one half hour window, a handful of failures is normal noise
export const FAILURE_WINDOW = 30 * MIN;
export const STALL_AFTER = 15 * MIN;   // no document moved for this long, while work is waiting
export const PAUSE_AFTER = 30 * MIN;   // a deliberate pause is worth a reminder once it has lasted this long
export const UPLOAD_STOP_AFTER = 15 * MIN;  // a batch with no news for this long has stopped
export const UPLOAD_LOST_AFTER = 24 * 60 * MIN; // a file that never became a document is reported after a day
export const FREE_MIN_GB = 10, FREE_MIN_SHARE = 0.05;

type Log = FastifyInstance["log"];
const note = (log: Log, kind: string, outcome: string, started: number) => log.info({ event: "notification.sent", kind, outcome, ms: Date.now() - started });

async function inTransaction<T>(fn: (c: pg.PoolClient) => Promise<T>): Promise<T> {
  const c = await pool.connect();
  try {
    await c.query("BEGIN");
    const out = await fn(c);
    await c.query("COMMIT");
    return out;
  } catch (e) {
    await c.query("ROLLBACK").catch(() => {});
    throw e;
  } finally { c.release(); }
}

/** The data folder is made when the first document arrives, so the disk is read from the nearest folder that exists. */
async function existing(path: string): Promise<string> {
  for (let p = path; ; p = dirname(p)) {
    if (await stat(p).then(() => true, () => false)) return p;
    if (dirname(p) === p) return p;
  }
}

/** Upload batches that have gone quiet. A batch with no news for fifteen minutes is marked stopped, and says how many arrived. */
export async function sweepUploads(log: Log, now = Date.now()) {
  const stopped = await pool.query(`UPDATE notices SET sealed = true, facts = facts || '{"stopped": true}', updated_at = now(), read_at = NULL
    WHERE kind = 'upload' AND NOT sealed AND updated_at < $1 RETURNING id`, [new Date(now - UPLOAD_STOP_AFTER)]);
  for (const _ of stopped.rows) note(log, "upload", "stopped", now);
  const lost = await pool.query(`WITH old AS (UPDATE upload_files f SET state = 'failed', reason = 'not_picked_up', updated_at = now()
    FROM notices n WHERE n.id = f.notice_id AND f.state = 'received' AND n.kind = 'upload' AND n.updated_at < $1 RETURNING f.notice_id)
    SELECT upload_touch(array_agg(DISTINCT notice_id)) FROM old`, [new Date(now - UPLOAD_LOST_AFTER)]);
  return stopped.rowCount! + (lost.rowCount ?? 0);
}

/**
 * Sends reminders that are due. One transaction claims up to fifty rows, so two schedulers never take the same reminder.
 * A reminder that is due while quiet hours run is left as it is and is sent when they end. When the computer was off,
 * the missed times are not each sent: one notice is sent, and the next time is worked out from now.
 */
export async function fireReminders(log: Log, now = Date.now()): Promise<number> {
  return inTransaction(async (c) => {
    const due = (await c.query(`SELECT id, user_id, document_id, repeat, to_char(local_time, 'HH24:MI') AS local_time, zone, due_at FROM reminders
      WHERE status = 'active' AND due_at <= $1 ORDER BY due_at LIMIT 50 FOR UPDATE SKIP LOCKED`, [new Date(now)])).rows;
    let sent = 0;
    for (const r of due) {
      const started = Date.now();
      const outcome = await fireOne(c, r, now);
      if (outcome === "sent") { sent++; note(log, "reminder", outcome, started); }
      else log.info({ event: "notification.skipped", kind: "reminder", outcome, ms: Date.now() - started });
    }
    return sent;
  });
}

type Due = { id: number; user_id: string; document_id: number; repeat: Repeat; local_time: string; zone: string; due_at: Date };
async function fireOne(c: pg.PoolClient, r: Due, now: number): Promise<string> {
  const [d] = (await c.query(`SELECT (${VISIBLE}) AS visible, m.mark, EXISTS (SELECT 1 FROM events e WHERE e.user_id = $1 AND e.document_id = d.id AND e.kind = 'read') AS reading
    FROM documents d LEFT JOIN reading_marks m ON m.document_id = d.id AND m.user_id = $1 WHERE d.id = $2`, [r.user_id, r.document_id])).rows;
  // A reminder ends quietly when its book can no longer be opened, is finished, or is no longer wanted or read.
  const end = (status: string, outcome: string) => c.query(`UPDATE reminders SET status = $2, updated_at = now() WHERE id = $1`, [r.id, status]).then(() => outcome);
  if (!d?.visible) return end("cancelled", "unavailable");
  if (d.mark === "finished") return end("cancelled", "finished");
  if (d.mark !== "want" && !d.reading) return end("cancelled", "not_wanted");

  const prefs = await prefsOf(c as Queryable, r.user_id);
  if (prefs.quiet.on && inQuiet(now, prefs.quiet, prefs.zone)) return "quiet"; // stays due; sent when quiet hours end
  const dueMs = r.due_at.getTime();
  const id = await addNotice(c, {
    user: r.user_id, kind: "reminder", key: `reminder:${r.id}:${dueMs}`, document: r.document_id, cap: CAP_PER_HOUR,
    facts: { reminder: r.id, due: new Date(dueMs).toISOString(), zone: r.zone, late_minutes: Math.max(0, Math.floor((now - dueMs) / MIN)) },
  });
  if (id === "capped") return "capped"; // stays due, and is sent in the next hour
  if (r.repeat === "once") await c.query(`UPDATE reminders SET status = 'done', updated_at = now() WHERE id = $1`, [r.id]);
  else {
    const at = parseClock(r.local_time)!;
    const next = nextOccurrence(r.repeat, at, r.zone, Math.max(now, dueMs), wallAt(dueMs, r.zone).weekday);
    await c.query(`UPDATE reminders SET due_at = $2, updated_at = now() WHERE id = $1`, [r.id, new Date(next)]);
  }
  if (!prefs.kinds.reminder) return "off";
  return id ? "sent" : "again";
}

/** A short daily digest of what is waiting, sent once a local day at the reader's chosen time, and only when there is something. */
export async function sendDigests(log: Log, now = Date.now()): Promise<number> {
  const users = (await pool.query(`SELECT user_id FROM notification_prefs WHERE (prefs->'kinds'->>'digest')::boolean IS TRUE`)).rows;
  let sent = 0;
  for (const { user_id: user } of users) {
    const started = Date.now();
    const prefs = await prefsOf(pool, user);
    const at = parseClock(prefs.digest.at);
    const local = wallAt(now, prefs.zone);
    if (!at || local.hour * 60 + local.minute < at.hour * 60 + at.minute) continue;
    const [c] = (await pool.query(`SELECT count(*) FILTER (WHERE m.mark = 'want')::int AS want,
        count(*) FILTER (WHERE m.mark IS DISTINCT FROM 'finished' AND EXISTS (SELECT 1 FROM events e WHERE e.user_id = $1 AND e.document_id = d.id AND e.kind = 'read'))::int AS reading
      FROM reading_marks m JOIN documents d ON d.id = m.document_id WHERE m.user_id = $1 AND ${VISIBLE}`, [user])).rows;
    const [{ reminders }] = (await pool.query(`SELECT count(*)::int AS reminders FROM reminders WHERE user_id = $1 AND status = 'active' AND due_at < $2`, [user, new Date(now + 86_400_000)])).rows;
    if (!c.want && !c.reading && !reminders) { log.info({ event: "notification.skipped", kind: "digest", outcome: "empty", ms: Date.now() - started }); continue; }
    const id = await inTransaction((tx) => addNotice(tx, { user, kind: "digest", key: `digest:${dateOf(now, prefs.zone)}`, facts: { want: c.want, reading: c.reading, reminders }, cap: CAP_PER_HOUR }));
    if (id && id !== "capped") { sent++; note(log, "digest", "sent", started); }
  }
  return sent;
}

/**
 * Tells readers about books that became ready, once each. A book is claimed and marked announced in the transaction that
 * writes its notices, so a crash, a retry or a second scheduler can not send it twice. A book that fails is tried again on
 * the next tick, and never stops the others. Titles are never logged.
 */
export async function announceBooks(log: Log, readers: string[], now = Date.now()): Promise<number> {
  const waiting = (await pool.query(`SELECT id FROM documents WHERE stage = 'ready' AND announced = false ORDER BY updated_at, id LIMIT 50`)).rows;
  let told = 0;
  for (const { id } of waiting) {
    const started = Date.now();
    try {
      const sent = await inTransaction(async (c) => {
        const [b] = (await c.query(`SELECT id, faults FROM documents WHERE id = $1 AND stage = 'ready' AND announced = false FOR UPDATE SKIP LOCKED`, [id])).rows;
        if (!b) return [];
        const out = await announceBook(c, b, readers, now);
        await c.query(`UPDATE documents SET announced = true WHERE id = $1`, [id]);
        return out;
      });
      if (!sent.length) log.info({ event: "notification.skipped", kind: "added", outcome: "no_reader", ms: Date.now() - started });
      for (const s of sent) {
        if (s.outcome === "capped") log.info({ event: "notification.skipped", kind: "added", outcome: "capped", ms: Date.now() - started });
        else { note(log, "added", s.outcome, started); told++; }
      }
    } catch (e) {
      log.warn({ event: "notification.failed", job: "added", code: (e as { code?: string }).code ?? "" });
    }
  }
  return told;
}

const stateOf = async (c: Queryable, key: string) => (await c.query(`SELECT value FROM app_state WHERE key = $1`, [key])).rows[0]?.value ?? null;
const setState = (c: Queryable, key: string, value: unknown) => c.query(`INSERT INTO app_state (key, value) VALUES ($1, $2) ON CONFLICT (key) DO UPDATE SET value = excluded.value`, [key, JSON.stringify(value)]);
const clearState = (c: Queryable, key: string) => c.query(`DELETE FROM app_state WHERE key = $1`, [key]);

/**
 * Messages about the background pipeline, for the owner only. They describe the state of the whole queue, so there is
 * one message for a whole import, not one per book. Each is keyed to the episode it describes, so it is sent once.
 * The state is kept in app_state, and one advisory lock stops two passes from deciding at the same time.
 */
export async function pipelinePass(owner: string, log: Log, dataDir: string, now = Date.now(), disk = statfs): Promise<number> {
  const started = Date.now();
  let sent = 0;
  await inTransaction(async (c) => {
    await c.query(`SELECT pg_advisory_xact_lock(7332)`);
    const [s] = (await c.query(`SELECT (SELECT count(*) FROM documents WHERE stage IN ('added','identified','extracted'))::int AS waiting,
        coalesce((SELECT value = 'true'::jsonb FROM app_state WHERE key = 'paused'), false) AS paused,
        (SELECT value->>'doing' FROM app_state WHERE key = 'worker') AS doing,
        coalesce((SELECT greatest(max(lease_until) - interval '30 minutes', max(updated_at)) FROM documents), 'epoch'::timestamptz) AS last_activity`)).rows;
    const say = async (kind: string, key: string, facts: object) => { if (await addNotice(c, { user: owner, kind: kind as any, key, facts, cap: CAP_PER_HOUR })) sent++; };

    // An import is every document that arrives while work is waiting. It is reported when the queue is empty again.
    const session = (await stateOf(c, "notify.session")) as { since: string } | null;
    if (s.waiting > 0 && !session) await setState(c, "notify.session", { since: new Date(now).toISOString() });
    if (s.waiting === 0 && session) {
      const [t] = (await c.query(`SELECT count(*)::int AS total, count(*) FILTER (WHERE stage = 'ready')::int AS ready, count(*) FILTER (WHERE stage = 'failed')::int AS failed,
          count(*) FILTER (WHERE stage = 'ready' AND faults <> '{}')::int AS incomplete FROM documents WHERE created_at >= $1`, [session.since])).rows;
      if (t.total >= IMPORT_MIN) {
        await say("import", `import:${session.since}`, { total: t.total, ready: t.ready, failed: t.failed, incomplete: t.incomplete });
        // For the owner the import message wins: the entries of books announced during this import are set aside, so the
        // owner sees one summary. Readers who are not the owner keep their entries, because they get no import message.
        await c.query(`UPDATE notices SET dismissed_at = now(), updated_at = now() WHERE user_id = $1 AND kind = 'added' AND dismissed_at IS NULL
          AND (facts->>'last')::timestamptz >= $2::timestamptz`, [owner, session.since]);
      }
      await clearState(c, "notify.session");
    }

    const paused = (await stateOf(c, "notify.paused")) as { since: string } | null;
    if (s.paused && s.waiting > 0) {
      const since = paused?.since ?? new Date(now).toISOString();
      if (!paused) await setState(c, "notify.paused", { since });
      if (now - Date.parse(since) >= PAUSE_AFTER) await say("paused", `paused:${since}`, { waiting: s.waiting });
    } else if (paused) await clearState(c, "notify.paused");

    const stalled = (await stateOf(c, "notify.stalled")) as { since: string } | null;
    const stuck = s.waiting > 0 && !s.paused && now - new Date(s.last_activity).getTime() > STALL_AFTER;
    if (stuck) {
      const since = stalled?.since ?? new Date(now).toISOString();
      if (!stalled) await setState(c, "notify.stalled", { since });
      await say("stalled", `stalled:${since}`, { waiting: s.waiting, reason: s.doing === "waiting for models" ? "models" : "idle" });
    } else {
      if (stalled) await clearState(c, "notify.stalled");
      // It works, so the message is no longer news. It stays in the list. This also covers a message from before this rule.
      await c.query("UPDATE notices SET read_at = now(), updated_at = now() WHERE kind = 'stalled' AND read_at IS NULL");
    }

    const [f] = (await c.query(`SELECT count(*)::int AS n, (SELECT failed_stage FROM documents WHERE stage = 'failed' AND updated_at > $1 AND failed_stage IS NOT NULL
      GROUP BY failed_stage ORDER BY count(*) DESC LIMIT 1) AS stage FROM documents WHERE stage = 'failed' AND updated_at > $1`, [new Date(now - FAILURE_WINDOW)])).rows;
    if (f.n >= FAILURES_MIN) await say("failures", `failures:${Math.floor(now / FAILURE_WINDOW)}`, { failed: f.n, stage: f.stage });
  });

  // Free space is read from the operating system, and is cheap to ask. A computer that is nearly full stops the library quietly.
  try {
    const st = await disk(await existing(dataDir));
    const free = Number(st.bavail) * Number(st.bsize), total = Number(st.blocks) * Number(st.bsize);
    if (free < FREE_MIN_GB * 1e9 || free / total < FREE_MIN_SHARE)
      await inTransaction((c) => addNotice(c, { user: owner, kind: "disk", key: `disk:${new Date(now).toISOString().slice(0, 10)}`, facts: { free_gb: Math.round(free / 1e9) }, cap: CAP_PER_HOUR })).then((id) => { if (id && id !== "capped") sent++; });
  } catch (e) { log.warn({ event: "notification.failed", job: "disk", code: (e as { code?: string }).code ?? "" }); }
  if (sent) note(log, "pipeline", "sent", started);
  return sent;
}

/** Old notices and finished reminders are removed after ninety days. Nothing the reader still has to act on is removed. */
export async function retain(log: Log) {
  const notices = await pool.query(`DELETE FROM notices WHERE (read_at < now() - interval '90 days' OR dismissed_at < now() - interval '90 days' OR created_at < now() - interval '180 days')`);
  const reminders = await pool.query(`DELETE FROM reminders WHERE status <> 'active' AND updated_at < now() - interval '90 days'`);
  log.info({ event: "notification.retained", notices: notices.rowCount, reminders: reminders.rowCount });
}

/** Starts the jobs. Each runs on its own, and one that fails is logged by its code only and tried again on the next tick. */
export function startNotifications(app: FastifyInstance, opts: { owner: string; dataDir?: string; readers?: string[] }) {
  const dataDir = opts.dataDir ?? process.env.DATA_DIR?.replace(/^~(?=\/)/, homedir()) ?? join(homedir(), ".bookhound");
  // Everyone the server lets in, as server.ts reads them. Permission for each book is still checked in SQL.
  const readers = opts.readers ?? [...new Set([...(process.env.ALLOWED_USERS ?? "").split(","), process.env.DEV_USER ?? ""].map((s) => s.trim()).filter(Boolean))];
  let busy = false, lastRetain = "";
  const tick = async () => {
    if (busy) return;
    busy = true;
    try {
      const jobs: [string, () => Promise<unknown>][] = [
        ["uploads", () => sweepUploads(app.log)],
        ["reminders", () => fireReminders(app.log)],
        ["digest", () => sendDigests(app.log)],
        ["added", () => announceBooks(app.log, readers)],
        ["pipeline", () => pipelinePass(opts.owner, app.log, dataDir)],
      ];
      if (lastRetain !== dateOf(Date.now(), "UTC")) { lastRetain = dateOf(Date.now(), "UTC"); jobs.push(["retain", () => retain(app.log)]); }
      for (const [job, run] of jobs) {
        try { await run(); } catch (e) { app.log.warn({ event: "notification.failed", job, code: (e as { code?: string }).code ?? "" }); }
      }
    } finally { busy = false; }
  };
  const timer = setInterval(tick, TICK);
  timer.unref();
  setTimeout(tick, 5_000).unref();
  return () => clearInterval(timer);
}
