# Logging guide

How Bookhound writes its logs, what it never writes, how to follow one request or one document, and how to add to the logs or an error without breaking the rules. The design is in [DECISIONS.md](DECISIONS.md), decision 33.

## Where the logs are

| Where | What | Format |
| --- | --- | --- |
| Mac mini, `~/Library/Logs/bookhound/` | `ai.log`, `worker.log`, `api.log`, `mcp.log`, `web.log`, `ollama.log`, `stream.log`, `rotate-logs.log`, `ship-logs.log` | JSON lines for Bookhound's own code. The web app, Ollama, NATS and the tracebacks of any service keep their tools' text, which the log search reads as plain lines |
| `make start`, in `.dev/logs/` | `<service>.log`, one per service. The terminal shows the same lines with the service's name in front | JSON lines, the same as the Mac mini |
| Desktop app | `$BOOKHOUND_HOME/logs`, or the app's logs folder when that is not set, one file per service | Each service's own output, not JSON |

Rotated copies of the Mac mini files sit next to each file as `.1` to `.5`, the newest first. The desktop app keeps one older copy, as `.old`, and moves it when a file reaches 5 MB.

## Each line

Every line from our services has these fields:

| Field | Meaning |
| --- | --- |
| `ts` | UTC time to the millisecond, `2026-12-27T10:15:03.412Z` |
| `level` | `debug`, `info`, `warning` or `error` |
| `service` | `ai`, `worker`, `api` or `web` |
| `version` | The Bookhound version from the package |
| `event` | What happened, lower case with dots, such as `document.failed` |
| `client` | Only in the MCP connector: the name of the project credential that made the call, such as `project-a`. The token itself is never logged |

Then, where it applies:

| Field | Meaning |
| --- | --- |
| `request_id` | The request. A 12-character hex id made at the edge, or a safe id that the caller sent |
| `document_id` | The document's number in the library. Its name and path are never written |
| `run_id` | A question or a search. The Langfuse trace has the same id without dashes, in `trace_id` |
| `stage` | `identify`, `extract` or `embed` for a document |
| `attempt` | Which try at a document this is |
| `code` | A stable error code, listed below |
| `route` | The route as written in the code, such as `/collections/{name:path}`. Never the filled-in path |
| `method`, `status`, `ms` | For a request: the verb, the answer code and how long it took |
| `user` | A short hash of the reader's login. The login itself is never written |
| `component` | `ocr`, `decide`, `agent` or `ai` |
| `model`, `purpose` | The model's name and what it was for |
| `err` | `type` and `message` for an error. `stack` only at `error` level, with the code locations and no text |
| `detail` | A short note from a library that is not ours |

Fields that are not in the allowed list (`FIELDS` in `ai/bookhound/log.py`) are dropped. The service then writes one `log.field_dropped` line, so the mistake shows up.

## What is never logged

This is the rule, and the code enforces it.

- **Reader text.** Questions, answers, passages, notes, highlights, search words, titles, authors, summaries and the text of a page.
- **Names and places.** File names, folder names, collection names, shelf names, and every path. A document is named by its number.
- **People.** A login, an email address, a password, a session cookie, a token, the local key, and any header from Tailscale.
- **Model traffic.** A prompt, a model's answer, and the address of a model server. The usage numbers and the model's name are kept.

How it is enforced:

1. Only the fields in the allowed list are written. Anything else is dropped, not written with a warning.
2. Every message is scrubbed. A quoted string is replaced by `'...'` unless it is a plain name such as `'NoneType'`. A path runs to the end of its segment and is replaced by `[path]`, because a file name can hold spaces, so a little too much is removed on purpose.
3. A traceback keeps the code locations and drops the text of every other line, including the last line that repeats the message.
4. A login is written only as the same short hash that Langfuse receives.
5. Tests check this: `ai/tests/test_logging.py` and `api/test/logging.test.ts`.

Langfuse, when it is on, has the same rule. Text is withheld unless `TRACE_CONTENT` is set (see [TRACING-GUIDE.md](TRACING-GUIDE.md)).

## Levels

| Level | Use it for | Who looks |
| --- | --- | --- |
| `debug` | Detail that is only useful while a problem is being chased | Nobody by default |
| `info` | What happened: a request, a document finished a stage, a service started | Anyone reading the log |
| `warning` | Something went wrong but was handled, or will be tried again: a file that can not be read, a model that did not answer | Look at them when they repeat |
| `error` | A person should look: a bug, a crash, a request that failed with an internal error, a document that failed for an unknown reason | Always |

