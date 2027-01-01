# Services page: feature inventory

Page: `/services`. Files: `web/app/services/page.tsx`, `api/src/services.ts`, `api/src/services/*.ts`.
"Live" means the page on the server as it is today (owner account). Controls that restart a service, start a scan or run a confirmed action were never pressed. They were checked up to their confirmation, then cancelled, or by reading the code and its tests.

| ID | Feature | Variant | Expected result | How checked |
| --- | --- | --- | --- | --- |
| S-01 | Page load | owner | Heading, intro line with check time, summary tally, table of 11 components | Live |
| S-02 | Page load | non-owner | Table shows only component name and status word, plus a note that versions and counts are for the owner | Code and `api/test/services.test.ts` (non-owner test). Not live: no second account used |
| S-03 | Loading state | first answer not yet back | A short "Checking the services" message, not a blank page | Code (fixed on branch) |
| S-04 | Error state | no data and the request fails | The error text from the page hook | Code only. Not forced live |
| S-05 | Reconnecting state | request fails after data is shown | "Reconnecting to the service" line, data stays on screen | Code only |
| S-06 | Summary tally | mixed states | One chip per state present (up, down, starting, off, unknown), with counts | Live (10 up, 1 off) |
| S-07 | Status column | up, with detail | "Up" and a detail line such as "answering" or "Heartbeat seen in the last 30 seconds" | Live |
| S-08 | Status column | off on purpose | "Off" with the reason (click stream, no NATS_URL) | Live |
| S-09 | Status column | down, starting, unknown | Matching word and icon; detail explains the reason | Code and `api/test/services.test.ts` (probe timeout and cross-program tests) |
| S-10 | Version column | owner | Version per component, "not reported" when none | Live |
| S-11 | Severity columns | counts present | Critical and high cells marked red when above zero | Live (Ollama 1 and 6) |
| S-12 | Severity columns | failed or never scanned | Text instead of numbers ("Scan failed. No counts, which is not zero.") | Code and API tests |
| S-13 | Severity columns | not covered (Colima, Langfuse) | "Not covered" with the reason, spanning the count cells | Live |
| S-14 | Restart column | component can restart | "Restart" button with an info tip (running since, needs) | Live |
| S-15 | Restart column | component cannot restart (Postgres, Colima, Langfuse, OpenSearch) | Short reason in place of the button | Live |
| S-16 | Restart column | component off (click stream) | "Off, so there is nothing to restart" | Live |
| S-17 | Restart confirmation | open and Cancel | Confirmation shows the note and what it needs; Cancel closes it with no change | Live (Web row opened and cancelled) |
| S-18 | Restart confirmation | confirm | Restart runs; page shows "Restarting", then "Restarted." or the reason | Not pressed: changes the live server. Code and `api/test/services.test.ts` |
| S-19 | Restart all | open and Cancel | Confirmation lists the components in order and what is left alone; Cancel closes it | Live (opened and cancelled) |
| S-20 | Restart all | confirm | Progress list per component; failure stops the rest | Not pressed: changes the live server. Code and tests |
| S-21 | Restart all and restart buttons | during a restart | Buttons disabled, row shows "Restarting", progress list shown | Code only |
| S-22 | Scan (per component) | press | Starts a scan, "Scanning" label, counts update when done | Not pressed: starts a scan on the server. Code and tests |
| S-23 | Scan all | press | Same as S-22 for every component | Not pressed. Code and tests |
| S-24 | Scan status line | finished, partial, never run, file unreadable | Correct sentence for each | Live (finished). Others code and tests |
| S-25 | Stale counts note | last scan failed, older counts kept | Note under the component with the failed attempt | Code only |
| S-26 | Source notes | a source gives a note | Note now names its component (OpenSearch) | Live before fix; fixed on branch |
| S-27 | Info tips | each Scan and Restart info button | Tip text with last scan or last start | Live. Tip text fixed on branch |
| S-28 | Accessible names | all buttons | Every button has a name, scan and restart buttons name their component | Live (30 buttons, none unnamed) |
| S-29 | Keyboard | tab through table | Focus order follows the table; the table region can take focus | Partly: code check only |
| S-30 | Layout | 1440 px | All columns visible | Live |
| S-31 | Layout | 1024 px | All columns reachable (scroll inside the table box) | Live before fix: Scan and Restart clipped. Fixed on branch |
| S-32 | Layout | 768 px | As S-31 | Live before fix (table 880 px in a 275 px box). Fixed on branch |
| S-33 | Layout | 390 px | As S-31; summary chips and button wrap | Live before fix. Fixed on branch |
| S-34 | Dark theme | theme switched | Text and chips readable | Not tested live |
| S-35 | Console and network | page load | No console errors; one GET to the services answer returns 200 | Live |
| S-36 | API answer | owner | Figures match the page (checked for all 11 components) | Live |
| S-37 | API answer | scan file unreadable (a folder in its place) | Page still answers 200 and shows "unreadable" | Fixed on branch, test added |
| S-38 | API restart routes | unknown key, Postgres, Colima, non-owner, cross-site, non-JSON | Refused with the stated status and code | `api/test/services.test.ts` (runs, passes) |
| S-39 | API scan route | a scan already running | 409 with a message | `api/test/services.test.ts` |
| S-40 | Restart cooldown message | restart all inside the cooldown | Message names the services | Fixed on branch; not covered by an automated test |
| S-41 | Label of lock-file advisories | an advisory with no label but a GitHub alias | Counted with the alias label | Fixed on branch, test added |
