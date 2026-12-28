# Services guide

The Services page shows what runs on the computer, whether each part answers, its version and, for the owner, the number of known advisories. It can also restart one part. This guide is for the person who runs the server and for anyone who needs to check it by hand.

## What the page shows

| Column | Who sees it | Meaning |
| --- | --- | --- |
| Status | Everyone | **Up**: a check got an answer. **Down**: it did not, and the reason is given. **Starting**: a restart is under way. **Off on purpose**: configured to be off, such as the click stream without `NATS_URL`. **Unknown**: the check could not run, for example the AI service is down so the worker's heartbeat can not be read. |
| Version | Owner | Read from the running program: the web and api from their package, the AI service from its `/health` answer, Ollama from its version, Postgres from `server_version`. |
| Critical, High, Medium, Low | Owner | Advisories from the last successful scan. See the limits below. |
| Scan | Owner | Scans that one component and updates its row. It shows the time of its last scan, and how many advisories are not rated yet. |
| Restart | Owner | A button, or the reason there is none. |

Non-owners see the component names, what each one is, and the status words. Versions and advisory counts help someone choose a target, so they are not sent to anyone else.

Status is checked when the page loads and at most every five seconds, so a busy page costs no more than one check pass. Each check has its own timeout, and all run at once, so one stuck component does not hold the page.

## How status is worked out

- **Web** answers `/healthz` on its own port. The answer includes its version.
- **API** answers because it is the process serving the page.
- **AI service** answers `/health`. That call opens the database, and it reports the version and the Python version.
- **Worker** has no port. It writes a heartbeat to Postgres in every loop, and the AI service reports the age of the newest one. Up means a heartbeat in the last 30 seconds.
- **Ollama, Langfuse, OpenSearch** answer their version endpoints. OpenSearch may ask for a login, which still counts as an answer. OpenSearch is used by Bookhound for the service logs, and is shared with other projects, so this page shows it and never restarts it. See docs/LOGGING-GUIDE.md.
- **Click stream** is up when its port accepts a connection. It is off on purpose when `NATS_URL` is empty.
- **MCP connector** is up when its port accepts a connection. It is off on purpose when `MCP_SERVER` is not on.
- **Postgres** is up when a query answers. It is shown with its version and the pgvector version. It is never restarted from the page.
- **Colima** is up when `colima status` exits with 0. It is never restarted from the page.

## Restart

Restart is an allowlist in `api/src/services/components.ts`. Each key that can be restarted maps to one launchd label: `com.bookhound.web`, `api`, `ai`, `worker`, `ollama`, `stream` and `mcp`. The command is always `/bin/launchctl kickstart -k gui/<user>/<label>`, run without a shell. The only thing that comes from the request is the key, and an unknown key is refused before any command is built. Postgres, Colima, Langfuse and OpenSearch have no entry, so there is no command for them.

The rules, in the order a request meets them:

1. Only the owner may restart (403). The request must be a POST with a JSON body. A cross-site request is refused (403), because a browser sends `Sec-Fetch-Site: cross-site` with it. A form on another site can not send JSON.
2. The key must be on the list (404 otherwise), and must be restartable (409 otherwise).
3. Restart must be available here: macOS, with the agent's file in `~/Library/LaunchAgents`. On a developer's Mac that runs `make start`, it is not, and the page says so (409).
4. One restart at a time per component (409), and a 30-second cooldown after each (429 with `Retry-After`).

The request is answered with 202 first. The restart then runs in the background:

- `launchctl kickstart -k` replaces the process. It is given 20 seconds, and a longer wait is a failure.
- The restart is confirmed only when launchd shows a process with a different id **and** the component's own probe answers. Each component has its own wait: 60 to 120 seconds, see the table in `components.ts`. A wait that runs out is a timeout, not a success.
- **The api restarts itself.** It can not wait for its own death, so it writes a small record in the data folder, starts `launchctl` as a detached process, and goes down. The new api reads the record at start and writes the outcome to the log. The page shows "Starting" until then, and polls again once the connection is back.
- **Web restarts** cut the connection of the page, not of the api request, because the answer was sent before the web process was stopped. The page keeps polling and shows "Reconnecting" in the meantime.

