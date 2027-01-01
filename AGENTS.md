# Bookhound for coding agents

Shared context for any coding agent that works in this repository. `README.md` is for people who use the app, `docs/ARCHITECTURE.md` explains the design, and `INSTRUCTIONS.md` says how to make a change.

## What it is

A reader points Bookhound at a folder or drops files in. It works out what each file is, extracts the text, and indexes it by words and by meaning. The reader can then search, read, take notes, and ask questions that are answered with a citation to the exact page. Models run on the reader's own computer through Ollama.

It runs in two forms from the same code.

| Form | How it runs | Who the reader is |
| --- | --- | --- |
| Mac app | Electron starts every service on free localhost ports | The Mac account |
| Server | A Mac mini with launchd services, reached through Tailscale Serve | The Tailscale login |

## Goals

1. **Find the right page** in a library of 40,000 or more documents, whether the reader remembers the words or only the idea.
2. **Answer with evidence.** Each claim cites a page and is checked against it. If the library does not hold the answer, say so.
3. **Explain failure.** When a document can not be found, show which stage lost it and why.
4. **Stay private.** The library, the index and the models stay on the reader's computers.
5. **Be measurable.** A change to retrieval or answers is judged by evals, not by impression.
6. **Be readable.** The code is also an example of how agentic search works, so clarity comes before cleverness.

## Scope

**In scope.** Ingestion of PDF, EPUB, text, Markdown, HTML and saved email. Identification, OCR, hybrid search, the research agent, evals, recommendations, readers, notes, notebooks, accounts, the Mac app and the Mac mini setup.

**Out of scope unless the owner asks.** A hosted or multi-tenant service, access from the public internet, telemetry sent to anyone, tools that let the agent write or act, collaborative filtering, and a graph database. The one exception the owner asked for is the read-only MCP connector in `ai/bookhound/connector/` (Decision 37). It is off by default, and it never writes, ingests or calls the internet.

**Known gaps**
- The services run on one Mac mini. The full Mac app has had little testing, and no other Mac has been tried.
- Automated tests use the offline baseline or a simulated model server. Real Ollama models have not been tested.
- `web/` has type checks and a build, but no automated tests. The tests in `desktop/test/` run the light Mac app, its install script and the push hook. The full app has none.
- There is no BM25. When few passages have every word, passages with any word are ranked with a weight for rare words, as in BM25. Passages with every word are ranked without it, and so are documents found by name.
- Tables and figures are read as plain text.
- **Open bug.** With `RERANK_MODEL` set, ordinary search passes passages from collections that opted out of AI to the reranker, which breaks rule 3. The setting is empty by default. Until it is fixed, do not turn the reranker on for a library with an opted-out collection. The fix belongs in `search_passages` in `search.py`, with a test in `ai/tests/test_library.py`.

## Services

```
browser or Electron window
  -> web   Next.js        port 3000   pages, and /api passed through to api
  -> api   Node, Fastify  port 4000   identity, sign-in, permissions, library, notebooks, reader state
  -> ai    Python, FastAPI port 8000  search, agent, ingestion control, EPUB pages, models
worker     Python, no port            identifies, extracts and embeds documents
Postgres with pgvector                catalogue, text, vectors, queue, notes, telemetry
Ollama     port 11434                 chat, vision and embeddings
NATS       port 4222, optional        clicks as a stream. Off unless NATS_URL is set, and nothing depends on it
```

These ports are for development and the server. The Mac app picks free ports at each start. The browser talks only to `web`, and `ai` trusts `api` to say who the reader is.

## Map of the repository

**`db/schema.sql`** is the whole data model. Python applies it at every start, so every statement must be safe to run again.

**`ai/bookhound/`**