The default level is `info`. Set `LOG_LEVEL=debug` or `warning` to change it for a process. Polled routes are written only when they fail or take more than two seconds: `/api/ready`, `/api/me`, `/api/ingestion` and `/api/clicks` in the api, and `/health`, `/ingestion` and `/models` in the AI service.

## Following one request, one document or one run

The `bookhound logs` command reads the files and prints the lines for one thing in time order. It takes stdin too.

```bash
cd ai
uv run bookhound logs --request 3f9a1c0be247                 # what a reader quotes after an error
uv run bookhound logs --document 12                          # everything that happened to one document
uv run bookhound logs --run 5c1e...                          # one question, with its Langfuse trace id
uv run bookhound logs --document 12 --level warning          # only the trouble
tail -F ~/Library/Logs/bookhound/*.log | uv run bookhound logs --request 3f9a1c0be247   # from the mini, live
```

On the mini, run these from `~/bookhound/ai`. With no file named, the command reads the Bookhound log folder. To read the development logs, name the files: `uv run bookhound logs ../.dev/logs/*.log`. Lines that are not JSON are skipped, so pasting the terminal output also works.

A reader's error ends with `Reference: 3f9a1c0be247.`. That is the `request_id`. The same id is in the `x-request-id` header of the answer, so the browser's developer tools show it too.

To find the document a line is about, use its number in the library: `SELECT path, stage, error FROM documents WHERE id = 12`. The path is in the database, not the log.

## Errors and codes

An error is raised with a code, and the code decides what the reader sees. The message for a code is in `ai/bookhound/errors.py`, and the one for an unknown failure is the same for everyone, so that the Add page can group the same problem.

| Code | Status | The reader sees | Retried? |
| --- | --- | --- | --- |
| `MODEL_UNAVAILABLE` | 503 | The model service is not reachable. Check that Ollama is running | Yes, later. Not counted as an attempt |
| `MODEL_TIMEOUT` | 504 | The model took too long to answer | Yes. Counted as an attempt, because one long page can cause it every time |
| `DATABASE_UNAVAILABLE` | 503 | The database is not reachable | Yes, later. Not counted as an attempt |
| `FILE_DAMAGED` | 422 | This file could not be opened. It may be damaged | Three attempts, then failed |
| `FILE_UNREADABLE` | 422 | Bookhound can not read this file | Three attempts, then failed |
| `EPUB_DAMAGED` | 422 | This EPUB is damaged | Three attempts, then failed |
| `NO_TEXT` | 422 | No text found in this file | Three attempts, then failed |
| `OCR_UNAVAILABLE` | 422 | This file is a scan and needs text recognition | Three attempts, then failed |
| `DRM` | 422 | This EPUB is protected by DRM | Three attempts, then failed |
| `INTERNAL` | 500 | Something went wrong. Quote the reference | Three attempts, then failed. Logged as `error` |

Where a code is turned into a response:

- The api's error handler in `api/src/server.ts`, for its own routes.
- `edge` in `ai/bookhound/server.py`, for the Python service's routes.
- `_failed` in `ai/bookhound/ingestion/ingest.py`, for documents. The row's `error` keeps the reader's message, and the log keeps the cause.
- `classify` in `ai/bookhound/errors.py` turns any exception into a code. Anything it does not know is `INTERNAL`.

## Log search: what is sent, and what is left out

With `LOG_SEARCH=on`, the `ship-logs` service reads these files and sends each line to OpenSearch, where the Logs page searches them. The files stay the source of truth, and a service never waits for OpenSearch. Lines are kept for the last 45 days, by UTC day.

| Source | What it covers | What is left out |
| --- | --- | --- |
| `ai` | Start-up, ready and stop of the assistant (`service.starting`, `service.started`, `service.stopped`). Requests (`http.request` with the route and status). Asks and online searches (`ask.finished`, `online.search`). Model failures | Questions and answers. The words of a search. Model prompts. The query string of a URL |
| `api` | Start-up and stop. Every request with its route, status, time taken and request id (`request.done`). Search requests (`/api/search`) are found by route, time taken, status and request id. Restarts and notifications | Request bodies, cookies and headers. The words of a search, which are never logged (see below) |
| `worker` | Ingestion: each stage of each document (`document.stage_done`), checks, duplicates set aside, library scans. Start-up and stop. Tracebacks | File names, paths, titles, the text of pages. A document is named by its number |
| `mcp` | Connector calls (`mcp.tool`) with the tool, the client and the outcome. Refusals (`mcp.refused`). Start-up | Questions, and the passages returned to the client. Tokens |
| `web` | Start-up and ready of the web app. Upstream failures. Errors with their stack. Plain lines, scrubbed | Page addresses with their query strings (the whole URL is replaced by `[url]`). Request bodies |
| `ollama` | Start, stop, model loads, warnings and errors. Each kept line is checked by its level and its message | Model output, which is hundreds of thousands of lines a day. Those lines are counted as `routine` and never sent. Prompts |
| `stream` | NATS server start, stop and warnings | Click payloads |
| `rotate-logs` | Each rotation (`logs.rotated`) | Nothing else |
| `ship-logs` | The shipper's own output | Everything. It is counted as `own_output`, so its own lines never feed back into the index |

