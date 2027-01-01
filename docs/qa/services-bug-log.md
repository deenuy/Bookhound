# Services page: bug log

Severity: P0 broken, P1 wrong or unreachable, P2 glitch or UI copy or layout.
Status: "fixed on branch" means the fix is committed on `fix/qa-services` and not yet on the live server (no release made). "Open" means not fixed here.
Screenshots: taken in Chrome on the live page and read there. None were saved to disk, so the screenshot column is "none saved".

| ID | Round | Severity | Steps | Expected | Actual | Screenshot | Status | Test |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SVC-01 | 1 | P1 | Open the page at 1024 px, then at 768 px and 390 px (owner). | Scan and Restart columns reachable. | Table is 880 px wide in a box of 263 to 275 px. Scan and Restart are cut off and cannot be reached. | none saved | Fixed on branch (inline scroll on the table box). Visual check after release still needed | None automated: layout only. Measured in the live page |
| SVC-02 | 1 | P1 | A folder sits where the scan file should be, then the page is loaded (owner). | Page loads, the component shows "unreadable". | `readScan` rejects on any error that is not "file missing", so the page request fails, and the daily timer can end in an unhandled promise rejection. | none | Fixed on branch | `api/test/services.test.ts`: "a scan file that can not be read is unreadable, and the page still loads" (fails before the fix, passes after) |
| SVC-03 | 2 | P1 | Scan a lock-file component whose advisory has no label but has a GHSA alias with a severity. | Counted under the alias severity. | Counted as unrated, because the lock-file path skipped the alias lookup that the program path does. The guide says the alias lookup applies to all advisories. | none | Fixed on branch | `api/test/services.test.ts`: "an advisory from a lock file with no label takes the label of its GitHub alias" (fails before, passes after) |
| SVC-04 | 1 | P2 | Look at the OpenSearch row with an advisory note. | The note names its component. | The note "OSV lists no advisory for this version" appears under the table with no component name. | none | Fixed on branch | Not automated (UI text) |
| SVC-05 | 1 | P2 | Hover the info tip on a restart button. | Says when the process started. | Says "Last restart", which is the process start, not a restart by someone. | none | Fixed on branch ("Running since") | Not automated (UI text) |
| SVC-06 | 2 | P2 | Open the confirmation for one restart. | Plain wording. | "Anything of these that is not answering is started first." | none | Fixed on branch | Not automated (UI text) |
| SVC-07 | 2 | P2 | Open Restart all. | Lists every component that is not left alone. | The "left alone" list names PostgreSQL, Colima and Langfuse but not OpenSearch, which is also not restarted. | none | Fixed on branch | Not automated (UI text) |
| SVC-08 | 3 | P2 | Load the page and look before the first answer arrives. | A short "checking" message. | Blank page under the heading. | none | Fixed on branch | Not automated (UI text) |
| SVC-09 | 4 | P2 | Restart all inside the 30-second cooldown. | Message names the services. | "Something was restarted a moment ago." | none | Fixed on branch | Not automated: the message is not reached by the existing tests |
| SVC-10 | 2 | P1 (for the AI service owner) | Worker row while a document has an active lease but the worker has stopped for a while. | Worker shows Down. | `ai/bookhound/ingestion/folders.py` line 162 returns the worker's last activity word while any lease is active, even when the heartbeat is old. The probe then reads a word, not "stopped", and shows Up with "Heartbeat seen in the last 30 seconds". The lease can last 30 minutes after a crash. | none | Open. Outside this page's files. Suggested change for the AI owner: age-check the heartbeat first, for example `worker["doing"] if time.time() - worker["at"] < 30 else "stopped"` | Not run here. The AI service tests need the database |

## Not pressed (changes the live server)
- Restart, Restart all (confirmed) for every component: opened or cancelled only.
- Scan and Scan all: not pressed.
- Nothing saved, deleted, sent or changed.

## Not tested
- Non-owner view (no second account used).
- Dark theme.
- Error and reconnecting states on the live page (not forced).
- Restart and scan outcomes, progress list, cooldown: code and fake-command tests only.
- Keyboard focus order: only the accessible names were checked.
- Fixes are not live, so the live page still shows SVC-01, SVC-04 to SVC-08 as they were. They are checked by tests and by reading the code.

## Rounds
- Round 1: inventory of the live page (owner), every button opened or cancelled, console and network.
- Round 2: live figures compared with the API answer for all 11 components. Code reading of the scan and restart paths.
- Round 3: states (loading, error, empty, unreadable scan file) by reading the code and by the API tests.
- Round 4: widths 1440, 1024, 768 and 390 in an iframe in a test tab.
- Round 5: accessible names on all buttons; copy read on the page.
- Round 6: full re-run of the API services tests (28), the web tests (78), the type checks and the release check, after the fixes.
