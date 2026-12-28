// Notifications against a real Postgres: uploads and the pipeline, reminders across daylight saving, quiet hours,
// two schedulers at once, permissions, and what is written to the log. Run by `make test` on the test database.
import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import pg from "pg";
import { instantOf, wallAt, nextOccurrence, inQuiet, quietEnd, knownZone } from "../src/clock.ts";
import { addNotice, announceBook, batchOf, CAP_PER_HOUR, fileArrived, fileFailed, listNotices, NoticeError, remindable, setReminder, splitShared } from "../src/notify.ts";
import { announceBooks, announceFailures, fireReminders, pipelinePass, sweepUploads, STALL_AFTER, UPLOAD_LOST_AFTER } from "../src/notify-jobs.ts";
import { describe } from "../src/notify-text.ts";

const url = process.env.DATABASE_URL ?? "";
assert.match(url, /\/bookhound_(test|notify)$/, "Only a test database may be used here. Run: make test");
const db = new pg.Pool({ connectionString: url, max: 6 });
const q = async (sql: string, params: unknown[] = []) => (await db.query(sql, params)).rows;
const tag = randomUUID().slice(0, 8), ann = `ann-${tag}`, ben = `ben-${tag}`;
const open = `Open ${tag}`, closed = `Closed ${tag}`;
const logs: unknown[] = [];
const log = { info: (o: unknown) => logs.push(o), warn: (o: unknown) => logs.push(o) } as unknown as Parameters<typeof fireReminders>[0];
const T = (y: number, mo: number, d: number, h = 0, mi = 0, zone = "UTC") => instantOf(y, mo, d, h, mi, zone);
const localOf = (ms: number, zone: string) => { const w = wallAt(ms, zone); return `${w.year}-${String(w.month).padStart(2, "0")}-${String(w.day).padStart(2, "0")} ${String(w.hour).padStart(2, "0")}:${String(w.minute).padStart(2, "0")}`; };

