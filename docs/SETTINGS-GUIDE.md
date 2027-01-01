# Settings: what goes in `.env`

Bookhound reads its settings from one file, `.env`, in the root folder of the repository. This page shows three complete samples, then every setting with an example.

**Your own `.env` is private.** It can hold a database password, keys and your address. Git ignores it. Never commit it, and never paste it into an issue or a chat. The file in the repository is [`.env.example`](../.env.example), which has safe values only.

## Start

```bash
make setup    # creates .env for this computer, if there is none
```

Rules for the file: one setting on each line, no spaces around `=`, and a comment on a line of its own. Put a value with spaces in quotes. Restart Bookhound after a change.

A setting that is not in your file has the default value from the tables below, so a short file is fine.

The name at the end of `DATABASE_URL` is yours to choose. The [operations guide](OPERATIONS-GUIDE.md) shows how to keep one database for the library and one for experiments, and how to rename.

## Three samples

### 1. On your own Mac

This is what `make setup` writes, without the comments. Everything stays on the computer.

```ini
DATABASE_URL=postgresql://bookhound:bookhound@127.0.0.1:5432/bookhound
DATA_DIR=/Users/you/.bookhound
LIBRARY_DIR=/Users/you/Books
MODEL_PROVIDER=openai_compatible
MODEL_BASE_URL=http://127.0.0.1:11434/v1
MODEL_API_KEY=ollama
CHAT_MODEL=qwen3.5:9b
VISION_MODEL=qwen3.5:9b
EMBED_BASE_URL=http://127.0.0.1:11434/v1
EMBED_MODEL=qwen3-embedding:0.6b
ALLOWED_USERS=
DEV_USER=local
```

### 2. To learn, with no models

Search, the library and the evals work. Answers come from a simple baseline. `make demo` does the same without a file.

```ini
DATABASE_URL=postgresql://bookhound:bookhound@127.0.0.1:5432/bookhound
DATA_DIR=/Users/you/.bookhound
LIBRARY_DIR=/Users/you/Bookhound/library-sample
MODEL_PROVIDER=offline
ALLOWED_USERS=
DEV_USER=you
```

### 3. As a server, with every part on

For a Mac mini on your own Tailscale network. Replace each value that starts with `your` or `you`. `infra/setup.sh` reads this file, so keep the quotes.

```ini
DATABASE_URL=postgresql://bookhound:your-long-password@127.0.0.1:5432/bookhound
DATA_DIR=/Users/you/.bookhound
LIBRARY_DIR=/Users/you/Books
DUPLICATES_DIR=/Users/you/Books/duplicate
MODEL_PROVIDER=openai_compatible
MODEL_BASE_URL=http://127.0.0.1:11434/v1
MODEL_API_KEY=ollama
CHAT_MODEL=qwen3.5:9b
VISION_MODEL=qwen3.5:9b
OCR_MODEL=glm-ocr
EMBED_BASE_URL=http://127.0.0.1:11434/v1
EMBED_MODEL=qwen3-embedding:0.6b
HOST_LABEL="the Mac mini"
ALLOWED_USERS=you@example.com
DEV_USER=
LANGFUSE_PUBLIC_KEY=pk-lf-your-public-key
LANGFUSE_SECRET_KEY=sk-lf-your-secret-key
LANGFUSE_BASE_URL=http://127.0.0.1:3100
TRACE_CONTENT=false
ONLINE_SEARCH=on
ONLINE_SOURCES=openlibrary,internet_archive
MCP_SERVER=on
MCP_USER=you@example.com
MCP_CLIENTS=your-project:the-64-character-hash-that-mcp-token-prints
```

## Every setting

### Your library

| Setting | Default | What it does |
| --- | --- | --- |
| `DATABASE_URL` | the local `bookhound` database | Where Postgres is: `postgresql://USER:PASSWORD@HOST:PORT/DATABASE` |
| `DATA_DIR` | `~/.bookhound` | Page images, covers and files that you drop in the window |
| `LIBRARY_DIR` | empty | One folder to add at the first start. The Add page adds more |
| `DUPLICATES_DIR` | empty | Extra copies of a book are moved here. Empty leaves every file where it is |
| `WEB_PORT`, `API_PORT`, `AI_PORT` | 3000, 4000, 8000 | For `make start`, when another program has the port |

### Models

