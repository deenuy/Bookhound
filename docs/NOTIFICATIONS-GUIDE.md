# Notifications guide

This guide explains how Bookhound tells a reader what has happened and what is due: a bell at the top right of every page, a banner under it when something new arrives, a Notifications page with the full list, settings in the profile menu, reminders to read, and an optional daily digest. It is written for a developer who will change it and for someone reviewing the design.

## How it works

```
  ai worker (Python)                 api (Fastify, always on)              browser
  ------------------                 ------------------------              -------
  documents change stage
    -> trigger upload_outcome() ---> notices, upload_files rows
    -> trigger documents_ready_mark  marks a book ready and not yet announced
  upload PUT (api, add.ts) -------> fileArrived / fileFailed
                                    scheduler, every 30 s:
                                      sweepUploads   stopped or never picked up
                                      fireReminders  claim due rows, SKIP LOCKED
                                      sendDigests    once per local day
                                      announceBooks  each ready book, once, folded
                                      pipelinePass   import, stall, pause, failures, disk
                                      retain         delete old rows
                                            |
                                      Postgres: notices, upload_files,
                                      reminders, notification_prefs
                                            |
                 GET /api/notices ------- reads -----> bell count, list
                 GET /api/notices/live -- SSE --------> "changed" event, reload
```

Three rules hold everywhere:

1. **Codes in the database, words on read.** A notice keeps a kind, counts, reason codes and a document id. The text is written by `api/src/notify-text.ts` each time it is read, so a title is never copied into a notice.
2. **Permission is checked in SQL, at read time.** Titles are joined through the same `VISIBLE` condition as the library (`api/src/db.ts`). A book that is withdrawn, or moved to a collection the reader cannot see, shows generic text and no link, straight away, including in old notices.
3. **Notifications never break the work that caused them.** The upload trigger is wrapped in an exception handler, the upload route records outcomes in a `try` that swallows errors, and the scheduler logs and carries on.

### Where the code lives

| File | Role |
| --- | --- |
| `db/schema.sql` (end of file) | Four tables, two `upload_*` functions, the trigger on `documents`, and the `announced` mark on books |
| `api/src/notify.ts` | Routes, `addNotice`, reminder rules, permissions, `announceBook` (the fold) |
| `api/src/notify-jobs.ts` | Scheduler, thresholds, reminder firing, `announceBooks`, pipeline checks, retention |
| `api/src/notify-text.ts` | Words for each kind, reason codes, upload summaries |
| `api/src/clock.ts` | Time zones, daylight saving, quiet hours, next occurrence |
| `api/src/add.ts` | Upload route: hashes each file and records arrivals and failures |
| `ai/bookhound/ingestion/ingest.py`, `duplicates.py` | Tell the upload trail when a copy is a duplicate |
| `web/notices.ts`, `web/components/Bell.tsx`, `web/components/NoticesPage.tsx`, `web/components/ReminderControl.tsx` | Interface and live updates |

## Kinds, and when each is sent

| Kind | Sent when | Who gets it | Key (never sent twice) |
| --- | --- | --- | --- |
| `upload` | A file in a drop is ready, already in the library, or failed. One notice per drop, updated in place. | The uploader | `upload:<batch>` |
| `reminder` | A reminder is due and it is not quiet hours | The reader who set it | `reminder:<id>:<due time>` |
| `digest` | Once per local day at the chosen time, only when something waits. Off by default. | Each reader | `digest:<day>` |
| `import` | The queue empties after at least 20 documents were added in this session | The owner | `import:<session>` |
| `stalled` | Documents are waiting, processing is not paused, and nothing has moved for 15 minutes | The owner | `stalled:<start of stall>` |
| `paused` | Processing has been paused for 30 minutes | The owner | `paused:<start of pause>` |
| `failures` | At least 5 documents failed within one 30-minute bucket | The owner | `failures:<bucket>` |
| `disk` | Free space under 10 GB or under 5% of the disk | The owner | `disk:<day>` |
| `added` | A book is ready for the first time. Books that arrive close together share one entry. | Each reader who may open the book, except its uploader | `added:<first book>` for each entry, and `announced` on the book |