async function doc(title: string, collection = open, stage = "ready") {
  const sha = createHash("sha256").update(randomUUID()).digest("hex");
  const [d] = await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage) VALUES ($1, $2, $3, '.txt', 1, 0, $4, $5) RETURNING id, sha256`,
    [sha, `/nowhere/${sha}.txt`, collection, title, stage]);
  return d as { id: number; sha256: string };
}
const want = (user: string, id: number) => q(`INSERT INTO reading_marks (user_id, document_id, mark) VALUES ($1, $2, 'want')`, [user, id]);
const noticesOf = (user: string, kind: string) => q(`SELECT id, dedupe_key, facts FROM notices WHERE user_id = $1 AND kind = $2 ORDER BY id`, [user, kind]);
const titleInLogs = (title: string) => JSON.stringify(logs).includes(title);

before(async () => {
  await q(`INSERT INTO collections (name) VALUES ($1), ($2) ON CONFLICT DO NOTHING`, [open, closed]);
  await q(`UPDATE collections SET members = $2 WHERE name = $1`, [closed, [ann]]);
  await q(`DELETE FROM app_state WHERE key LIKE 'notify.%'`);
});
after(() => db.end());

test("the schema can be applied again without error", async () => {
  const sql = readFileSync(join(import.meta.dirname, "../../db/schema.sql"), "utf8");
  await db.query(sql);
  await db.query(sql);
});

test("a reminder lands on the same wall clock time across both daylight saving changes", async () => {
  const zone = "America/Toronto", reader = `dst-${tag}`;
  const book = await doc("Clock book", open);
  await want(reader, book.id);
  await setReminder(db, reader, { document: book.id, repeat: "daily", time: "08:00", zone }, T(2026, 3, 6, 9, 0, zone));
  const seen: string[] = [];
  for (let i = 0; i < 4; i++) {
    const [r] = await q(`SELECT due_at FROM reminders WHERE user_id = $1 AND document_id = $2 AND status = 'active'`, [reader, book.id]);
    seen.push(localOf(new Date(r.due_at).getTime(), zone));
    await fireReminders(log, new Date(r.due_at).getTime());
  }
  assert.deepEqual(seen, ["2026-03-07 08:00", "2026-03-08 08:00", "2026-03-09 08:00", "2026-03-10 08:00"]);
  const [after] = await q(`SELECT due_at FROM reminders WHERE user_id = $1 AND document_id = $2 AND status = 'active'`, [reader, book.id]);
  assert.equal(localOf(new Date(after.due_at).getTime(), zone), "2026-03-11 08:00");
  // Before and after the change the offset differs, so the instants are an hour apart on the clock in UTC.
  assert.equal(T(2026, 3, 8, 8, 0, zone) - T(2026, 3, 7, 8, 0, zone), 23 * 3600_000);
  assert.equal(T(2026, 11, 2, 8, 0, zone) - T(2026, 11, 1, 8, 0, zone), 24 * 3600_000); // the autumn change came at 02:00 on the first, so both mornings are on standard time
});

test("the autumn change: a 01:30 reminder happens once, at the first 01:30", () => {
  assert.equal(T(2026, 11, 1, 1, 30, "America/Toronto"), Date.UTC(2026, 10, 1, 5, 30));
  assert.equal(T(2026, 3, 8, 2, 30, "America/Toronto"), Date.UTC(2026, 2, 8, 7, 30)); // skipped hour reads as 03:30
  const weekdays = nextOccurrence("weekdays", { hour: 8, minute: 0 }, "Europe/London", T(2026, 6, 5, 9, 0, "Europe/London"));
  assert.equal(localOf(weekdays, "Europe/London"), "2026-06-08 08:00");
});

test("a reminder missed while the computer was off is sent once, and the next time is in the future", async () => {
  const reader = `off-${tag}`, book = await doc("Sleeping book", open);
  await want(reader, book.id);
  const now = Date.now();
  await setReminder(db, reader, { document: book.id, repeat: "daily", time: "08:00", zone: "UTC" }, now);
  await q(`UPDATE reminders SET due_at = now() - interval '3 days' WHERE user_id = $1`, [reader]);
  await fireReminders(log);
  const sent = await noticesOf(reader, "reminder");
  assert.equal(sent.length, 1);
  assert.ok(sent[0].facts.late_minutes >= 4000);
  const [r] = await q(`SELECT due_at FROM reminders WHERE user_id = $1`, [reader]);
  assert.ok(new Date(r.due_at).getTime() > Date.now());
});

test("quiet hours across midnight hold a reminder until they end", async () => {
  const reader = `quiet-${tag}`, book = await doc("Quiet book", open), zone = "Europe/London";
  await want(reader, book.id);
  await db.query(`INSERT INTO notification_prefs (user_id, prefs) VALUES ($1, $2)`, [reader, JSON.stringify({ quiet: { on: true, from: "22:00", to: "07:00" }, zone })]);
  await setReminder(db, reader, { document: book.id, repeat: "once", date: "2026-07-14", time: "23:30", zone }, T(2026, 7, 13, 12, 0, zone));
  await fireReminders(log, T(2026, 7, 14, 23, 30, zone));
  assert.equal((await noticesOf(reader, "reminder")).length, 0);
  await fireReminders(log, T(2026, 7, 15, 6, 59, zone));
  assert.equal((await noticesOf(reader, "reminder")).length, 0);
  await fireReminders(log, T(2026, 7, 15, 7, 0, zone));
  assert.equal((await noticesOf(reader, "reminder")).length, 1);
  assert.equal(localOf(quietEnd(T(2026, 7, 14, 23, 30, zone), { from: "22:00", to: "07:00" }, zone), zone), "2026-07-15 07:00");
  assert.ok(inQuiet(T(2026, 7, 14, 23, 30, zone), { from: "22:00", to: "07:00" }, zone));
});

test("two schedulers at once send one reminder", async () => {
  const reader = `twice-${tag}`, book = await doc("Twice book", open);
  await want(reader, book.id);
  await setReminder(db, reader, { document: book.id, repeat: "once", date: "2026-08-01", time: "09:00", zone: "UTC" }, T(2026, 7, 30));
  const now = T(2026, 8, 1, 9, 5);
  await Promise.all([fireReminders(log, now), fireReminders(log, now)]);
  assert.equal((await noticesOf(reader, "reminder")).length, 1);
});

test("a reminder for a finished book is cancelled and sends nothing", async () => {
  const reader = `done-${tag}`, book = await doc("Finished book", open);
  await want(reader, book.id);
  await setReminder(db, reader, { document: book.id, repeat: "once", date: "2026-09-01", time: "10:00", zone: "UTC" }, T(2026, 8, 30));
  await q(`INSERT INTO reading_marks (user_id, document_id, mark) VALUES ($1, $2, 'finished') ON CONFLICT (user_id, document_id) DO UPDATE SET mark = 'finished'`, [reader, book.id]);
  await fireReminders(log, T(2026, 9, 1, 10, 0));
  assert.equal((await noticesOf(reader, "reminder")).length, 0);
  assert.equal((await q(`SELECT status FROM reminders WHERE user_id = $1`, [reader]))[0].status, "cancelled");
});

test("a reminder needs a book the reader may open and wants or reads", async () => {
  const reader = `need-${tag}`, hidden = await doc("Hidden book", closed), other = await doc("Unmarked book", open);
  await assert.rejects(remindable(db, reader, hidden.id), (e: NoticeError) => e.statusCode === 404);
  await assert.rejects(remindable(db, reader, other.id), (e: NoticeError) => e.statusCode === 409);
  await assert.rejects(setReminder(db, reader, { document: other.id, repeat: "daily", time: "08:00", zone: "UTC" }), (e: NoticeError) => e.statusCode === 409);
});

test("one reader can not see another reader's notices, or set reminders on a book they may not open", async () => {
  const secret = await doc("Private title", closed);
  await addNotice(db, { user: ann, kind: "disk", key: `private-a:${tag}`, facts: { free_gb: 3 } });
  await addNotice(db, { user: ben, kind: "disk", key: `private-b:${tag}`, facts: { free_gb: 4 } });
  assert.deepEqual((await listNotices(db, ben)).items.map((i) => i.body), ["About 4 GB is free. Bookhound needs room for new documents and their indexes. Free some space or move the library."]);
  assert.equal((await listNotices(db, ann)).items.filter((i) => i.body.includes("About 4 GB")).length, 0);
  await assert.rejects(setReminder(db, ben, { document: secret.id, repeat: "daily", time: "08:00", zone: "UTC" }), (e: NoticeError) => e.statusCode === 404);
  await q(`DELETE FROM notices WHERE dedupe_key IN ($1, $2)`, [`private-a:${tag}`, `private-b:${tag}`]);
});

test("a title is hidden once the reader may no longer open the book, and the log never has titles", async () => {
  const title = `Withdrawn ${tag}`, book = await doc(title, closed);
  await addNotice(db, { user: ann, kind: "reminder", key: `withdraw:${tag}`, document: book.id, facts: { reminder: 0, due: new Date().toISOString(), zone: "UTC", late_minutes: 0 } });
  assert.ok((await listNotices(db, ann)).items.some((i) => i.title === `Time to read: ${title}`), "the title is shown while the book is open");
  await q(`UPDATE collections SET members = $2 WHERE name = $1`, [closed, [ben]]);
  try {
    const shown = (await listNotices(db, ann)).items.map((i) => `${i.title} ${i.body} ${i.href ?? ""}`).join(" ");
    assert.equal(shown.includes(title), false);
    assert.equal(shown.includes(String(book.id)), false);
  } finally {
    await q(`UPDATE collections SET members = $2 WHERE name = $1`, [closed, [ann]]);
  }
  assert.equal(titleInLogs(title), false);
});

test("a single file gives one notice that becomes ready to search, with a link", async () => {
  const reader = `one-${tag}`, sha = createHash("sha256").update(`one ${tag}`).digest("hex"), b = batchOf({});
  await fileArrived(db, reader, b, "one.txt", sha);
  const before = await listNotices(db, reader);
  assert.equal(before.items[0].title, "Adding: one.txt");
  await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage) VALUES ($1, '/x', $2, '.txt', 1, 0, 'The Ready Book', 'added')`, [sha, open]);
  await q(`UPDATE documents SET stage = 'ready' WHERE sha256 = $1`, [sha]);
  const after = (await listNotices(db, reader)).items[0];
  assert.equal(after.title, `Ready to search: The Ready Book`);
  assert.match(after.href ?? "", /^\/doc\/\d+$/);
  assert.equal(after.unread, true);
});

