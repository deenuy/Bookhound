// Notifications against a real Postgres: uploads and the pipeline, reminders across daylight saving, quiet hours,
// two schedulers at once, permissions, and what is written to the log. Run by `make test` on the test database.
import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { after, before, test } from "node:test";
import pg from "pg";
import { instantOf, wallAt, nextOccurrence, inQuiet, quietEnd, knownZone } from "../src/clock.ts";
import { addNotice, announceBook, batchOf, CAP_PER_HOUR, dismiss, fileArrived, fileFailed, FOLD_GAP_MINUTES, listNotices, markRead, NoticeError, remindable, sealBatch, setReminder } from "../src/notify.ts";
import { announceBooks, fireReminders, pipelinePass, sweepUploads, IMPORT_MIN, STALL_AFTER, UPLOAD_STOP_AFTER } from "../src/notify-jobs.ts";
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
  assert.equal(before.items[0].title, "Adding a file");
  await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage) VALUES ($1, '/x', $2, '.txt', 1, 0, 'The Ready Book', 'added')`, [sha, open]);
  await q(`UPDATE documents SET stage = 'ready' WHERE sha256 = $1`, [sha]);
  const after = (await listNotices(db, reader)).items[0];
  assert.equal(after.title, `Ready to search: The Ready Book`);
  assert.match(after.href ?? "", /^\/doc\/\d+$/);
  assert.equal(after.unread, true);
});

test("a batch with a duplicate and a failure is one notice that updates in place", async () => {
  const reader = `batch-${tag}`, batch = randomUUID(), of = 3;
  const sameBytes = createHash("sha256").update(`dup ${tag}`).digest("hex");
  const b = (n: number) => batchOf({ batch, n: String(n), of: String(of) });
  await fileArrived(db, reader, b(1), "first.txt", sameBytes);
  await fileArrived(db, reader, b(2), "copy.txt", sameBytes);
  await fileFailed(db, reader, b(3), "broken.pdf", "identify");
  await sealBatch(db, reader, batch);
  await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage) VALUES ($1, '/y', $2, '.txt', 1, 0, 'Dup Book', 'added')`, [sameBytes, open]);
  await q(`UPDATE documents SET stage = 'ready' WHERE sha256 = $1`, [sameBytes]);
  const [item] = (await listNotices(db, reader)).items;
  assert.equal(item.title, "3 files added, with problems");
  assert.match(item.body, /1 ready, 1 already in your library, 1 failed/);
  assert.equal(item.files.find((f) => f.name === "broken.pdf")?.failed, true);
  assert.equal(item.unread, true, "finished batches are news again");
  assert.equal((await q(`SELECT count(*)::int AS n FROM notices WHERE user_id = $1 AND kind = 'upload'`, [reader]))[0].n, 1);
});

