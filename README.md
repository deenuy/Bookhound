# Bookhound

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/bookhound-dark.svg">
  <img src="docs/images/bookhound-light.svg" alt="Bookhound, a hound reading over an open book" width="420">
</picture>

**Finds the right data in your own books and documents.** *Exploro.* I search it out.

[![Tests](https://github.com/deenuy/Bookhound/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/deenuy/Bookhound/actions/workflows/test.yml)
[![Security scan](https://github.com/deenuy/Bookhound/actions/workflows/security.yml/badge.svg?branch=main)](https://github.com/deenuy/Bookhound/actions/workflows/security.yml)
[![Release version](https://img.shields.io/github/package-json/v/deenuy/Bookhound?label=release&color=0B57D0)](CHANGELOG.md)
[![Known CVEs in the packages: critical, high, medium, low](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdeenuy%2FBookhound%2Fbadges%2Fcve.json)](https://github.com/deenuy/Bookhound/actions/workflows/security.yml)
[![Licence: Apache 2.0](https://img.shields.io/badge/licence-Apache_2.0-blue)](LICENSE)

Bookhound is a private search engine and research assistant for your own books and papers. Drop in PDFs, EPUBs, articles or saved email. It works out what each file is, reads it, indexes it by words and by meaning, and answers questions with a citation to the exact page. The models run on your computer through Ollama, so your library stays with you.

It is also built for learning. Search, an LLM agent, recommendations and evals work together here in code that is short enough to read, and you can change one part and measure what happened.

**Status:** version 0.16.2, early. The server side runs on a Mac mini, and the tests run on Linux. The Mac app has had little testing. Reports are welcome.

[Start here](#start-here) · [What it does](#what-it-does) · [Stack](#the-stack) · [Structure](#project-structure) · [Prerequisites](#prerequisites) · [Clone and start](#clone-and-start) · [Add your files](#add-your-files-and-use-them) · [Learn and practise](#learn-and-practise) · [Other AI tools](#use-your-library-from-other-ai-tools) · [Guides](#guides) · [Security](#security) · [Credits](#credits)

## Start here

```bash
git clone https://github.com/deenuy/Bookhound.git && cd Bookhound && ./setup.sh --demo
```

It shows every part with its version and known CVEs, asks once, installs one part after the other, checks that the database, the vector store, ingestion, search and answers work, and opens a sample library. No models are downloaded.

| Runbook | What you get |
| --- | --- |
| **[Quickstart](docs/QUICKSTART.md)** | From nothing to a running app, what to do when a step fails, and a prompt that lets a coding agent do it |
| **[Architecture in pictures](docs/ARCHITECTURE-AT-A-GLANCE.md)** | The parts, the three paths through them, and where to start reading the code |
| **[Add documents](docs/ADD-DOCUMENTS-RUNBOOK.md)** | Three ways to add your books, how to check that they arrived, and what to do when they did not |

![Browser to web to API to AI service. The worker reads files from your folder. All of them share one PostgreSQL with pgvector, and Ollama runs the models](docs/images/architecture.svg)

Want to change something? [CONTRIBUTING.md](CONTRIBUTING.md) has the first steps.

## What it does

![Search results for a question about rank fusion. Each result shows its page, the matched words and why it was found](docs/images/search.jpg)

*The sample library from `make demo`. Every result says which words matched and whether it is close in meaning.*

- **Search** by exact words, by meaning, or both, with the reason for each result.
- **Ask** a question. An agent plans, searches, reads, writes an answer with page citations, and checks each statement against the passage it cites.
- **Read** in the browser, with highlights, notes and notebooks.
- **Suggest** what to read next, and say why.
- **Explain a miss.** Name a book that search did not find, and it shows which step lost it.
- **Measure itself.** Evals, answer reviews and traces show what is good and what broke first.

## The stack

| Part | Built with | What it does |
| --- | --- | --- |
| Web | Next.js, React, TypeScript, PDF.js | The pages you see |
| API | Node, Fastify, TypeScript | Identity, permissions, library, notes, clicks |
| AI service | Python, FastAPI, LangGraph | Ingestion, search, the agent, recommendations, evals |
| Database | PostgreSQL with pgvector | Documents, full-text index, vectors, the work queue and events, in one place |
| Models | Ollama, or any OpenAI-compatible endpoint | Chat, vision and embeddings. Qwen models by default |
| Reading files | pypdfium2, Beautiful Soup, macOS text recognition or Tesseract, Docling as an option | Text and covers from PDFs, EPUBs and scans |
| Ranking | Reciprocal rank fusion, with an optional cross-encoder from sentence-transformers | Joins the two searches into one list |
| Traces | Langfuse, optional | Every AI step, with timings and scores |
| Event stream | NATS JetStream, optional | Clicks as a stream. Without it they go straight to Postgres |
| For other AI tools | Model Context Protocol (MCP) | Read-only search for Claude Code, agents and scripts |
| Mac app | Electron | All of the above in one window |
| Tools | uv, npm, make, pytest, GitHub Actions | Packages, commands and tests |

```mermaid
flowchart LR
  you[Browser or Mac app] --> web[Web: Next.js]
  web --> api[API: Fastify]
  api --> ai[AI service: FastAPI and LangGraph]
  api --> db[(PostgreSQL and pgvector)]
  ai --> db
  ai --> models[Ollama models]
  worker[Worker: reads and indexes files] --> db
  worker --> models
  tools[Other AI tools] -->|MCP, read only| db
  ai -.-> traces[Langfuse, optional]
```

## Project structure

```
bookhound/
  web/       Next.js. The pages you see. No business logic
    app/         one folder for each page: search, library, read, add, quality, activity
    components/  shared parts
  api/       Node and Fastify. Who you are, permissions, library, shelves
    src/         one file for each area, with its routes
    test/        the API tests
  ai/        Python. Everything intelligent
    bookhound/
      ingestion/   from a file to passages that can be searched
      retrieval/   search, diagnosis of a miss, recommendations, trends
      agent/       the LangGraph agent: graph, steps, state
      tools/       what the agent may use, one file for each tool
      prompts/     what the model is told, one file for each version
      llm/         every call to a model, and the offline baseline
      online/      finding books you do not have yet
      connector/   the MCP connector for other AI tools
      evals.py     how good is it?
    tests/       the Python tests
    evals/       reviewed questions and sample file generators
  db/        schema.sql, the whole data model in one file
  desktop/   Electron. Wraps all of the above into a Mac app
  infra/     dev.sh behind the Makefile, release script, Mac mini setup
  docs/      architecture, decisions, guides and runbooks
  .claude/   safety hook and the change cycle skill
```

The repository holds code and made-up sample questions only. Your files, the database, `.env` and the logs stay on your computer, and `.gitignore` keeps them out of git.

## Prerequisites

The starter script checks all of this and offers to install what is missing. You do not have to install anything by hand.

| What | Version | What it is for | Needed for the demo |
| --- | --- | --- | --- |
| macOS, Ubuntu or Debian, or Windows with WSL 2 | Windows 10 version 2004 or later | On Windows, Bookhound runs in the Linux that Windows offers, and you use it in your normal browser | Yes |
| [Git](https://git-scm.com) and make | Any recent one | Getting the code, and short commands | Yes |
| [Homebrew](https://brew.sh) | Any recent one | Mac only. It installs the rest. Install it yourself first | Yes |
| [Node.js](https://nodejs.org) | 22.18 or later, 24 is used here | The web app and the API | Yes |
| [uv](https://docs.astral.sh/uv/) | Any recent one | The AI service. It brings its own Python 3.12 or later, so you need no Python | Yes |
| [PostgreSQL](https://www.postgresql.org) | 17 is tested | Documents, full-text index, vectors and the work queue | Yes |
| [pgvector](https://github.com/pgvector/pgvector) | 0.7 or later | Search by meaning, inside PostgreSQL | Yes |
| [Ollama](https://ollama.com) | A recent one | Runs the open models on your computer | No |
| [Tesseract](https://github.com/tesseract-ocr/tesseract) | Any | Linux only, for scanned pages. A Mac uses its own text recognition | One sample file |

**Memory and disk.** The demo runs on an ordinary laptop and needs about 3 GB of disk. With real models, 16 GB of memory is comfortable. With less, a smaller chat model is chosen. The models take about 10 GB of disk.

**Optional, and never installed for you:** [Langfuse](https://langfuse.com) for traces ([guide](docs/TRACING-GUIDE.md)), [OpenSearch](https://opensearch.org) for the log search ([guide](docs/LOGGING-GUIDE.md)), [NATS](https://nats.io) for a stream of clicks ([guide](docs/CLICKSTREAM-GUIDE.md)), [Tailscale](https://tailscale.com) to reach a home server, and the Xcode command line tools for the Mac app.

## Clone and start

**macOS, Ubuntu or Debian**

```bash
git clone https://github.com/deenuy/Bookhound.git
cd Bookhound
./setup.sh --demo     # sets up, then opens a sample library on http://localhost:3000
```

**Windows**, in PowerShell:

```powershell
git clone https://github.com/deenuy/Bookhound.git
cd Bookhound
powershell -ExecutionPolicy Bypass -File setup.ps1 -Demo
```

The first time, Windows may have to turn on its Linux and restart. Run the last line again after that.

| Option | What it does |
| --- | --- |
| `./setup.sh --check` or `setup.ps1 -Check` | Shows the parts, their versions, their known CVEs and the steps, and changes nothing. On Windows, only what is there |
| `--demo` or `-Demo` | A sample library, without Ollama and without models |
| No option | Sets up for your own library, with Ollama |
| `--models` or `-Models` | The same, and downloads the models, several GB |

The script asks before it installs or starts anything, removes nothing, and is safe to run again. The [quickstart](docs/QUICKSTART.md) explains each step. **How well it is tested:** each change to it runs on an empty Ubuntu and on a Mac without PostgreSQL. On Windows only the start of the script is tested so far, so please [tell us](https://github.com/deenuy/Bookhound/issues) how it went.

The demo needs no download of models and has a database of its own, so it is the quickest look around. Ctrl-C stops it, and `make demo` starts it again. When you want your own library and real models:

```bash
make models   # downloads the models, several GB. The Add page can do it too
make start    # your own library, on http://localhost:3000
```

| When | Command |
| --- | --- |
| You want proof that all of it works | `make verify` reads sample documents in, searches them and asks a question. `MODELS=1` also tries your models |
| Something is broken, or a big update came in | `make clean-start` removes the build output and every package, installs them again and starts. It keeps `.env`, the database and your library |
| You want to know about known vulnerabilities | `make audit` checks the Node and Python packages and changes nothing |
| Some have a fix | `make audit-fix`, then `make check`. `make audit-fix FORCE=1` updates every package to the newest version the project allows |
| You forgot a command | `make` lists them all |

Bookhound shares the Postgres server that is already on the computer and only touches databases whose name starts with `bookhound`. Settings are in `.env`, which `make setup` creates from [.env.example](.env.example). The [settings guide](docs/SETTINGS-GUIDE.md) explains each one, with three complete samples. Your `.env` stays on your computer.

### By hand

The same sample library without `make` and without the script, on any system with the prerequisites.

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

## Add your files and use them

1. **Open Add documents.** Drop files or whole folders anywhere in the window, or press **Choose files** or **Choose a folder**. PDF, EPUB, text, Markdown, web pages and saved email (`.eml`) work. In a terminal: `make add FOLDER="/path/to/books"`.
2. **Watch the progress.** Each file goes through four stages: found, identified, text read, ready. You can find a book by title, author and topic once it is identified, and search inside it once it is ready. A large library takes hours or days, and you can use it meanwhile.
3. **Search.** Type a few words, then switch between **Both**, **Exact words** and **Meaning** to see how each one finds different pages. Quotation marks, `OR` and a leading minus work too.
4. **Ask.** Write a full question. The answer cites the page for each statement, and a click opens it. Copy it, open its sources, say whether it was good, or press one of the questions to ask next.
5. **Read.** Highlight, take notes, and collect books in notebooks. **Read next** on the home page fills in as you read.
6. **Trace a miss.** Under the search results, name a book you expected. Bookhound shows which step lost it, with the numbers.

Dropped files are copied, and a folder you choose is only read. Your originals are never changed. Only add files that you may use, and keep a folder away from the models with `bookhound set-collection NAME --no-ai`.

## Learn and practise

The code is laid out so that one idea is in one place. Pick a track, read the file, change one thing, and measure it.

### Prepare a practice library

`make demo` makes a small library of made-up documents, with reviewed questions about them. Run it once and stop it with Ctrl-C when it says it is ready. Then point a terminal at that library:

```bash
cd ai
export DATABASE_URL=postgresql://bookhound:bookhound@127.0.0.1:5432/bookhound_demo
export DATA_DIR="$PWD/../.dev/demo" MODEL_PROVIDER=offline MIN_SIMILARITY=0.2
uv run bookhound process-documents    # finishes what the demo had not read yet
uv run bookhound eval retrieval       # your starting numbers
```

The offline baseline needs no models and gives the same result every time, which makes it good for a first change. Its vectors are simple, so search by meaning looks weaker than it is. For real results use your own library with `make start`, and write questions about it: `uv run bookhound eval draft` drafts them for you to review.

### AI search

| Try this | Where | See the effect |
| --- | --- | --- |
| Compare words, meaning and both on the same questions | `retrieval/search.py` | `uv run bookhound eval retrieval` |
| Change how the two lists are joined: `RRF_K`, `CANDIDATES` | `retrieval/search.py`, `fuse` | The same command, before and after |
| Change how text is cut into passages | `ingestion/passages.py`, `split_page` | `uv run bookhound reprocess-document ID`, then the eval |
| Add a reranker | `uv sync --extra rerank`, `RERANK_MODEL` in `.env` | The eval, and the time each search takes |
| Try another embedding model | `EMBED_MODEL` in `.env` | `uv run bookhound regenerate-embeddings`, then the eval |
| Find out why a book was missed | `retrieval/diagnose.py` | **Trace it** on the search page |

### LLMs and agents

These need a chat model, so use your own library.

| Try this | Where | See the effect |
| --- | --- | --- |
| Follow guard, author, plan, act, reflect, write and verify | `agent/graph.py`, `agent/nodes.py` | `uv run bookhound draw-graphs` draws every graph |
| Write a second version of a prompt | Copy `prompts/write/v1.md` to `v2.md` | `uv run bookhound eval answers --prompt write=v2` |
| Give the agent another read-only tool | `tools/` | Ask a question that needs it |
| Compare two chat models | `CHAT_MODEL` in `.env` | `uv run bookhound eval answers` |
| Compare typed answers with running text on the screen | `agent/kinds.py`, `agent/blocks.py` | `make eval-visual-ab`, see [its guide](evals/visual_ab/README.md) |
| See how big the library is, the pipeline at work and the state of each book | **Ingestion** | [Ingestion runbook](docs/INGESTION-RUNBOOK.md) |
| See tokens and cost, and set a budget | **AI usage** | [Usage guide](docs/USAGE-GUIDE.md) |
| Watch each step, its input and its time | `tracing.py` | [Tracing guide](docs/TRACING-GUIDE.md), with Langfuse |
| Learn error analysis on real answers | **Quality**, then **Review answers** | [Eval runbook](docs/AI-EVAL-RUNBOOK.md) |
| Check the checker against your own labels | `evals.py` | `uv run bookhound eval checker` |

### Recommendations

The recommender has the usual three stages: gather candidates, score them, diversify. With one reader there are no similar users to learn from, so it works from content, reading sessions, questions and clicks.

| Try this | Where | See the effect |
| --- | --- | --- |
| Change the weight of each source | `retrieval/recommend.py`, `WEIGHTS` | **Read next** on the home page, with its reason |
| Trade relevance for variety | `retrieval/recommend.py`, `RELEVANCE` | The mix of subjects in the list |
| Add a source of candidates | A new function in `GENERATORS`, and its weight | The reasons shown |
| Follow a click from the page to a suggestion | `web/clicks.ts`, `api/src/activity.ts`, `retrieval/trending.py` | **Activity**, and the [clicks guide](docs/CLICKSTREAM-GUIDE.md) |
| Replay your past: would it have suggested what you opened? | `evals.py`, `recommendations` | `uv run bookhound eval recommendations LOGIN`, after at least 20 opened books |
| Train a ranker on what was shown and what was opened | The `events` table | Compare it with the weights by the same replay |

`LOGIN` is the reader's name: `local` when you use `make start`.

**A first hour:** start the demo and search with each of the three modes. Read `retrieval/search.py`. Run the eval, change `RRF_K` from 60 to 5 and run it again: `recall@5` of the hybrid search falls, and the command names the question that is now missed. Then trace a book that a search did not find.

## Use your library from other AI tools

Bookhound has a read-only MCP connector. Claude Code, Claude Desktop, an agent framework or a script can find books by title, author or topic, search inside them, and cite the page. It is off until you turn it on, it listens on your computer only, and each project has a token of its own that you can withdraw.

- **Set it up:** [docs/MCP-SETUP-RUNBOOK.md](docs/MCP-SETUP-RUNBOOK.md), step by step from a fresh clone
- **Connect a project to it:** [docs/MCP-CLIENT-RUNBOOK.md](docs/MCP-CLIENT-RUNBOOK.md), with examples and a prompt for a coding agent
- **Inputs and outputs:** [docs/mcp-connector.schema.json](docs/mcp-connector.schema.json)
- **Design and security:** [docs/MCP-GUIDE.md](docs/MCP-GUIDE.md)

## Guides

| Guide | What it covers |
| --- | --- |
| [Quickstart](docs/QUICKSTART.md), [Architecture in pictures](docs/ARCHITECTURE-AT-A-GLANCE.md), [Add documents](docs/ADD-DOCUMENTS-RUNBOOK.md) | The three to begin with |
| [Product requirements](docs/PRD.md) | What a feature must do, and how to tell that it does |
| [Architecture](docs/ARCHITECTURE.md), [Decisions](docs/DECISIONS.md) | How it is built, and why |
| [Settings](docs/SETTINGS-GUIDE.md), [Reading a library in](docs/INGESTION-RUNBOOK.md), [Operations](docs/OPERATIONS-GUIDE.md), [Mac app](docs/MAC-APP-RUNBOOK.md), [Brand](docs/BRAND-GUIDE.md), [Services](docs/SERVICES-GUIDE.md), [Logging](docs/LOGGING-GUIDE.md) | Running it, checking it, and finding out what went wrong |
| [Record of conversations](docs/CONVERSATION-RECORD-GUIDE.md) | What each conversation searched, found, cited and sent out |
| [Tracing](docs/TRACING-GUIDE.md), [Evals](docs/EVALS-GUIDE.md), [Eval runbook](docs/AI-EVAL-RUNBOOK.md) | Following each AI step, and measuring the answers |
| [Clicks and reviews](docs/CLICKSTREAM-GUIDE.md), [Notifications](docs/NOTIFICATIONS-GUIDE.md), [Online search](docs/ONLINE-SEARCH-GUIDE.md) | How these features work |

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

## Run it as a server on a Mac mini

```bash
infra/setup.sh     # creates .env and stops so you can edit it
infra/setup.sh     # installs Postgres, the models, the services and Tailscale Serve
```

Turn on HTTPS certificates in the Tailscale admin console first. The app is then at `https://<machine>.<tailnet>.ts.net`. Add your folders on the Add page.

Memory guide for the default models: about 6.6 GB for chat and vision and 1 GB for embeddings, plus context. A decision model is optional and off by default. It adds about 4.5 GB and needs Ollama 0.35 or later.

## Build the Mac app

**To show a library that runs on another computer**, such as the Mac mini above, use the light app. It holds no database and no models:

```bash
make mac-app-deploy SERVER=https://<machine>.<tailnet>.ts.net
make mac-app-on-push      # rebuild it before each push that changes it
```

The [Mac app runbook](docs/MAC-APP-RUNBOOK.md) explains how it is updated, how to go back, and what is checked.

**To keep the library on this Mac**, build the full app. You need Xcode command line tools, Node 22.18 or later, and uv.

```bash
cd desktop
npm ci
npm run runtime     # collects Postgres, pgvector, Python and the built services
npm start           # runs it without packaging
npm run pack        # makes dist/mac-arm64/Bookhound.app for this computer
```

Install [Ollama](https://ollama.com/download) as well. The Add page downloads the models. The app uses `qwen3.5:9b` with 16 GB of memory or more and `qwen3.5:4b` below that. To give the app to other people it has to be signed and notarised, which needs an Apple Developer account. `.github/workflows/release-mac.yml`, started by hand, does this when the secrets are set.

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

Bookhound knows who you are from your Mac account, or from Tailscale when it runs as a server. On the Account page you can change your name, location, time zone and picture, choose light or dark, set a password, and sign out your other devices. With a password, every new device has to sign in, and signs out after 30 days. The password keeps other people who use the device out. It does not encrypt the files or the database.

If you forget it, quit the app and run this on the same computer. It removes the password and changes nothing else.

```bash
open -a Bookhound --env BOOKHOUND_RESET_PASSWORD=1        # Mac app
cd ai && uv run bookhound reset-password you@example.com  # server
```

## Security

The **Security scan** badge at the top is live. GitHub checks every Node and Python package against the known advisories each day and on every change. Open the badge and then the newest run to see the table. `make audit` prints the same one on your computer.

| Part | Fails the scan when |
| --- | --- |
| Web, API, AI service, and what ships in the Mac app | A package has any known vulnerability that has not been reviewed |
| Tools that only build the Mac app | Never. They are shown in the table and are not part of what you run |

An advisory with no fix, in code that Bookhound does not use, can be accepted with a written reason in [infra/audit.py](infra/audit.py), and the table keeps showing it. The scan covers packages only. It does not cover Postgres, Ollama or your operating system, which the [Services page](docs/SERVICES-GUIDE.md) reports on. To report a problem, see [SECURITY.md](SECURITY.md).

## Credits

Bookhound was created and is maintained by **Deenu Gengiti** ([@deenuy](https://github.com/deenuy)). [AUTHORS.md](AUTHORS.md) lists everyone who has contributed.

You are welcome to use, change and share it under the Apache License 2.0. When you pass on the code or a changed version, the licence asks you to keep the copyright notices and the [NOTICE](NOTICE) file, and to say which files you changed.

A request beyond the licence: if Bookhound helps your project, course, article, talk or video, please give clear credit where people will see it, for example:

> Built with [Bookhound](https://github.com/deenuy/Bookhound) by Deenu Gengiti.

For a paper or a report, use "Cite this repository" on the GitHub page, which reads [CITATION.cff](CITATION.cff).

## Contributing and licence

[ROADMAP.md](ROADMAP.md) says what comes next and [CHANGELOG.md](CHANGELOG.md) what has changed. To help, start with [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). For questions see [SUPPORT.md](SUPPORT.md), and report security problems as [SECURITY.md](SECURITY.md) describes.

Bookhound is available under the [Apache License 2.0](LICENSE). Models are downloaded separately and have their own licences.

This project is not connected to the BookHound bookstore software or to other products with a similar name.