Each request and each outcome is one line in the log: `service.restart.requested`, then `service.restart` with `component`, `outcome` (`ok`, `failed`, `timeout` or `handed_over`), `ms` and `who`, the login of the owner.

### Order, and Restart all

Each component names what it needs in `components.ts` (`needs`), and `RESTART_ORDER` puts them in the same order as `make server-start`: Ollama, click stream, AI service, API, web, worker, MCP connector. A test fails when the order and the needs disagree.

- **One component.** What it needs is checked first, twice, so that one slow answer is not taken for an outage. A part that does not answer is started first, in order. When Postgres does not answer, the restart is refused with `needs_down`, because Postgres is shared and is never started or stopped from here.
- **Restart all** (`POST /api/services/restart`, owner only) goes through the whole order. Each one must be a new process that answers before the next begins. The first failure stops the rest, and the page shows which ones were not restarted.
- **Across the api's own restart.** The api writes the plan into the same record it leaves for itself. The next api reads it, checks that it names only components on the list and is less than ten minutes old, and carries on with web and worker. The record is deleted before it is acted on, so a crash can not repeat it.

The note beside Restart shows when the running process started, whoever restarted it, and what the component needs. The note beside Scan shows the last scan.

### What a restart interrupts

These are the notes the page shows before the owner confirms.

- **Web and API.** Every open page loses its connection for a few seconds. Sign-in is kept, because sessions are in Postgres.
- **AI service.** Questions and searches that are running stop with an error. Indexing does not use this service, so it carries on.
- **Worker.** The document being read stops. It goes back into the queue at once: the worker waits three seconds for the work in hand, then gives the document back and ends. Pages already saved are kept, and the document resumes from its last saved page. Only a crash leaves the 30 minute lease to run out.
- **Ollama.** Loaded models are unloaded. The next question or indexing step loads them again, which is slow.
- **Click stream.** Clicks go straight to Postgres while it is away, as they do when it is off.
- **MCP connector.** Other projects lose the library for a few seconds, and their daily allowances start again. A new or withdrawn credential takes effect.

## CVE counts

### Where they come from

| Component | Source | What is matched |
| --- | --- | --- |
| Web, API | OSV.dev | npm packages in `package-lock.json`, by exact version. Workspace and local packages are skipped, so no private name is sent. |
| Web, API | OSV.dev | Bitnami's records for Node.js at the running version |
| AI service, worker, MCP connector | OSV.dev | Python packages in `ai/uv.lock`. The project itself is skipped. |
| AI service, worker, MCP connector | OSV.dev | Bitnami's records for Python at the running version |
| Ollama | OSV.dev | The Go module `github.com/ollama/ollama` at the running version |
| Click stream | OSV.dev | The Go module `github.com/nats-io/nats-server/v2` at the running version |
| Postgres | OSV.dev | Bitnami's records for PostgreSQL at the running version |
| OpenSearch | OSV.dev | The Maven artifact `org.opensearch:opensearch` at the running version |
| Colima, Langfuse | none | No free source matches a VM or a container image. The page says so. |

Only public package names and versions are sent. The User-Agent is `bookhound-services-check/1`. Nothing about the computer, its host name or its paths is sent.

Advisories from OSV that carry no severity label are read again through their GitHub alias, which has one. An advisory that still has no label is shown as **not rated yet**, never as low.

### Where the result is kept

One file, `services/cve-scan.json` in the data folder (`DATA_DIR`, by default `~/.bookhound`). It is written to a temporary file and renamed, so a reader sees the old file or the new one. A failed component keeps its last good counts and gets a record of the failed attempt, with a code. A first scan that fails shows "Scan failed", never zero. A file that can not be read is shown as unreadable, and "Scan now" writes a new one.

A table would also work. A file was chosen because it needs no schema change, has one writer, can be thrown away and rebuilt at any time, and no query ever joins it with a document.

### When it runs

- **Scan** on a row for one component, or **Scan all** below the table, owner only. One scan runs at a time. It runs in the background and the page shows when it started.
- **Once a day**, a few minutes after the api starts, when the last scan is older than a day.
- **By hand**: `npm run scan -w api` from the repository. It writes the same file and exits with 1 when any component failed.

### What the counts mean