**Search words are never logged, on purpose.** A search is found by its route (`/api/search`, `/api/ask`, `online.search`, `mcp.tool`), its time taken, its count, its status and its request or run id. The words the reader typed are not in any log, so they can not be searched later from the logs either. The Logs page says the same.

Plain lines are read as records:

- A traceback, or any line indented under the line before it, is one record with its last line.
- A line with no time of its own takes the time of the line before it in the same file, and is marked `approx`. The Logs page shows that as a note. A line before any dated line in its file takes the file's last change, also marked `approx`.
- Blank lines, progress bars, binary bytes and frames made only of box characters are dropped and counted by reason. A frame that has words in it keeps the words.
- Every text is scrubbed in strict mode: quoted text is replaced by `'...'`, and so are paths, whole URLs with their query strings, mail addresses, host names, addresses and tokens. A line that can not be made safe keeps its event and its level, and its text is not stored. Its count shows on the Logs page.
- A record's place is its source, its generation of the file and its byte offset. Two identical lines at different places are two records. A resend writes the same records over themselves, so it never makes a copy.

The Logs page shows, for each source: the last line seen, the last line sent, how many were sent, how many were too old, how many had their text kept back, and how many were dropped, by reason.

## Rotation

`bookhound rotate-logs` runs once an hour under launchd. It looks at every `*.log` in `~/Library/Logs/bookhound`, and any file over 10 MB is copied to `.1`, the older copies move up one number, and the copy past `.5` is dropped. The original is then cut back to zero.

This works because launchd opens its output files in append mode. After the cut, the service writes from the start of the file, with no gap. This was checked on macOS with a test job. Check it again on the mini after the change: write a line, cut the file, write another, and see that the new line is at the start.

The one known gap: a line written in the instant between the last copy and the cut is lost. At a few lines a minute this does not matter, and it is the price of not restarting the services.

The launchd job is added in `infra/services.sh` by the owner or the agent that owns that file. See the report of the change for the exact lines.

## Adding a log line

1. Pick an event name that fits the existing ones, lower case with a dot, such as `document.stage_done`.
2. Pass fields by name. If a field is not in `FIELDS` and it is not text, add it there, and say in the comment what it holds.
3. Never pass text. A title, a question, a path or a login is not a field.
4. Pick the level from the table above.
5. For an exception, pass it as `exc=e`. Do not format it into the message.

```python
_log.warning("document.attempt_failed", exc=cause, code=err.code, attempt=doc["attempts"])
```

```ts
req.log.warn({ event: "upstream.timeout", component: "ai", route, method: req.method, ms });
```

## Adding an error

1. Add a code and its reader message to `CODES` in `ai/bookhound/errors.py`. Say whether it is retried later.
2. Raise `errors.AppError("CODE")`, or let `classify` map a library's exception to a code.
3. Do not put the cause in the message. Pass it as `cause=` so that the log has it.
4. If the failure is not the document's fault, add the code to `RETRY_LATER`.
5. Add a test that the reader's message has no internals.

## Known limits

- The Electron app writes its services' output as they were printed, not as JSON lines. Its rotation is by size, while it runs.
- Ollama writes its own log, which is verbose. It is rotated like the others and not made JSON.
- Node and Python each keep their own copy of the scrubbing rules. A change to one needs the same change in the other, and the tests in both check the same examples.
- **The Mac app on a laptop writes no such file in remote mode.** Its services run elsewhere, so the log search on the laptop has nothing to send. The Mac mini sends its own logs.
- **OpenSearch is shared.** The server may hold other projects' indices. Bookhound writes, searches and deletes only names that start with its own prefix (`bookhound-logs`), and only daily names that pass the strict pattern. This build has no sign-in, so that separation is by name and by Bookhound's code, and the server does not enforce it. See DECISIONS.md, decision 45, for what would enforce it and what it costs.
- A line written in the last second is not searchable yet, because OpenSearch refreshes once a second.
- An index made before a field was added keeps its old mapping, so that field is not searchable in it. The shipper makes each new daily index with the current mapping.