test("each file of a drop has a notice of its own, and files of other kinds share one", async () => {
  const reader = `batch-${tag}`, batch = randomUUID();
  const sameBytes = createHash("sha256").update(`dup ${tag}`).digest("hex");
  const b = (n: number) => batchOf({ batch, n: String(n) });
  await fileArrived(db, reader, b(1), "first.txt", sameBytes);
  await fileArrived(db, reader, b(1), "first.txt", sameBytes); // sent again, which changes the same notice
  await fileArrived(db, reader, b(2), "copy.txt", sameBytes);
  await fileFailed(db, reader, b(3), "broken.pdf", "interrupted");
  await fileFailed(db, reader, b(4), "one.jpg", "unsupported");
  await fileFailed(db, reader, b(5), "two.jpg", "unsupported");
  await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage) VALUES ($1, '/y', $2, '.txt', 1, 0, 'Dup Book', 'added')`, [sameBytes, open]);
  await q(`UPDATE documents SET stage = 'ready' WHERE sha256 = $1`, [sameBytes]);
  const { items } = await listNotices(db, reader);
  assert.deepEqual(items.map((i) => i.title).sort(), ["2 files could not be added", "Already in your library: copy.txt", "Could not be added: broken.pdf", "Ready to search: Dup Book"]);
  assert.deepEqual(items.filter((i) => i.problem).length, 2);
  assert.match(items.find((i) => i.title.startsWith("2 files"))!.body, /not supported/);
});

test("a copy the reader may not open is failed, never reported as already in the library", async () => {
  const reader = ben, sha = createHash("sha256").update(`private ${tag}`).digest("hex");
  await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage) VALUES ($1, '/z', $2, '.txt', 1, 0, 'Private copy', 'ready')`, [sha, closed]);
  await fileArrived(db, reader, batchOf({}), "same.txt", sha);
  const [item] = (await listNotices(db, reader)).items;
  assert.equal(item.title, "Could not be added: same.txt");
  assert.match(item.body, /could not be added/);
  assert.equal(item.body.includes("Private copy"), false);
});