Upload notices are exempt from the hourly cap. Every other automatic kind, including a new `added` entry, counts against 40 notices per reader per hour. Joining an `added` entry never does. A notice that is over the cap is not stored, and the log records `notification.skipped` with the kind.

A drop with one file is a batch of one, and it is sealed as soon as it arrives. A larger drop is sealed only when the browser says it has sent the last file. A batch that stops after 15 minutes without activity is sealed and says how many files arrived. A file that never became a document is failed after 24 hours with the reason `not_picked_up`.

Reasons on a failed file come from `REASONS` in `notify-text.ts`: `unsupported`, `too_large`, `interrupted`, `write_failed`, `not_added`, `not_picked_up`, `removed`, `identify`, `extract`, `embed`, `other`. A copy of a book that is already in the library is reported as "already in your library" only when the reader can open that copy. Otherwise it is reported as `not_added`, so the reader is not told the hidden copy exists.

Pipeline notices go to the owner only. Reminders and the digest go to the reader who set them.

## Books that are ready

A book that reaches `ready` for the first time is announced to each reader who may open it, once. It is announced after the check at the end of ingestion, so a book that is ready but not complete is announced too, with the words the import message uses for it. A failed book is never announced.

How it works:

1. **The mark.** A trigger sets `documents.announced` to false in the same write that sets the stage to `ready`. So a crash can not lose the mark, and can not repeat it.
2. **The fan-out.** `announceBooks` in `notify-jobs.ts` runs every 30 seconds and takes up to 50 marked books, one at a time. For each book, in one transaction with its notices, it works out who may open it with the rule of `VISIBLE` for many readers at once, writes or folds each reader's entry, and then sets the book to announced. If the transaction fails, the book stays marked and is tried again on the next tick. A second scheduler waits on the row lock, so it can not send the same book twice.
3. **Why not the trigger.** The list of readers is `ALLOWED_USERS` and `DEV_USER`, not a table. SQL can not see every reader of an open collection, so the api does the fan-out. The pipeline only does the one column write, which can not fail.
4. **Books before the feature.** Applying the schema sets `announced` to true for every book that is already ready. A book that was ready before the feature was installed gives no notice, including when it is read again later.

**Folding.** A book joins the reader's newest open `added` entry when the last book that joined it came less than 30 minutes earlier (`FOLD_GAP_MINUTES`). Otherwise it starts a new entry. Joining makes the entry unread again and grows its count. A dismissed entry is never joined. So:

- a book on its own is its own entry, and says "Ready to search: <title>" and opens the book;
- a large import is one entry that updates, "12 books were added", naming the newest three with ", and 9 more", and opening the library sorted by newest;
- a new entry needs a quiet gap, so a reader gets at most two new entries in an hour, unless they dismiss them.

Counts and names are read on each request and only for books the reader may open now. A withdrawn book leaves no name and no count behind.

**Which message wins.**

- **An upload.** The uploader already has an upload notice that says the book is ready, so the book is not announced to them again. Every other reader who may open it is told.
- **A large import.** For the owner, the import message is the one summary. When it is written (20 or more documents in one session), the owner's `added` entries from that session are dismissed, so the owner sees the summary and not the running entries. Readers who are not the owner get no import message, so they keep their entries.
- **Failures, stalls, pauses and disk.** Unchanged. They describe the queue, not a book.

**Other rules.** A held-back entry (the hourly cap) is not stored, and the log says `notification.skipped` with `capped`. Quiet hours hold reminders only, as they do for every other kind today. The banner under the bell shows a new entry once. A book that joins an entry changes the bell count and does not show the banner again. The notification settings list "Books that are ready to search" for every reader, and it can be switched off.

## Reminders