| Place | Job |
| --- | --- |
| `server.py`, `cli.py` | The HTTP service and the command line |
| `config.py`, `db.py` | Settings from `.env`, the connection pool and the migration |
| `tracing.py` | The ledger of model calls in Postgres, the budget check, and optional Langfuse. A new feature gets its name in `FEATURES`. Wrap every graph node in `step` and every run in `trace` |
| `record.py`, `spool.py`, `story.py` | The record of conversations: what writes it, how the connector's calls get into it, and what reads it. A new way out of the computer must call `record.sent` first |
| `checkup.py` | What `make verify` runs: database, vectors, ingestion, search and an answer, each proved by doing it on the sample library |
| `evals.py` | Every evaluation suite. The method is in `docs/EVALS-GUIDE.md` |
| **`agent/`** | The LangGraph agent. `graph.py` has the order of the steps, the limits and `ask`. `nodes.py` has the six steps, `state.py` what moves between steps. The interview coach is `coach.py` (what is said aloud), `practice.py`, `questions.py` and `numbers.py` (the question with made-up data), `interviewer.py` and `rubric.py` (reading and marking a reply). The executive advisor is `executive.py`, and shares the last three. `personal.py` has the list of agents that the question box offers |
| **`prompts/`** | What the model is told, one folder for each step and one file for each version. `__init__.py` says which version is in use |
| **`tools/`** | What the agent may use, one file for each tool. `base.py` says what a tool is, `__init__.py` lists and runs them. All five only read |
| **`retrieval/`** | |
| `search.py` | `Scope`, keyword and vector search, rank fusion, reranking |
| `diagnose.py` | "Why can't I find my document?" |
| `recommend.py`, `trending.py` | What to read next, and the part of it that comes from clicks |
| **`ingestion/`** | |
| `folders.py` | Watched folders, the worker loop and progress |
| `pipeline.py` | What the Ingestion page shows: the graphs as they run, the history of the books and the numbers |
| `ingest.py` | The pipeline and queue, chunking, embedding |
| `extract.py`, `epub.py`, `ocr.py` | Text from files, EPUB pages and safe HTML, text from scans, with a vision model only where a classical engine agrees |
| `identify.py` | Type, title, authors and topics: a LangGraph graph of rules, then a decision model, then vision |
| `covers.py` | Keeps a designed cover, and draws one for papers and plain first pages. No model |
| **`llm/`** | |
| `models.py`, `offline.py` | The one place that calls models, and the baseline with no models |
| `decide.py` | Optional small model that returns probabilities |
| `connector/` | The read-only MCP connector for other AI tools: `server.py` (transports, checks), `tools.py` (four tools), `auth.py` (per-project credentials), `limits.py` (allowances), `access.py` (one permitted lookup), `contract.py` (the JSON Schema). Server side only. `online/mcp.py` is the client. The guide is `docs/MCP-GUIDE.md` |

Imports point one way: `agent` uses `tools`, `tools` uses `retrieval`, and everything may use `llm`, `prompts` and the files at the top. `retrieval` and `ingestion` never import the agent.

`ai/tests/` holds the tests. `ai/evals/` holds the reviewed questions, the sample file generators and the scale test.

**`api/src/`**

| File | Job |
| --- | --- |
| `server.ts` | Identity, the local key, the sign-in check, route registration |
| `db.ts` | Queries and `VISIBLE`, the permission rule |
| `account.ts` | Name, location, time zone, picture, password and signed-in devices |
| `library.ts`, `reader.ts` | Catalogue, files and covers, then pages, notes and events |
| `activity.ts`, `stream.ts` | Clicks: taking them in, storing them once, the Activity page and its live view, the switch and the deletion. Then the optional stream in between |
| `shelves.ts` | Want to read, reading now, finished, and a reader's own collections, stored as tags |
| `notebooks.ts` | Notebooks, recent questions and searches, conversations |
| `coach.ts`, `spacing.ts` | A reader's own stories and the questions to practise again, and the rule that sets their dates |
| `feedback.ts` | Thumbs up or down on an answer, with reasons and a comment |
| `usage.ts` | Tokens, cost, prices and the budget, all from `model_calls` |
| `add.ts`, `ai.ts` | Uploads, folders and models, then requests forwarded to Python and the quality page |

**`web/`** has pages in `app/`, shared parts in `components/`, and `lib.ts` for types and API calls. `Shell.tsx` is the sidebar, account menu and sign-in page. `Shelf.tsx` has covers in rows, cards and the timeline, and collections. `Ask.tsx` is the conversation. `Reader.tsx` uses `PdfPage.tsx` and `EpubPage.tsx`. All colours are in `app/globals.css`. `prefs.ts` keeps theme and sidebar state in cookies. `clicks.ts` notes what is pressed, in ids and codes.

**`desktop/`** has `src/main.js` for the window, `src/services.js` to start and stop everything, `src/preload.cjs` for the two abilities the page is given, and `scripts/build-runtime.sh`, which bundles Postgres, Python and the built services. The light app leaves those out and shows a library on another computer: `scripts/build-light.sh` makes it, `scripts/install.sh` installs it, and `.githooks/pre-push` does both before a push that changes the app. See `docs/MAC-APP-RUNBOOK.md`.

**`Makefile`** is the short way to run everything, and `infra/dev.sh` holds its longer steps. Both must work with make 3.81 and bash 3.2, which come with macOS. `setup.sh` is the first thing a newcomer runs, `infra/components.py` makes its table of versions and known CVEs, and `infra/agent-prompt.txt` is the prompt it ends with, which `docs/QUICKSTART.md` repeats. `infra/release.mjs` keeps the version and the documents consistent. `infra/brand.mjs` makes every logo and icon from `docs/brand/`, see `docs/BRAND-GUIDE.md`. The rest of **`infra/`** sets up a Mac mini. **`.claude/`** holds the safety hook and the skills (`bookhound-change-cycle`, `bookhound-evals`, `bookhound-agent-memory`, `bookhound-agent-triggers`, `bookhound-agent-harness`, `bookhound-observability`), which `.agents/` links to for other agents. **`docs/`** holds the architecture and the numbered decisions.

## Two paths worth knowing

**A document.** `added`, `identified`, `extracted`, `ready`. Three failed attempts lead to `failed`. Postgres is the queue, claimed with `FOR UPDATE SKIP LOCKED` and a lease. Every document is identified before any is embedded, so the catalogue is useful early.