test("a file that never arrives in the library is reported after a day", async () => {
  const reader = `stop-${tag}`;
  await fileArrived(db, reader, batchOf({}), "lost.txt", createHash("sha256").update(`stop ${tag}`).digest("hex"));
  await sweepUploads(Date.now() + UPLOAD_LOST_AFTER - 60_000);
  assert.equal((await listNotices(db, reader)).items[0].title, "Adding: lost.txt");
  await sweepUploads(Date.now() + UPLOAD_LOST_AFTER + 60_000);
  assert.equal((await listNotices(db, reader)).items[0].title, "Could not be added: lost.txt");
});

test("a second send of the same event changes nothing", async () => {
  const reader = `again-${tag}`;
  const first = await addNotice(db, { user: reader, kind: "disk", key: `disk:${tag}`, facts: { free_gb: 2 } });
  const second = await addNotice(db, { user: reader, kind: "disk", key: `disk:${tag}`, facts: { free_gb: 2 } });
  assert.ok(typeof first === "number");
  assert.equal(second, null);
  assert.equal((await noticesOf(reader, "disk")).length, 1);
});

test("the message that processing has stopped is read once work goes on again, and only that message", async () => {
  const owner = `stall-${tag}`, fakeDisk = async () => ({ bavail: 500_000_000, bsize: 4096, blocks: 1_000_000_000 });
  await q(`UPDATE documents SET stage = 'ready' WHERE stage IN ('added','identified','extracted')`);
  await q(`DELETE FROM app_state WHERE key LIKE 'notify.%'`);
  const d = await doc("Waiting", open, "added"), t0 = Date.now();
  const state = async () => (await q(`SELECT read_at IS NOT NULL AS read FROM notices WHERE user_id = $1 AND kind = 'stalled' ORDER BY id`, [owner])).map((n) => n.read);
  const later = t0 + STALL_AFTER + 60_000;
  await pipelinePass(owner, log, "/nowhere", later, fakeDisk as any);
  assert.deepEqual(await state(), [false]);
  await addNotice(db, { user: owner, kind: "disk", key: `disk:${tag}`, facts: { free_gb: 5 } });
  await pipelinePass(owner, log, "/nowhere", later + 30_000, fakeDisk as any);
  assert.deepEqual(await state(), [false], "still stopped, so it stays unread and is sent once");
  await q(`UPDATE documents SET updated_at = $2 WHERE id = $1`, [d.id, new Date(later + 60_000)]);
  await pipelinePass(owner, log, "/nowhere", later + 90_000, fakeDisk as any);
  assert.deepEqual(await state(), [true]);
  await addNotice(db, { user: owner, kind: "stalled", key: `stalled:old-${tag}`, facts: { waiting: 1, reason: "idle" } });
  await pipelinePass(owner, log, "/nowhere", later + 120_000, fakeDisk as any);
  assert.deepEqual(await state(), [true, true], "one that was left behind is read as well");
  assert.equal((await q(`SELECT 1 FROM notices WHERE user_id = $1 AND kind = 'disk' AND read_at IS NULL`, [owner])).length, 1);
  await q(`DELETE FROM documents WHERE id = $1`, [d.id]);
});