- Repeat: once, every day, weekdays, or weekly on the same weekday.
- A reminder can be set only on a book in Want to read, or on one with a reading position that is not finished. The API refuses other books with 409, and a book that is not visible to the reader with 404.
- Time and zone: the zone is the one the reader chose on the Account page. Until a zone is stored, the browser's zone is used as a first guess (`zone_guess`), so the reader's choice is never overwritten by a later save. Reminders keep the zone they were set in. A time in the gap at the spring change moves forward; a time in the repeat at the autumn change uses the first occurrence. A daily reminder stays at the same wall-clock time across both changes.
- A reminder that was missed while the machine was asleep fires once, when the machine is back, and records how late it was (`late_minutes`). The missed times are not replayed.
- Quiet hours (22:00 to 07:00 by default) hold a reminder. It stays due and fires when quiet hours end. Other kinds are not pushed during quiet hours.
- A reminder on a book that is finished, withdrawn or no longer wanted is cancelled quietly.
- Snooze moves the reminder by 10, 60 or 1440 minutes. Dismissing a notice can be undone for one hour.
- Claiming is done with `SELECT ... FOR UPDATE SKIP LOCKED` in one transaction, so two schedulers never fire the same reminder twice. The key `reminder:<id>:<due>` also stops a repeat.

## The panel under the bell

- **One row for each notice:** a round picture of its kind (`KIND_ICONS` in `web/notices.ts`), the title, the text and its age. The exact time is in a tooltip. Kinds that ask a person to look (`PROBLEMS`) have the colour of a problem.
- **The blue dot** means unread. It is also a button that marks this one notice as read without opening it. The number on the bell is red.
- **Show only unread** is one choice for the panel and the Notifications page. It is kept in the browser (`bookhound.notices.unread`), not in the database.
- A new kind needs a line in `KIND_ICONS`. Without one it gets the bell.

## Browser messages

Bookhound asks for permission to show messages on the computer only when the reader presses "Allow messages on this computer". The page never asks on load. Messages are shown only while a Bookhound tab is open, and their text is generic: they never carry a title or a file name.

Honest limits:

- **Tab closed.** Nothing arrives. Delivery with the tab closed needs Web Push, which sends each message through Google (Chrome), Apple (Safari on iPhone) or Mozilla (Firefox). Bookhound does not do this, so that private reading stays private.
- **macOS.** Works in Chrome and Safari while Bookhound is open in any tab.
- **iPhone.** Works only if the page is installed to the home screen and the reader allows it; it is not tested here.
- **Electron desktop app.** Native notices are not built.
- **No email.** Not built.

## Runbook

Run these against the database named in `DATABASE_URL`. All of them are read-only.

```sql
-- Unread by reader
SELECT user_id, count(*) FROM notices
WHERE read_at IS NULL AND dismissed_at IS NULL GROUP BY user_id;

-- What was sent in the last day, by kind
SELECT kind, count(*) FROM notices
WHERE created_at > now() - interval '1 day' GROUP BY kind ORDER BY 2 DESC;

-- Reminders waiting to fire, soonest first
SELECT id, user_id, repeat, due_at, zone FROM reminders
WHERE status = 'active' ORDER BY due_at LIMIT 50;

-- Uploads that have not moved, to see what is stuck
SELECT notice_id, n, state, reason, updated_at FROM upload_files
WHERE state IN ('received','queued','processing') ORDER BY updated_at LIMIT 50;

-- Books ready but not yet told (should be near zero, and falls back to zero each tick)
SELECT count(*) FROM documents WHERE stage = 'ready' AND announced = false;

-- Cap pressure: automatic notices per reader this hour
SELECT user_id, kind, count(*) FROM notices
WHERE created_at > date_trunc('hour', now()) AND kind <> 'upload'
GROUP BY user_id, kind ORDER BY 3 DESC LIMIT 20;
```

Logs use the existing logger with the fields `event`, `kind`, `outcome` and `ms`, plus `code` on failures. Titles and file names are never logged. Look for these events:

- `notification.sent`, with `outcome` set when a notice was stored
- `notification.skipped`, with `outcome` of `capped` (hourly cap), `quiet` (held for quiet hours) or `empty` (digest with nothing to say)
- `notification.failed`, with `job` and `code`
- `notification.retained`, with the `notices` and `reminders` counts deleted

```bash
grep 'notification\.' <log file> | tail -50
```

## Troubleshooting