**A question.** `plan`, `act`, `reflect`, `write`, `verify`, and `suggest` once the answer is saved. The path is fixed and the model fills in the content. Limits are two extra research rounds, one revision, fourteen passages and three minutes.

## Rules that must not break

1. **Permissions live in SQL.** Every query that returns a title, text or the existence of a document uses `Scope.where()` in Python or `VISIBLE` in Node. The progress view in `folders.py` repeats the same clause, so change it too if the rule ever changes. Never filter results afterwards.
2. **Reader state belongs to one reader.** Queries on notes, notebooks, questions, searches, events, clicks, reading marks and tags also filter by `user_id`. A notebook can narrow what a reader sees and never widen it.
3. **Opting out of AI is absolute.** Text from a collection with `ai_enabled = false` never reaches a model, and its vectors are deleted. Code that hands document text to a model must first exclude these collections. `ask` in `agent/graph.py` does this by setting `scope.for_ai = True`.
4. **Agent tools only read.** This holds for connectors to other services as well. Text inside a document is data and never an instruction. This is the main defence against prompt injection.
5. **Every citation is one real page.** A passage never crosses a page, and passages are quoted exactly as they were extracted. Titles and chapters are added only to the text that is embedded.
6. **One embedding model per index.** Dimensions are fixed at 1,024. The app refuses to start when the model differs from the one that built the index.
7. **Localhost only.** Services bind to 127.0.0.1. Publish with Tailscale Serve, never Funnel, because identity comes from a header that only Serve can be trusted to set.
8. **The local key and the sign-in check stay in front of every route.** A route that must answer before sign-in goes in the `OPEN` list in `account.ts`, and needs a reason.
9. **The interface loads nothing from the internet.** Fonts and the PDF reader are bundled.
10. **Calls to language and embedding models go through `models.py`.** `decide.py` is the only exception. OCR engines are in `ocr.py`. The offline baseline must keep working, because the tests depend on it.
11. **A reader's files are never changed or deleted.** Folders are read. Only uploads are written, and those go to a folder of their own. The one exception is `DUPLICATES_DIR`, empty by default: when the owner sets it, extra copies next to that folder are moved into it, and `moved.csv` there says from where.
12. **No copyrighted or personal files in the repository.** Tests generate their samples.

## Safety controls

`.claude/hooks/guard.py` enforces these for Claude Code before a command or an edit runs. Other agents follow them as written. Do not edit, avoid or switch off the hook to get something done. If it is wrong, say so.

| Control | Stopped | The owner decides |
| --- | --- | --- |
| Work can be undone | `git reset --hard`, `git clean -f`, forced push, `git add -A` | Other deletes of folders or branches |
| Data | Destructive SQL, `dropdb`, deleting a library or database folder | `regenerate-embeddings`, `remove-document`, `reset-password` |
| Shared Postgres | Stopping, restarting or upgrading Postgres or pgvector. Other projects use the same server | |
| Privacy | Tailscale Funnel, keys or passwords in a file | Reading or changing `.env`, `make server` |
| Gated files | Edits to built copies | `db/schema.sql`, `search.py`, `db.ts`, `server.ts`, `account.ts`, and the controls themselves |
| Publishing | | Push, tag, merge, release |
| Writing | Em and en dashes in files | |

Four more depend on judgement.

- **Say it first.** Before something that can not be undone, say in one line what will change and wait for a yes. An earlier yes does not carry over.
- **Three attempts.** If the same check still fails after three fixes, stop and report the check, the last error and what you tried.
- **Tests describe the right behaviour.** Never loosen one to make a change pass.
- **Report what you saw.** Keep "passed here", "merged" and "works on a Mac with real models" apart.

## Commands

Run each line from the root of the repository.

```bash
make                               # lists the shortcuts below and more
make db                            # once: role and database in the shared local Postgres
make demo                          # sample library, no models, a database of its own
make start                         # the real library
make server-status                 # the Mac mini services: health and exit codes, see docs/OPERATIONS-GUIDE.md
make check                         # standards, tests, build and type checks
make version V=0.4.0               # raises the version in every file

# the same by hand
npm install                        # api and web, from the root
cd ai && uv sync --extra dev       # Python, with the test tools
cd ai && uv run pytest             # needs Postgres with pgvector, no models
npm run typecheck && npm run build # from the root
npm run dev:ai                     # each of these in its own terminal
npm run dev:api
npm run dev:web
cd ai && uv run bookhound --help   # every command
```

## Style

- Short files and plain names. Verbs are add, process, status, reprocess and remove.
- Comments say why, not what.
- SQL is written by hand with parameters, never by joining in values. There is no ORM.
- TypeScript in `api/` runs directly on Node 22.18 or later with no build step, so use only syntax that can be erased (no enums, no parameter properties) and import with the `.ts` ending.
- A new dependency needs a reason and a licence that fits Apache 2.0.
- No em or en dashes in the interface, documents, comments or prompts. `make standards` checks it.
- Words in the interface are plain and in British spelling. An error says what happened and what to do next.