- A count is an advisory that names the exact version installed. It is **not** proof that the advisory can be used against this computer. Many advisories need a feature that is off, or an input that is never sent.
- Npm counts include build tools and test packages, because they are in the lock file. Web and API share one lock file, so they show the same npm count.
- NVD was the first source for Node.js, Python and PostgreSQL, and was dropped. Its version search returned advisories decades old for a current PostgreSQL, and its records missed recent ones. Bitnami's records in OSV give exact ranges.
- A zero from OpenSearch means no record, not a clean server. OSV listed nothing for the version checked, and the page says so.
- **Not rated yet** means the source has not given a severity yet. A new advisory often has none for a few days.
- The scan reads the advisories for the version the program reports. It does not check the configuration, the patch level of the operating system, or the containers.

A free source is the right first step. A container scanner such as Trivy or Grype would cover Colima and Langfuse, and would read images more accurately. Neither is installed. Adding one would be a new tool on the server, so that is the owner's decision.

## Runbook

Run these on the Mac mini, in the repository folder, unless the step says otherwise. The label of each agent is `com.bookhound.<name>`.

**See what is loaded and its process id**

```bash
launchctl print gui/$(id -u)/com.bookhound.api | grep -E 'state|pid ='
```

**Restart a component by hand** (the same command the page runs)

```bash
launchctl kickstart -k gui/$(id -u)/com.bookhound.web
```

Use the label for `web`, `api`, `ai`, `worker`, `ollama`, `stream` or `mcp`. Do not use this for Postgres or Colima. Those are shared, and are restarted by their own owners.

**Read the outcome of restarts**

```bash
grep '"event":"service.restart' ~/Library/Logs/bookhound/api.log | tail -20
```

**Run a scan now, without the page**

```bash
npm run scan -w api
```

**Read the last scan**

```bash
cat "${DATA_DIR:-$HOME/.bookhound}/services/cve-scan.json"
```

## Troubleshooting

| What the page says | What to do |
| --- | --- |
| **Down, "not running"** | `launchctl print` shows no pid: the agent is not loaded. Load it with the install script, or start it with `launchctl kickstart`. |
| **Down, "did not answer in time"** | The process runs but is busy or stuck. Check its log, then restart it from the page. |
| **Unknown, "Heartbeat unreadable"** | The AI service is down, so the worker can not be read. Check the AI service first. |
| **Unknown, "Colima is not installed, or not on the PATH"** | The service's PATH does not include Homebrew. Set it when the agents are installed. |
| **Restart "not available here"** | This computer does not run Bookhound as background services. Use `make stop` and `make start`. |
| **Restart "timed out"** | The new process did not answer within the wait. The log has what it printed. Start it by hand and read the error. |
| **Scan failed, code `version_unknown`** | That program is not answering, so its version can not be read. Start it, then scan again. |
| **Scan failed, code `inventory_missing`** | The lock file is not in the repository. Check out the same commit as the server runs. |
| **Scan failed, code `rate_limited`** | The source asked to slow down. The daily scan tries again tomorrow, or press Scan later. |
| **Scan failed, code `source_unreachable`** | The source did not answer. The server needs internet access for the scan. Try again later. |
| **Scan file unreadable** | The file is damaged, for example after a power cut during a manual edit. Press Scan all. Nothing else is lost. |

On a developer's Mac, `make start` and `make demo` run without launchd. Status works for the services that answer on their ports. Restart is not available, and the page says so. Set `WEB_PORT`, `API_PORT` and `AI_PORT` in `.env` or the environment, so the api looks at the right ports.

## Where the code is

| File | Job |
| --- | --- |
| `api/src/services.ts` | The routes, the owner and cross-site checks, the non-owner view |
| `api/src/services/components.ts` | The components, the restart allowlist and the lock files |
| `api/src/services/status.ts` | The probes, their timeouts and the short cache |
| `api/src/services/restart.ts` | The restart flow, the cooldown, the marker for the api |
| `api/src/services/scan.ts` | Inventories, the sources, severity and the scan file |
| `api/src/services/run.ts` | The one place that runs a program, with a timeout and no shell |
| `api/src/services/errors.ts` | The typed errors and their codes |
| `api/src/services/scan-cli.ts` | `npm run scan -w api` |
| `api/test/services.test.ts` | The tests, with fake commands, fake sources and a fake clock |
| `web/app/services/page.tsx` | The page |
| `web/app/healthz/route.ts` | The web's own answer and version |