- **The bell does not update.** Open `/api/notices/live` in the browser. It should stay open and send `changed` events. If it closes straight away, the page is behind a proxy that buffers responses, so turn buffering off for that path. The page reloads its list when the connection comes back.
- **A reminder did not fire.** Check its `status` and `due_at` in the query above. A reminder that is due during quiet hours waits until they end. If `notification.skipped` shows `capped`, the reader has had 40 automatic notices this hour.
- **An upload stays "In the queue".** The worker decides when a file is read. Check that the `ai` worker is running and that the file is not held up by a large document. `not_picked_up` appears after 24 hours.
- **Pipeline notices never arrive.** They go to the owner only. Check that `ALLOWED_USERS` or `DEV_USER` names that reader.
- **The count is wrong after a change to a book.** Counts are read from the database on each request, so a refresh of the page should correct it.

## Limits and settings

| Setting | Value | Where |
| --- | --- | --- |
| Automatic notices per reader per hour | 40 (uploads exempt) | `CAP_PER_HOUR` in `notify.ts` |
| Scheduler tick | 30 seconds | `startNotifications` in `notify-jobs.ts` |
| Upload batch stops after idle | 15 minutes | `UPLOAD_STOP_AFTER` |
| File never picked up | 24 hours | `notify-jobs.ts` |
| Import notice | 20 documents in one session | `IMPORT_MIN` |
| Book entry fold | 30 minutes between books | `FOLD_GAP_MINUTES` in `notify.ts` |
| Books announced per tick | 50, every 30 seconds | `announceBooks` in `notify-jobs.ts` |
| Failure notice | 5 failures in 30 minutes | `FAILURES_MIN`, `FAILURE_WINDOW` |
| Stall and pause | 15 and 30 minutes | `STALL_AFTER`, `PAUSE_AFTER` |
| Disk | 10 GB or 5% free | `FREE_MIN_GB`, `FREE_MIN_SHARE` |
| Reminders | up to 366 days ahead | `notify.ts` |
| Undo a dismiss | 1 hour | `notify.ts` |
| Retention | Read or dismissed notices after 90 days, any notice after 180 days, finished reminders after 90 days | `retain` in `notify-jobs.ts` |

Changing a constant takes effect on the next api restart.

## Activity and recording

Deleting Activity (`DELETE /activity` in `api/src/activity.ts`), or turning recording off, does not delete notices or reminders. A notice is a message the reader asked for, or one about the library, and a reminder is a request the reader made. If the owner wants deletion to clear them too, the change belongs in that route: delete the reader's `reminder` notices and their `reminders` rows in the same transaction. This is an open decision for the owner.

## How to add a kind

1. Add the kind to the `CHECK` constraint on `notices.kind` in `db/schema.sql`, and to `KINDS` in `api/src/notify.ts`. Change the constraint with a new `ALTER` in the same file, so that re-applying the schema is safe.
2. Add a branch to `describe()` in `api/src/notify-text.ts`. Write words from codes and counts only.
3. Decide who gets it and whether it counts against the cap, and add a check in `notify-jobs.ts`. Use a dedupe key that makes a second run harmless.
4. Add it to `OWNER_KINDS` in `web/notices.ts` if it is for the owner, so Notification settings hides it from others.
5. Add a test to `api/test/notify.test.ts` for the rule, and a log check that no title appears.

## Interview notes

- **Why the scheduler is in the api.** The worker can be blocked for hours by one large PDF, and a reminder that waits for it is late. The api stays responsive and already owns reader state.
- **Why books are announced by the scheduler, not by a trigger.** A trigger in SQL would need the list of readers, and that list is in the environment, not the database. The trigger does the one thing it can do safely: it marks the book, in the same write, so that a re-read is never mistaken for a new book.
- **Why a fold, not one notice per book.** A large import is a few hundred books. One entry that grows is what the reader needs to see, and it keeps the bell usable while the library fills around the clock.
- **Why text is produced on read.** A notice copied with a title would keep showing that title after the book was withdrawn, and would be a second copy of private data. Codes and counts are safe to keep.
- **Why triggers, not application code, record upload outcomes.** Every path that changes a document is covered, including the ones that were added later, and the trigger is wrapped so that it cannot stop them.
- **What was left out.** Web Push, because it would tell a vendor what is read. Native desktop notices, because the desktop app is not yet the main surface. Email, because a private library should not send mail about what it holds.
- **The cost.** A 30-second delay on automatic kinds, and browser messages that work only while a tab is open. Both are visible to the reader in the settings page.
