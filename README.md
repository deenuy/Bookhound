# Bookhound

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/bookhound-dark.png">
  <img src="docs/images/bookhound-light.png" alt="Bookhound, a hound reading over an open book" width="420">
</picture>

*Exploro.* I search it out.

Search, read and question your own library of PDFs, EPUBs, papers, articles, slides and saved email. Drop files in or point it at a folder. Bookhound works out what each file is, reads it, indexes it by words and by meaning, and answers questions with a citation to the exact page. Models run on your computer through Ollama.

It is also meant as a readable example of agentic search. When a document can not be found, it shows which stage lost it and why.

```
bookhound/
  web/       Next.js. The pages you see. No business logic
  api/       Node and Fastify. Who you are, permissions, library, shelves
  ai/        Python. Everything intelligent
    bookhound/
      agent/       the LangGraph agent: graph, steps, state
      prompts/     what the model is told, one file for each version
      tools/       what the agent may use, one file for each tool
      retrieval/   search, diagnosis of a miss, recommendations
      ingestion/   from a file to passages that can be searched
      llm/         every call to a model, and the offline baseline
    tests/       the Python tests
    evals/       reviewed questions and sample file generators
  db/        schema.sql, the whole data model in one file
  desktop/   Electron. Wraps all of the above into a Mac app
  infra/     dev.sh behind the Makefile, release script, Mac mini setup
  docs/      ARCHITECTURE.md, DECISIONS.md, and guides to services, search, clicks, traces, evals, logs and the MCP connector
  .claude/   safety hook and the change cycle skill
```

**Status:** version 0.3.0, early. The server side runs on a Mac mini, and the tests run on Linux. The Mac app has had little testing. Reports are welcome.

## Quick start on a Mac

```bash
make tools    # once: installs what is missing through Homebrew
make db       # once: adds a bookhound role and database to your Postgres
make demo     # a sample library with no models, on http://localhost:3000
make start    # your own library. The first run creates .env
make models   # downloads the models, or use the Add page
```

Run `make` to see every command. Bookhound shares the Postgres server that is already on the computer and only touches databases whose name starts with `bookhound`. Ctrl-C stops the services and leaves Postgres running. If a port is taken, choose another with `WEB_PORT`, `API_PORT` or `AI_PORT` in `.env`.

## Build the Mac app

You need Xcode command line tools, Node 22.18 or later, and uv.

```bash
cd desktop
npm ci
npm run runtime     # collects Postgres, pgvector, Python and the built services
npm start           # runs it without packaging
npm run pack        # makes dist/mac-arm64/Bookhound.app for this computer
```