// ---- Books

const shelf = async (name: string, members: string[]) => { await q(`INSERT INTO collections (name, members) VALUES ($1, $2) ON CONFLICT (name) DO UPDATE SET members = excluded.members`, [name, members]); return name; };
const addedOf = (user: string) => q(`SELECT id, document_id, facts, read_at, dismissed_at FROM notices WHERE user_id = $1 AND kind = 'added' ORDER BY id`, [user]);
const addedShown = async (user: string) => (await listNotices(db, user)).items.filter((i) => i.kind === "added");
const told = (user: string, id: number) => addedOf(user).then((rows) => rows.filter((n) => Number(n.document_id) === Number(id)).length);
const clearBacklog = () => q(`UPDATE documents SET announced = true WHERE announced = false`);

test("a book that becomes ready is told once to each reader who may open it", async () => {
  const coll = await shelf(`added-a-${tag}`, [ann, ben]), cy = `cy-${tag}`;
  await clearBacklog();
  const book = await doc(`Alpha ${tag}`, coll);
  await announceBooks(log, [ann, ben, cy]);
  await announceBooks(log, [ann, ben, cy]); // a second scheduler, or a retry after a restart
  assert.equal((await addedOf(ann)).length, 1);
  assert.equal((await addedOf(ben)).length, 1);
  assert.equal((await addedOf(cy)).length, 0, "a reader who may not open the book hears nothing");
  const [shown] = await addedShown(ann);
  assert.equal(shown.title, `Ready to search: Alpha ${tag}`);
  assert.equal(shown.href, `/doc/${book.id}`);
  assert.equal((await q(`SELECT announced FROM documents WHERE id = $1`, [book.id]))[0].announced, true);
  assert.equal(titleInLogs(`Alpha ${tag}`), false);
});