test("a copy the reader may not open is failed, never reported as already in the library", async () => {
  const reader = ben, sha = createHash("sha256").update(`private ${tag}`).digest("hex");
  await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage) VALUES ($1, '/z', $2, '.txt', 1, 0, 'Private copy', 'ready')`, [sha, closed]);
  await fileArrived(db, reader, batchOf({}), "same.txt", sha);
  const [item] = (await listNotices(db, reader)).items;
  assert.equal(item.title, "Could not add the file");
  assert.match(item.body, /could not be added/);
  assert.equal(item.body.includes("Private copy"), false);
});

test("a batch that stops midway says how many arrived, and a file that never arrives is reported after a day", async () => {
  const reader = `stop-${tag}`, batch = randomUUID(), of = 5;
  for (let n = 1; n <= 3; n++) await fileArrived(db, reader, batchOf({ batch, n: String(n), of: String(of) }), `part-${n}.txt`, createHash("sha256").update(`stop ${tag} ${n}`).digest("hex"));
  // The browser closed. Nothing is sealed, so the batch is quiet for a while, then marked stopped.
  await sweepUploads(log, Date.now() + UPLOAD_STOP_AFTER + 60_000);
  const [stopped] = (await listNotices(db, reader)).items;
  assert.equal(stopped.title, "Upload stopped");
  assert.match(stopped.body, /3 of 5 files arrived/);
  // The three files are in the library's folder, so they are processed when the next scan finds them. A day later, any still not taken in is reported.
  await sweepUploads(log, Date.now() + 25 * 3600_000);
  const files = (await listNotices(db, reader)).items[0].files;
  assert.equal(files.filter((f) => f.failed).length, 3);
});

test("a second send of the same event changes nothing", async () => {
  const reader = `again-${tag}`;
  const first = await addNotice(db, { user: reader, kind: "disk", key: `disk:${tag}`, facts: { free_gb: 2 } });
  const second = await addNotice(db, { user: reader, kind: "disk", key: `disk:${tag}`, facts: { free_gb: 2 } });
  assert.ok(typeof first === "number");
  assert.equal(second, null);
  assert.equal((await noticesOf(reader, "disk")).length, 1);
});

test("500 books in the background make one import message, not hundreds", async () => {
  const owner = `owner-${tag}`;
  // Documents that an earlier test left waiting would keep the queue busy, so no import would ever end. This is the scratch test database, so they are marked ready first.
  await q(`UPDATE documents SET stage = 'ready' WHERE stage IN ('added','identified','extracted')`);
  const t0 = Date.now();
  await q(`INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, stage)
    SELECT md5(g::text) || md5((g * 7)::text), '/bulk/' || g, $1, '.pdf', 1, 0, 'Bulk ' || g, 'added' FROM generate_series(1, 500) g`, [open]);
  const fakeDisk = async () => ({ bavail: 500_000_000, bsize: 4096, blocks: 1_000_000_000 });
  await pipelinePass(owner, log, "/nowhere", t0, fakeDisk as any);
  await q(`UPDATE documents SET stage = CASE WHEN id % 100 = 0 THEN 'failed' ELSE 'ready' END WHERE title LIKE 'Bulk %' AND stage = 'added'`);
  await pipelinePass(owner, log, "/nowhere", Date.now(), fakeDisk as any);
  const all = await q(`SELECT kind FROM notices WHERE user_id = $1`, [owner]);
  assert.ok(all.length <= 2, `sent ${all.length} notices for one import`);
  const [imp] = await noticesOf(owner, "import");
  assert.equal(imp.facts.total, 500);
  assert.ok(imp.facts.total >= IMPORT_MIN);
  assert.equal(imp.facts.incomplete, 0);
  await q(`DELETE FROM documents WHERE title LIKE 'Bulk %'`);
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

test("an import says how many books are ready with something missing", () => {
  const notice = (facts: object) => describe({ id: 1, kind: "import", facts, document_id: null, sealed: false } as any, { zone: "UTC" } as any).body;
  assert.match(notice({ total: 30, ready: 30, failed: 0, incomplete: 2 }), /2 documents can be searched but something is missing\. Open the Add page/);
  assert.doesNotMatch(notice({ total: 30, ready: 30, failed: 0, incomplete: 0 }), /missing|Open the Add page/);
});

// ---- Books that are ready

const MIN = 60_000;
const shelf = async (name: string, members: string[]) => { await q(`INSERT INTO collections (name, members) VALUES ($1, $2) ON CONFLICT (name) DO UPDATE SET members = excluded.members`, [name, members]); return name; };
const addedOf = (user: string) => q(`SELECT id, facts, read_at, dismissed_at FROM notices WHERE user_id = $1 AND kind = 'added' ORDER BY id`, [user]);
const addedShown = async (user: string) => (await listNotices(db, user)).items.filter((i) => i.kind === "added");
const told = (user: string, id: number) => addedOf(user).then((rows) => rows.filter((n) => n.facts.docs.includes(id)).length);
const clearBacklog = () => q(`UPDATE documents SET announced = true WHERE announced = false`);

test("a book that becomes ready is told once to each reader who may open it", async () => {
  const coll = await shelf(`added-a-${tag}`, [ann, ben]), cy = `cy-${tag}`;
  await clearBacklog();
  const book = await doc(`Alpha ${tag}`, coll);
  const now = Date.now();
  await announceBooks(log, [ann, ben, cy], now);
  await announceBooks(log, [ann, ben, cy], now); // a second scheduler, or a retry after a restart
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
    await announceBook(c, { id: book.id, faults: [] }, [reader]);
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

test("books that arrive close together fold into one entry that updates; a later book is its own entry", async () => {
  const fo = `fold-${tag}`, coll = await shelf(`added-f-${tag}`, [fo]);
  await clearBacklog();
  const t0 = Date.now();
  const titles: string[] = [];
  for (let i = 1; i <= 12; i++) {
    titles.push(`Fold ${i} ${tag}`);
    await doc(titles[i - 1], coll);
    await announceBooks(log, [fo], t0 + i * MIN); // one minute apart
  }
  let entries = await addedOf(fo);
  assert.equal(entries.length, 1, "twelve books in a row make one entry");
  assert.equal(entries[0].facts.docs.length, 12);
  let [shown] = await addedShown(fo);
  assert.equal(shown.title, "12 books were added");
  assert.ok(shown.body.includes(titles[11]) && shown.body.includes(titles[10]) && shown.body.includes(titles[9]), "the newest three are named");
  assert.ok(shown.body.endsWith("and 9 more."));
  assert.equal(shown.href, "/library?sort=newest");
  await markRead(db, fo, null);
  await doc(`Thirteen ${tag}`, coll);
  await announceBooks(log, [fo], t0 + 13 * MIN);
  assert.equal((await addedShown(fo))[0].unread, true, "a book that joins is news again");
  // A gap longer than the fold gap starts a new entry. The first entry stays open, so only the gap separates them.
  await doc(`Later ${tag}`, coll);
  await announceBooks(log, [fo], t0 + (13 + FOLD_GAP_MINUTES + 1) * MIN);
  entries = await addedOf(fo);
  assert.equal(entries.length, 2);
  await doc(`Next ${tag}`, coll);
  await announceBooks(log, [fo], t0 + (13 + FOLD_GAP_MINUTES + 2) * MIN);
  assert.equal((await addedOf(fo)).length, 2, "a book soon after joins the newer entry");
  // A dismissed entry is never joined: the next book goes to the open one if it is near enough, or starts a new one.
  await dismiss(db, fo, [entries[1].id]);
  await doc(`Last ${tag}`, coll);
  await announceBooks(log, [fo], t0 + (13 + FOLD_GAP_MINUTES + 3) * MIN);
  entries = await addedOf(fo);
  assert.equal(entries.length, 3, "the first entry is more than the gap away, so this one is new");
  assert.equal(entries[1].facts.docs.length, 2, "the dismissed entry was not joined");
  assert.equal(entries[2].facts.docs.length, 1);
});

test("the hourly cap holds back a new entry, and the book is logged as skipped, not sent", async () => {
  const reader = `cap-${tag}`, coll = await shelf(`added-cap-${tag}`, [reader]);
  await clearBacklog();
  for (let i = 0; i < CAP_PER_HOUR; i++) await addNotice(db, { user: reader, kind: "disk", key: `cap:${tag}:${i}`, facts: { free_gb: 1 } });
  const book = await doc(`Capped ${tag}`, coll);
  await announceBooks(log, [reader]);
  assert.equal((await addedOf(reader)).length, 0);
  assert.equal(await told(reader, book.id), 0);
  assert.equal((await q(`SELECT announced FROM documents WHERE id = $1`, [book.id]))[0].announced, true, "held back once, not retried every tick");
  assert.ok(logs.some((l) => (l as { event?: string; outcome?: string }).event === "notification.skipped" && (l as { outcome?: string }).outcome === "capped"));
});

test("a book with something missing is told so, and a failed book is never announced", async () => {
  const reader = `gap-${tag}`, coll = await shelf(`added-g-${tag}`, [reader]);
  await clearBacklog();
  const book = await doc(`Gappy ${tag}`, coll);
  await q(`UPDATE documents SET faults = ARRAY['no passage']::text[] WHERE id = $1`, [book.id]);
  await announceBooks(log, [reader]);
  const [shown] = await addedShown(reader);
  assert.equal(shown.body, "This book can be searched but something is missing.");
  await doc(`Broken ${tag}`, coll, "failed");
  await announceBooks(log, [reader]);
  assert.equal((await addedOf(reader)).length, 1);
});

test("a withdrawn book leaves no name and no count in a folded entry", async () => {
  const reader = `wd-${tag}`, coll = await shelf(`added-w-${tag}`, [reader, ben]), other = await shelf(`added-w2-${tag}`, [reader, ben]);
  await clearBacklog();
  const t0 = Date.now(), gone = `Vanished ${tag}`;
  await doc(`Kept ${tag}`, coll);
  await announceBooks(log, [reader], t0);
  const hidden = await doc(gone, other);
  await announceBooks(log, [reader], t0 + MIN);
  await q(`UPDATE collections SET members = $2 WHERE name = $1`, [other, [ben]]);
  try {
    const text = (await addedShown(reader)).map((i) => `${i.title} ${i.body} ${i.href ?? ""}`).join(" ");
    assert.equal(text.includes(gone), false);
    assert.equal(text.includes(String(hidden.id)), false);
    assert.match(text, /^1 book was added/);
    assert.ok(text.includes(`Kept ${tag}`));
  } finally {
    await q(`UPDATE collections SET members = $2 WHERE name = $1`, [other, [reader, ben]]);
  }
  assert.equal(titleInLogs(gone), false);
});

test("the import message wins for the owner, and the owner's entries of that import are set aside; readers keep theirs", async () => {
  const owner = `own-${tag}`, reader = `rdr-${tag}`, coll = await shelf(`added-i-${tag}`, [owner, reader]);
  const fakeDisk = async () => ({ bavail: 500_000_000, bsize: 4096, blocks: 1_000_000_000 });
  await clearBacklog();
  await q(`UPDATE documents SET stage = 'ready' WHERE stage IN ('added','identified','extracted')`);
  await q(`DELETE FROM app_state WHERE key LIKE 'notify.%'`);
  await q(`UPDATE documents SET announced = true WHERE announced = false`);
  const t0 = Date.now();
  await doc(`Queued ${tag}`, coll, "added");
  await pipelinePass(owner, log, "/nowhere", t0, fakeDisk as any); // the queue is busy, so the import starts
  for (let i = 1; i <= IMPORT_MIN + 2; i++) {
    await doc(`Import ${i} ${tag}`, coll, "ready");
    await announceBooks(log, [owner, reader], t0 + i * MIN);
  }
  assert.equal((await addedOf(owner)).filter((n) => !n.dismissed_at).length, 1, "the owner has one entry while the import runs");
  await q(`UPDATE documents SET stage = 'ready' WHERE title = $1`, [`Queued ${tag}`]);
  await announceBooks(log, [owner, reader], t0 + 30 * MIN);
  await pipelinePass(owner, log, "/nowhere", t0 + 31 * MIN, fakeDisk as any);
  const ownerEntries = await addedOf(owner);
  assert.ok(ownerEntries.every((n) => n.dismissed_at !== null), "the owner's entries of the import are set aside");
  const [imp] = await q(`SELECT kind FROM notices WHERE user_id = $1 AND kind = 'import'`, [owner]);
  assert.ok(imp, "the owner gets the import message");
  assert.equal((await addedOf(reader)).filter((n) => !n.dismissed_at).length, 1, "a reader who is not the owner keeps the entry");
});

test("the log names what happened, never a title", async () => {
  const entries = logs.map((x) => JSON.stringify(x));
  assert.ok(entries.every((e) => !/Bulk \d|Withdrawn|Private/.test(e)));
});
