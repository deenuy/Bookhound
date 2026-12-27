# Architecture

## The system on one page

```mermaid
flowchart LR
  B[Browser on the tailnet] -->|HTTPS| T[Tailscale Serve]
  T -->|adds the user's login| W[web: Next.js]
  W --> A[api: Node]
  A -->|reader state, files| P[(Postgres and pgvector)]
  A -->|verified user| Q[ai: FastAPI]
  Q --> P
  Q --> O[Ollama: chat, vision, embeddings, decisions]
  Q -.-> L[Langfuse, optional]
  K[worker] --> P
  K --> O
  K --> F[Library folder]
```

The desktop app runs the same processes on one computer, without Tailscale. See the end of this page.

Four processes and one database. Only Tailscale can reach the web process from outside, and everything else listens on localhost.

## Ingestion (`ingestion/`)

```mermaid
flowchart LR
  a[added] --> i[identified] --> e[extracted] --> r[ready]
  i -. three failed attempts .-> f[failed]
```

1. **Add.** Folders are chosen in the app and scanned again every ten minutes. Dropped files are copied to a folder of their own. Identity is the hash of the content, so a renamed or copied file is not processed twice. The top-level folder becomes the collection.
2. **Identify.** The first three pages are rendered as images. Rules look for signals such as an ISBN, an arXiv number or an abstract. If they are not sure, a decision model reads the text. If that is not sure either, the vision model looks at the images. The evidence is stored and shown, and a reader's correction always wins.
3. **Extract.** The text layer is read directly. Files whose pages are mostly pictures go to OCR: Docling if installed, then the text recognition built into macOS, then Tesseract. An EPUB is split into pages at its own chapter and paragraph boundaries. Repeated headers and footers are removed.
4. **Embed.** Each passage is embedded together with its title and chapter, because a passage that begins with "this method" means nothing alone. The stored text is unchanged, so quotations stay exact.

Postgres is the queue. A worker takes a document with `FOR UPDATE SKIP LOCKED` and a lease, so a crash releases the work after a timeout. Every document is identified before any is embedded.

## Search (`retrieval/search.py`)

Keyword search and vector search each return up to 60 passages. Reciprocal rank fusion merges them by position, because their scores are on different scales. An optional cross-encoder reorders the top 30. No document may fill the page with more than three passages.

Details that matter in use:

- Permissions are part of the SQL in both searches. Filtering afterwards returns short lists and can leak that something exists.
- pgvector continues scanning when the filter removes candidates. See the measurement below.
- A meaning match below a similarity floor is dropped. Without it, vector search always returns something and the zero result rate means nothing.
- Quotes, `OR` and a leading minus switch meaning off. Someone who types them wants exactly that.
- Every result says which words matched, or that it matched by meaning only.

## The agent (`agent/`, `tools/`)

```mermaid
flowchart LR
  plan --> act --> reflect
  reflect -->|gaps| act
  reflect -->|enough| write --> verify
  verify -->|unsupported claims| write
  verify --> done
```

| Pattern | Where |
| --- | --- |
| Planning | `plan` splits the question into parts and chooses tools |
| Tool use | `act` runs read-only tools inside the reader's permissions |
| Reflection | `reflect` looks for gaps, `verify` checks each claim against the passage it cites |
| Specialised roles | Planner, researcher, writer and checker each have their own prompt and their own eval |

The path is fixed and the model fills in the content. Limits are two extra research rounds, one revision, fourteen passages and three minutes.

**Memory**

| Kind | Where |
| --- | --- |
| Working | The graph state: question, plan, evidence, queries already tried |
| Conversation | The last two turns, used to rewrite a follow-up so it stands alone |
| Episodic | `recall_answers` searches the reader's past questions. It returns notes that cannot be cited |
| Semantic | The library itself |
| Preference | The event log behind recommendations |

**When a part fails.** A bad plan falls back to plain search. A tool error becomes a note to the planner. If the decision model is down, the LLM takes over. If the support check does not finish, the reader is told so.

## Decisions (`llm/decide.py`)

Some steps have a closed set of answers: is this claim supported, is the evidence enough, what kind of file is this. A decision model answers with a probability and no text. Above one threshold the answer is accepted, below another it is rejected, and between them the LLM decides.

The thresholds start out of range, so at first the model only shadows the LLM. Each escalation stores the probability next to the LLM's verdict, which builds a labelled set from normal use. `bookhound eval decisions` chooses thresholds on one half of the labels and scores them on the other.

## Recommendations (`retrieval/recommend.py`)