| Setting | Default | What it does |
| --- | --- | --- |
| `MODEL_PROVIDER` | `openai_compatible` | `offline` uses no models at all |
| `MODEL_BASE_URL`, `MODEL_API_KEY` | Ollama on this computer, `ollama` | Any endpoint that speaks the OpenAI format. With one in the cloud, passages from your books are sent there |
| `CHAT_MODEL`, `VISION_MODEL` | `qwen3.5:9b` | Answers, and first pages that are hard to read |
| `REASONING_EFFORT` | `none` | Empty when the endpoint does not accept it |
| `EMBED_BASE_URL`, `EMBED_MODEL` | Ollama, `qwen3-embedding:0.6b` | Search by meaning. It has to give 1024 numbers. After a change, run `bookhound regenerate-embeddings` |
| `VISION_MODE` | `uncertain` | When the vision model looks at the first pages: `always`, `uncertain` or `off` |
| `OCR_MODEL` | empty | A second reader for scanned pages, such as `glm-ocr` |
| `MIN_SIMILARITY` | `0.5` | A match by meaning below this is dropped. The value fits the default embedding model, so measure again with `bookhound eval retrieval` after a change of model |
| `RERANK_MODEL` | empty | Reorders the best results, such as `BAAI/bge-reranker-v2-m3` |
| `JUDGE_MODEL` | empty | Reads finished answers when the computer is free, and says whether they are right. Best from another family than `CHAT_MODEL`, such as `gemma4:12b`. Results are on **Quality**, **Answers**. See [EVALUATION-PIPELINE-DESIGN.md](EVALUATION-PIPELINE-DESIGN.md) |
| `QUALITY_LEAVE_OUT` | empty | Times of test searches that the search figures on **Quality** leave out, such as `2026-01-31T08:00Z/2026-01-31T08:30Z`. Several are divided by a comma. The page says how many are left out, and nothing is deleted. It counts for searches only, not for answers |
| `ANSWER_MODE` | `blocks` | `blocks` gives each question the form that fits it, such as a table for a comparison or a list of books. `prose` writes running text only |
| `FOLLOW_UPS` | `on` | After an answer, suggests up to three questions to ask next. It is one more call to `CHAT_MODEL`, made after the answer is saved and shown |
| `PERSONALISE_ASK` | `off` | Lets each reader say how they like to be answered: about them, length, depth and their own wishes. It adds a page to the account menu. The check of an answer never sees it. Compare `bookhound eval answers` with and without `--profile` before you turn it on |
| `BOOKS_ONLY` | `off` | Turns away questions that no book can answer, such as a share price of yesterday, the weather, or a letter to write, before anything is searched. Fixed rules look first, then one short call to `CHAT_MODEL`. When that call fails, the question goes on as before |
| `FEATURE_WARMTH` | `off` | Shows a friendly line before each answer and one after it, now and then with the reader's name. Code picks them from fixed lines, so no model is asked and the answer stays the same. Needs `PERSONALISE_ASK`, where each reader can choose Off, Light or Warm |
| `FEATURE_PERSONA_AGENTS` | `off` | Adds two agents to the question box, called with **+** or by typing **@**. The executive advisor writes a short briefing for a decision and then asks what a CFO would ask. The interview coach answers in words to say aloud, asks a question back, marks the reply against the pages, and keeps questions and the reader's own stories on the page Practise. An answer takes one or two more calls to `CHAT_MODEL` than usual, and a marked reply takes two or three. Needs `ANSWER_MODE=blocks`. Run `bookhound eval coach` before you turn it on. Turned off again, nothing new is kept, and what was kept can still be read and deleted at `/practise` |
| `DECISION_MODEL`, `DECISION_BASE_URL`, `DECIDE_YES_AT`, `DECIDE_NO_AT` | off | A small model for yes or no steps. Measure it first with `bookhound eval decisions` |

### Who may use it

| Setting | Default | What it does |
| --- | --- | --- |
| `ALLOWED_USERS` | empty | Tailscale logins, with commas. The first one is the owner, who may add folders |
| `DEV_USER` | empty | Your name when there is no Tailscale, such as `local`. Leave it empty on a server |
| `HOST_LABEL` | empty | What the interface calls this computer, for a server |

### Optional parts

| Setting | Default | What it does |
| --- | --- | --- |
| `LANGFUSE_LINK` | empty | The address of your project in Langfuse, as your browser shows it, such as `http://localhost:3100/project/bookhound`. **Review answers** and the conversations on the Quality page then link each answer to its trace |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` | off | Traces of each AI step. See the [tracing guide](TRACING-GUIDE.md) |
| `TRACE_CONTENT` | `false` | `true` sends questions and passages to Langfuse too, and not only timings |
| `RECORD_CONVERSATIONS` | `off` | Records what each conversation with Ask searched, found, cited and sent out, and how it ended. Restart all services after a change. See the [guide to the record](CONVERSATION-RECORD-GUIDE.md) |
| `RECORD_KEEP_DAYS` | `0` | Deletes the details of that record after so many days. `0` keeps them for ever. What is deleted can not be brought back |
| `NATS_URL`, `NATS_TOKEN` | off | Clicks through an event stream. See the [clicks guide](CLICKSTREAM-GUIDE.md) |
| `ONLINE_SEARCH`, `ONLINE_SOURCES`, `ONLINE_CONTACT` | `off` | Finding books you do not have. See the [online search guide](ONLINE-SEARCH-GUIDE.md) |
| `WEB_SEARCH_MCP_URL`, `WEB_SEARCH_KEY`, `SEARXNG_URL` | empty | The web search of that page, through a server you run. Add `web` to `ONLINE_SOURCES` |
| `WEB_SEARCH_ENGINES` | `duckduckgo` | The search engines that web search may ask |
| `FIRECRAWL_MCP_URL`, `FIRECRAWL_API_KEY` | empty | Another web search for that page |
| `MCP_SERVER`, `MCP_USER`, `MCP_CLIENTS` | `off` | Read-only search for your other AI tools. See the [set-up runbook](MCP-SETUP-RUNBOOK.md) |
| `LOG_SEARCH`, `OPENSEARCH_URL`, `LOG_SEARCH_DAYS` | `off`, `http://127.0.0.1:9200`, `45` | Sends the service logs to OpenSearch for the Logs page, for the last 45 days. The server may be shared, so only Bookhound's own names are used. See the [logging guide](LOGGING-GUIDE.md) |
| `MCP_PORT`, `MCP_ALLOWED_HOSTS` | 8600, empty | Where the connector listens |
| `MCP_CALLS_PER_MINUTE`, `MCP_DAILY_TEXT_LIMIT` | 30, 100000 | How much one project may read |

### In the shell, not in the file

`LOG_FORMAT=text LOG_LEVEL=debug make start` shows readable and more detailed logs for one run.

## If it does not work

| You see | Do this |
| --- | --- |
| "The database ... is not set up on this server yet" | `make db` |
| "Port 3000 for the web app is used by ..." | Set another `WEB_PORT` |
| "Set DEV_USER=local in .env" | Do that when you use one computer without Tailscale |
| A new value has no effect | Restart Bookhound, and look for a second line with the same name. The last one counts |