test("the uploader hears from the upload notice, and gets no second notice for the same book", async () => {
  const up = `up-${tag}`, other = `oth-${tag}`, coll = await shelf(`added-u-${tag}`, [up, other]);
  await clearBacklog();
  const sha = createHash("sha256").update(`mine ${tag}`).digest("hex");
  await fileArrived(db, up, batchOf({}), "mine.txt", sha);
  await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage) VALUES ($1, '/x', $2, '.txt', 1, 0, 'Mine', 'added')`, [sha, coll]);
  await q(`UPDATE documents SET stage = 'ready' WHERE sha256 = $1`, [sha]);
  await announceBooks(log, [up, other]);
  assert.equal((await addedOf(up)).length, 0);
  assert.equal((await addedOf(other)).length, 1);
});

test("a book that was ready before the feature gives no notice, even when it is read again later", async () => {
  const coll = await shelf(`added-old-${tag}`, [ann]);
  await clearBacklog();
  const old = await doc(`Old ${tag}`, coll);
  await q(`UPDATE documents SET announced = NULL WHERE id = $1`, [old.id]); // as it was before this rule existed
  const sql = readFileSync(join(import.meta.dirname, "../../db/schema.sql"), "utf8");
  await db.query(sql); // applying the schema marks every ready book as told
  await q(`UPDATE documents SET stage = 'identified' WHERE id = $1`, [old.id]);
  await q(`UPDATE documents SET stage = 'ready' WHERE id = $1`, [old.id]);
  await announceBooks(log, [ann]);
  assert.equal(await told(ann, old.id), 0);
});

test("a book read again after an update is not announced a second time", async () => {
  const coll = await shelf(`added-r-${tag}`, [ann]);
  await clearBacklog();
  const book = await doc(`Again ${tag}`, coll);
  await announceBooks(log, [ann]);
  await q(`UPDATE documents SET stage = 'identified' WHERE id = $1`, [book.id]);
  await q(`UPDATE documents SET stage = 'ready' WHERE id = $1`, [book.id]);
  await announceBooks(log, [ann]);
  assert.equal(await told(ann, book.id), 1);
});

test("a transaction that does not commit leaves the book to be told next time, exactly once", async () => {
  const reader = `crash-${tag}`, coll = await shelf(`added-c-${tag}`, [reader]);
  await clearBacklog();
  const book = await doc(`Crash ${tag}`, coll);
  const c = await db.connect();
  try {
    await c.query("BEGIN");
    await announceBook(c, book.id, [reader]);
    await c.query("ROLLBACK"); // the process stopped before the commit
  } finally { c.release(); }
  assert.equal((await addedOf(reader)).length, 0);
  await announceBooks(log, [reader]);
  await announceBooks(log, [reader]);
  assert.equal((await addedOf(reader)).length, 1);
});

test("two schedulers at once tell a reader once", async () => {
  const reader = `two-${tag}`, coll = await shelf(`added-2-${tag}`, [reader]);
  await clearBacklog();
  await doc(`Twice ${tag}`, coll);
  await Promise.all([announceBooks(log, [reader]), announceBooks(log, [reader])]);
  assert.equal((await addedOf(reader)).length, 1);
});

test("books that arrive together are one notice each, however many, and leave room for other messages", async () => {
  const reader = `many-${tag}`, coll = await shelf(`added-m-${tag}`, [reader]), n = CAP_PER_HOUR + 5;
  await clearBacklog();
  for (let i = 1; i <= n; i++) await doc(`Many ${i} ${tag}`, coll);
  await announceBooks(log, [reader]);
  const shown = await addedShown(reader);
  assert.equal(shown.length, n);
  assert.equal(new Set(shown.map((i) => i.title)).size, n);
  assert.ok(shown.every((i) => i.title.startsWith("Ready to search: Many ") && i.href?.startsWith("/doc/")));
  assert.equal(typeof (await addNotice(db, { user: reader, kind: "reminder", key: `room:${tag}`, cap: CAP_PER_HOUR })), "number", "books do not use up the hour");
});

test("a book with something missing says so, for as long as it is so", async () => {
  const reader = `gap-${tag}`, coll = await shelf(`added-g-${tag}`, [reader]);
  await clearBacklog();
  const book = await doc(`Gappy ${tag}`, coll);
  await q(`UPDATE documents SET faults = ARRAY['no passage']::text[] WHERE id = $1`, [book.id]);
  await announceBooks(log, [reader]);
  assert.match((await addedShown(reader))[0].body, /something is missing/);
  await q(`UPDATE documents SET faults = '{}' WHERE id = $1`, [book.id]);
  assert.equal((await addedShown(reader))[0].body, "");
});

test("each failed book is one notice for the owner, again only when it fails again, and old failures are not news", async () => {
  const owner = `own-${tag}`, up = `ownup-${tag}`, coll = await shelf(`added-x-${tag}`, []);
  await q(`UPDATE documents SET updated_at = now() - interval '3 days' WHERE stage = 'failed'`);
  const fail = (id: number, ago = 0) => q(`UPDATE documents SET stage = 'failed', failed_stage = 'extract', updated_at = now() - make_interval(secs => $2) WHERE id = $1`, [id, ago]);
  const [a, b, old] = [await doc(`Bad A ${tag}`, coll), await doc(`Bad B ${tag}`, coll), await doc(`Bad old ${tag}`, coll)];
  await fail(a.id, 60); await fail(b.id, 60); await fail(old.id, 3 * 86_400);
  await announceFailures(log, owner);
  await announceFailures(log, owner);
  const shown = await addedShown(owner);
  assert.deepEqual(shown.map((i) => i.title).sort(), [`Could not be added: Bad A ${tag}`, `Could not be added: Bad B ${tag}`]);
  assert.ok(shown.every((i) => i.problem && /could not read its text/.test(i.body)));
  await fail(a.id);
  await announceFailures(log, owner);
  assert.equal(await told(owner, a.id), 2);
  // The owner who uploaded the file has the notice of the upload, which says it.
  await fileArrived(db, up, batchOf({}), "mine.pdf", b.sha256);
  await q(`UPDATE upload_files SET document_id = $1 WHERE sha256 = $2`, [b.id, b.sha256]);
  await announceFailures(log, up);
  assert.equal(await told(up, b.id), 0);
  await q(`DELETE FROM documents WHERE id = ANY($1)`, [[a.id, b.id, old.id]]);
});

test("a notice that several books shared becomes one for each, once, and a removed book gets none", async () => {
  const reader = `split-${tag}`, coll = await shelf(`added-s-${tag}`, [reader]);
  await clearBacklog();
  const books = [await doc(`Split 1 ${tag}`, coll), await doc(`Split 2 ${tag}`, coll), await doc(`Split 3 ${tag}`, coll)];
  await addNotice(db, { user: reader, kind: "added", key: `added:${books[0].id}`, facts: { docs: books.map((b) => Number(b.id)).reverse(), faults: [], last: new Date().toISOString() } });
  await q(`DELETE FROM documents WHERE id = $1`, [books[2].id]);
  await splitShared(db);
  await splitShared(db);
  assert.deepEqual((await addedShown(reader)).map((i) => i.title).sort(), [`Ready to search: Split 1 ${tag}`, `Ready to search: Split 2 ${tag}`]);
});

test("a withdrawn book leaves no name", async () => {
  const reader = `wd-${tag}`, coll = await shelf(`added-w-${tag}`, [reader, ben]), gone = `Vanished ${tag}`;
  await clearBacklog();
  const hidden = await doc(gone, coll);
  await announceBooks(log, [reader]);
  await q(`UPDATE collections SET members = $2 WHERE name = $1`, [coll, [ben]]);
  const [i] = await addedShown(reader);
  assert.equal(`${i.title} ${i.body} ${i.href ?? ""}`, "A book is ready to search It is no longer open to you. ");
  assert.equal(JSON.stringify(i).includes(`/doc/${hidden.id}`), false);
  assert.equal(titleInLogs(gone), false);
});

test("the log names what happened, never a title", async () => {
  const entries = logs.map((x) => JSON.stringify(x));
  assert.ok(entries.every((e) => !/Bulk \d|Withdrawn|Private/.test(e)));
});