Candidates come from documents close to recent reading, documents read on the same day, documents cited in the reader's answers, and topics not read lately. They are scored with visible weights and then diversified. Each one shows its reason. Impressions are logged as well as opens, so a learned ranker can replace the weights later.

## Measuring quality (`evals.py`, `retrieval/diagnose.py`)

| Question | How it is answered |
| --- | --- |
| Is retrieval better? | Reviewed questions, keyword against meaning against hybrid, with the questions that got worse listed by name |
| Are answers right? | Right page cited, claims supported, declines when it should. Each failure is assigned to extraction, retrieval, writing or support |
| Does it work in use? | Click position, zero result rate, searches with no click, latency |
| Why can't I find my document? | `diagnose.py` follows one document through every stage and names the first that lost it. For a document that reached the index it also shows the evidence: which words it contains and how rare they are, its best similarity and rank, what fusion made of both, and where each retriever alone would have put it. Counted by cause it is a roadmap. Replayed after a change it shows what was fixed |

## Capacity

Measured with `ai/evals/scale_test.py` on 100,000 synthetic vectors of 1,024 half-precision dimensions, on a two-core Linux machine:

| | Result |
| --- | --- |
| Table without text | 2.8 KB per passage |
| HNSW index | 2.7 KB per passage |
| Search with no filter | 10 of 10 returned, recall 1.00 |
| Reader may see 2% of rows, plain scan | 9.6 of 10 returned, recall 0.96 |
| Reader may see 2% of rows, iterative scan | 10 of 10 returned, recall 1.00 |

Synthetic clusters are easier than real text, so treat recall as a check that the mechanism works. Size per passage carries over.

An example at 40,000 files, assuming 100 pages each and two passages per page: 8 million passages and an index of about 22 GB. That does not fit in the memory of a small Mac. The next step is a binary index of 128 bytes per vector with the full vectors used to rescore the top few hundred.

## Accounts, notebooks and earlier questions (`api/src/account.ts`, `api/src/notebooks.ts`)

Identity comes from Tailscale or the desktop app. An account adds a name, a picture and an optional password. The password is stored with scrypt and the session cookie as a hash. While a password is set, one check in front of every route refuses anything but the sign-in page's own requests.

A notebook is a reader's own list of documents. It is one more clause in `Scope.where()`, so search, the agent and its tools all stay inside it, and it can only narrow what the reader may see, never widen it.

A follow-up question stores the id of the first one, so a conversation can be opened again. If an answer quotes a document that the reader can no longer open, that answer is left out.

## Interface

All colours are variables at the top of `web/app/globals.css`, with a light and a dark value side by side. Text has a contrast of at least 4.5 to 1 in both. The fonts are part of the app, so nothing is fetched from the internet. Colours and the state of the sidebar are kept in cookies, because the desktop app uses a new port at each start and browser storage would forget them.

Want to read and finished are choices a reader makes and are stored. Reading now is worked out from the pages they opened. A document read to its last page appears under Finished with a hollow dot until the reader confirms it.

## Desktop app (`desktop/`)

Electron starts Postgres, the Python service, the worker, the API and the web app, each on a free localhost port. The page is the same web app. A small preload script adds two abilities: the system folder picker, and the real path of a dropped folder so that it can be watched where it is.

- A random key is created at every start. Electron adds it to requests from its own window, and the API and Python refuse requests without it.
- The window is sandboxed and cannot leave the app. Web links open in the normal browser.
- A service that stops is started again. One that stops five times in a minute is reported.
- **Remote mode.** With `BOOKHOUND_SERVER` or a `server.json` in the app's data folder (`{"url": "https://..."}`), the app starts no services. It waits for the server, shows "Connecting to" its name, then loads the server's web address. If the server goes away, a page offers "Try again" and keeps trying. Only https is accepted, or `127.0.0.1`. The folder picker is the server's own browser, and a dropped folder is copied, not watched.
- The page names the server through `HOST_LABEL` in the server's environment, such as "the Mac mini", and shows "Connected to" in a small line while the server answers.
- If the app itself crashes, the Python processes end by themselves, and the next start stops a leftover Postgres before opening the data.
- Closing the window on a Mac leaves the app running, so files keep being added. Quitting stops everything, Postgres last.

## What is not done yet

- No BM25. Decision 2 explains why it is next.
- The scripts and the desktop app have been tested on Linux only. Nothing has run on a Mac yet.
- No learned ranker. There is not enough click data to train one.
- No live comparison of two rankers. Interleaving is the right method at low traffic.
- Tables and figures are read as text only.
- Contacts, matters and other short structured records are not a content type yet.
- The Rust candidates are chunking and header removal, which are pure functions with tests. Neither is worth porting until profiling shows it matters.