Install [Ollama](https://ollama.com/download) as well. The Add page downloads the models. The app uses `qwen3.5:9b` with 16 GB of memory or more and `qwen3.5:4b` below that. To give the app to other people it has to be signed and notarised, which needs an Apple Developer account. `.github/workflows/release-mac.yml` does this when the secrets are set.

## Try it without any models

This uses a sample library and a deterministic baseline. You need Postgres with pgvector, Node 22.18 or later, and uv.

```bash
cp .env.example .env
# In .env set MODEL_PROVIDER=offline, DEV_USER=you, ALLOWED_USERS= (empty),
# LIBRARY_DIR to the full path of library-sample, and DATA_DIR to any folder
npm install
cd ai && uv sync --extra dev
uv run python evals/make_samples.py ../library-sample
uv run bookhound add-documents
uv run bookhound set-collection "Client matters" --no-ai      # shows what opting out of AI does
uv run bookhound process-documents && uv run bookhound build-search-index
uv run bookhound eval retrieval && uv run bookhound eval answers
```

One sample file is a scan. It is read with OCR on a Mac or where Tesseract is installed, and reported otherwise.

Then run `npm run dev:ai`, `npm run dev:api` and `npm run dev:web` in three terminals and open http://localhost:3000.

## Run it as a server on a Mac mini

```bash
infra/setup.sh     # creates .env and stops so you can edit it
infra/setup.sh     # installs Postgres, the models, the services and Tailscale Serve
```

Turn on HTTPS certificates in the Tailscale admin console first. The app is then at `https://<machine>.<tailnet>.ts.net`. Add your folders on the Add page.

Memory guide for the default models: about 6.6 GB for chat and vision and 1 GB for embeddings, plus context. A decision model is optional and off by default. It adds about 4.5 GB and needs Ollama 0.35 or later.

## Load the real library

Start small. Measure on your own files before committing the machine for days.

```bash
cd ai
uv run bookhound add-documents                    # hashes everything and removes duplicates
uv run bookhound process-documents --limit 600    # time this
uv run bookhound status
```

The worker started by `services.sh` identifies every file first, so the catalogue is useful long before embedding ends. When `status` shows most documents ready, run `uv run bookhound build-search-index` once.

Moving from the offline baseline to real models needs `uv run bookhound regenerate-embeddings`. The app refuses to mix the two.

## Use your library from other AI tools

Bookhound has a read-only MCP connector. Claude Code, Claude Desktop, an agent framework or a script can find books by title, author or topic, search inside them, and cite the page. It is off until you turn it on, it listens on your computer only, and each project has a token of its own that you can withdraw.

- **Set it up:** [docs/MCP-SETUP-RUNBOOK.md](docs/MCP-SETUP-RUNBOOK.md), step by step from a fresh clone
- **Connect a project to it:** [docs/MCP-CLIENT-RUNBOOK.md](docs/MCP-CLIENT-RUNBOOK.md), with examples and a prompt for a coding agent
- **Inputs and outputs:** [docs/mcp-connector.schema.json](docs/mcp-connector.schema.json)
- **Design and security:** [docs/MCP-GUIDE.md](docs/MCP-GUIDE.md)

## Guides

| Guide | What it covers |
| --- | --- |
| [Architecture](docs/ARCHITECTURE.md), [Decisions](docs/DECISIONS.md) | How it is built, and why |
| [Operations](docs/OPERATIONS-GUIDE.md), [Services](docs/SERVICES-GUIDE.md), [Logging](docs/LOGGING-GUIDE.md) | Running it, checking it, and finding out what went wrong |
| [Tracing](docs/TRACING-GUIDE.md), [Evals](docs/EVALS-GUIDE.md), [Eval runbook](docs/AI-EVAL-RUNBOOK.md) | Following each AI step, and measuring the answers |
| [Clicks and reviews](docs/CLICKSTREAM-GUIDE.md), [Notifications](docs/NOTIFICATIONS-GUIDE.md), [Online search](docs/ONLINE-SEARCH-GUIDE.md) | How these features work |

## Commands

| Command | What it does |
| --- | --- |
| `add-folder PATH` | Adds a folder that the worker watches |
| `add-documents` | Finds new, changed and moved files once |
| `process-documents` | Identifies, extracts and embeds what is waiting |
| `status`, `retry-failed` | Shows stages and common errors, queues failures again |
| `redraw-covers` | Makes every cover again after a design change, without processing the documents |
| `reprocess-document`, `remove-document` | One document by id |
| `set-collection NAME --members a,b --no-ai` | Who can see a folder and whether AI may process it |
| `build-search-index`, `regenerate-embeddings` | Vector index and model changes |
| `eval retrieval --gate` | Keyword, meaning and hybrid on the same questions, fails if hybrid got worse |
| `eval answers` | End to end, with the first component that broke for each failure. `--prompt write=v2` tries another prompt |
| `eval decisions` | Calibration of the decision model and the thresholds it has earned |
| `eval reports` | Replays "can't find it" reports and closes the fixed ones |
| `reset-password LOGIN` | Removes a forgotten sign-in password |
| `eval draft` | Drafts questions for you to review |

Back up with `pg_dump bookhound`. Notes and highlights exist only in the database.

## Account and sign-in

Bookhound knows who you are from your Mac account, or from Tailscale when it runs as a server. On the Account page you can change your name and picture, choose light or dark, and set a password. With a password, every new device has to sign in, and signs out after 30 days. The password keeps other people who use the device out. It does not encrypt the files or the database.

If you forget it, quit the app and run this on the same computer. It removes the password and changes nothing else.

```bash
open -a Bookhound --env BOOKHOUND_RESET_PASSWORD=1        # Mac app
cd ai && uv run bookhound reset-password you@example.com  # server
```

## Contributing and licence

[ROADMAP.md](ROADMAP.md) says what comes next and [CHANGELOG.md](CHANGELOG.md) what has changed. To help, start with [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). For questions see [SUPPORT.md](SUPPORT.md), and report security problems as [SECURITY.md](SECURITY.md) describes.

Bookhound is available under the [Apache License 2.0](LICENSE). Models are downloaded separately and have their own licences.

This project is not connected to the BookHound bookstore software or to other products with a similar name.
