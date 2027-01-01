# Architecture

In a hurry? [The architecture in pictures](ARCHITECTURE-AT-A-GLANCE.md) is the short version.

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
2. **Identify.** The first ten pages are read and kept, which usually reaches the copyright and contents pages. Rules look for signals such as an ISBN, an arXiv number or an abstract. If they are not sure, a decision model reads the text. If that is not sure either, the vision model looks at images of the cover, the title page and the copyright page. It is also asked when the title or authors are missing, and then it fills only what the rules did not find. An answer it can not give properly leaves the rules' entry in place. The evidence is stored and shown, and a reader's correction always wins.
3. **Extract.** The text layer is read directly. Each page that is a picture with little text goes to OCR: Docling if installed, then the text recognition built into macOS, then Tesseract. An EPUB is split into pages at its own chapter and paragraph boundaries. Repeated headers and footers are removed. Each OCR page is stored as it is read, so a long scan resumes where it stopped and no page is read twice. In a file that is mostly scans, `OCR_MODEL` can read the page as well, and its text is used only when it holds nearly the same words as the classical engine's. An EPUB that a Mac unpacked into a folder is read as one book.
   The pages are then cut into passages (`ingestion/passages.py`). Prose is packed by sentence. Code and tables keep their lines, and a long table repeats its header. A file without a chapter list gets one from its numbered headings.
4. **Embed.** Each passage is embedded together with its title and chapter, because a passage that begins with "this method" means nothing alone. The stored text is unchanged, so quotations stay exact.
5. **Check.** The last step of the graph counts what was stored against the pages (`ingestion/check.py`): words, lines of code and tables, vectors. The shares are scores on the book's trace, and a book that misses a mark is a warning in the log.

Postgres is the queue. A worker takes a document with `FOR UPDATE SKIP LOCKED` and a lease, so a crash releases the work after a timeout. Every document is identified first. Then one book at a time is read, cut, embedded and checked, so each can be asked about at once, and scans wait for the rest. Background work gives way to questions, because cataloguing and answering share a model: it stops between documents and batches while the library is paused, and for three minutes after a question. Stopping this way does not count as a failed attempt.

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
  guard -->|no question for the books| away[turned away]
  guard --> author
  author -->|several people fit| reader[question to the reader]
  author --> plan --> act --> reflect
  reflect -->|gaps| act
  reflect -->|enough| write --> verify
  verify -->|unsupported claims| write
  verify -->|saved and shown| suggest
  suggest --> done
```

| Pattern | Where |
| --- | --- |
| Guardrail | `guard` turns away what no book can answer, before anything is searched. Fixed rules first, then one short model call |
| Entity resolution | `author` finds whose words are asked for, by comparing names with the catalogue. No model is involved |
| Planning | `plan` splits the question into parts and chooses tools |
| Tool use | `act` runs read-only tools inside the reader's permissions |
| Reflection | `reflect` looks for gaps, and a new round needs new words or goes through the titles of books. `verify` checks each claim against the passage it cites, and each named person against the authors |
| Specialised roles | Planner, researcher, writer and checker each have their own prompt and their own eval |

The path is fixed and the model fills in the content. Limits are two extra research rounds, one revision, fourteen passages and three minutes. They are checked in code before each new round.

**What an answer is made of** (`agent/kinds.py`, `agent/blocks.py`). `write` reads the kind of question from its words, without a model, and gives the model a form with only the fields that fit. Code turns the form into typed blocks, drops sources that no passage has, and writes the same answer as text for everything that knows only text.

| Event on `/ask` | When |
| --- | --- |
| `step` | A step begins or ends, with what it looked for and found |
| `blocks` | While the answer is written, as far as it goes and with `draft`, and once when it is whole |
| `token` | The text of the answer, for a page that does not know blocks |
| `done` | The answer is checked and stored. It holds `answer`, `answer_blocks`, `sources` and `checks` |
| `step` named `suggest` | After `done`: `follow_ups` with a label and a question each, or from an agent `interview`, and from the coach `exercise` too |
| `step` named `hear` | A reply to the interviewer was read as a question or as an explanation, in `read`. `reply_to` has the question that it is for |

A list of books is made in `write` from the catalogue and from the books that the search found. The model only chooses among them. `ANSWER_MODE=prose` gives running text, which is also used when a form can not be filled in twice.

**While a question is written** (`agent/spelling.py`), a name or a title that looks like one in the library, but has a slip, is offered in the right spelling under the box. Code compares it with the catalogue, no model is asked, nothing is stored, and the text changes only when the reader says so.

**When a question names an author** (`agent/authors.py`), such as "According to ..." or "What does ... say":

| The name | What happens |
| --- | --- |
| Is written as in the catalogue | Only the books by that person are searched, with the topic as search words |
| Has a small slip, no middle name or only the surname, and fits one person | The same, and the answer starts by saying how the name was read |
| Fits several people | A title in the question or an earlier question of the conversation decides. Otherwise the run ends with a question to the reader and a button for each author, before any model is used |
| Fits nobody | The whole library is searched, the answer says so, and no statement may be credited to that person |

Likeness only makes candidates. Two spellings in the catalogue are never joined, except for accents. Names come through the reader's scope, so an author whose books are closed to a reader is never offered.

**When the evidence covers only a part**, the whole question is tried first. If that ends in a refusal, each part is asked by itself, and the parts without evidence are named. A refusal says what was searched.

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

A document also gains from clicks: what the reader keeps coming back to, and other documents on the same subjects. `trending.py` returns these with a value between 0 and 1 and a reason, like every other source.

## Clicks (`web/clicks.ts`, `api/src/activity.ts`, `api/src/stream.ts`)

```mermaid
flowchart LR
  B[Page: one listener, small batches] -->|POST /api/clicks| A[api: checks codes, adds the reader]
  A -->|NATS_URL set| N[(JetStream log, 7 days)]
  N -->|consumer, acknowledged after the write| S[store]
  A -->|no broker, or it is away| S
  S -->|once for each id| P[(clicks in Postgres)]
  P --> R[trending, usage, suggestions]
  S -.->|wakes| L[Activity page: server-sent events]
```

- **What a click holds.** An id made in the browser, a session and a number in it, one of four names (`document.click`, `page.click`, `link.click`, `button.click`), the list it was in, the place in that list, and the ids of the document, page and search. The patterns the api accepts have no room for a title or a query.
- **Nothing waits for it.** The page collects clicks for a second and a half and sends them in the background. When the page is hidden it uses a beacon, which can not be repeated, so a click in the last moment can be lost if the server is away. Every other batch is kept and sent again.
- **At least once, stored once.** A batch may be sent, delivered or replayed twice. The key is the reader and the click's id, so the second copy changes nothing. Order comes from the session and its number, and totals do not depend on order.
- **When the broker is away,** the api writes to Postgres itself and tries the broker again every five seconds. When Postgres is away, clicks already in the stream wait there. New ones wait in the page, because the api checks sign-in in Postgres before every route.
- **Permissions.** `store` leaves out a document that the reader may not open. Every total, the list and the live view filter by `user_id` and `VISIBLE`. The live view does not forward messages: a stored click only makes it run the page's own query again. Trends are each reader's own. A shared "popular here" list would show one reader what another reads.
- **Trending** is one SQL function, `trending()`, used by the page and the suggestions. A day with a click counts 1, a day with reading 2, a day with a highlight 3, and each is halved every 7 days. Counting days and not clicks keeps one long evening from deciding it. Clicks in the two lists it feeds are left out.
- **Recently opened** on the home page is `GET /api/activity/opened`: the latest opening of each of the last ten books, with the last search that led to it in the same session. It is a query over `clicks`, with no table of its own, so turning recording off and deleting apply to it as well.
- **Off and delete.** A trigger refuses new rows for a reader who turned recording off, whichever program writes them. Only their place in each book is still kept. Deleting stores the time first, then clears the stream and the tables, so a late or replayed click is refused. Clicks are kept for 400 days.

How to check it, query it, extend it and present it is in [CLICKSTREAM-GUIDE.md](CLICKSTREAM-GUIDE.md).

## Logs and errors (`log.py`, `errors.py`, `api/src/log.ts`)

Every service writes one JSON line per event, with the same fields, and a reader's error ends with a reference that finds the lines about it. The web process makes the id, the api and the AI service pass it on, and `bookhound logs --request` prints the lines for one request, `--document` for one document and `--run` for one question. What is never written, and why, is in [LOGGING-GUIDE.md](LOGGING-GUIDE.md). Each failure has a code in `errors.py`, which decides the reader's message and whether the work is tried again. The worker finishes its batch on SIGTERM, and the watch loop waits out a database that is restarting.

## Measuring quality (`evals.py`, `retrieval/diagnose.py`, `api/src/reviews.ts`)

The method, step by step, is in [EVALS-GUIDE.md](EVALS-GUIDE.md).

| Question | How it is answered |
| --- | --- |
| Is retrieval better? | Reviewed questions, keyword against meaning against hybrid, with the questions that got worse listed by name |
| Are answers right? | Right page cited, claims supported, declines when it should. Each failure is assigned to extraction, retrieval, writing or support |
| What goes wrong in real answers? | The Review page. A person reads an answer, says pass or fail, and names the first step that failed. Counted by kind and by the step before it |
| What do readers say? | Thumbs under each answer, with reasons, a comment and a correction for a thumb down, in `answer_feedback`. Verdict and reasons also go on the trace, the reader's words do not |
| Did a change make something worse? | `bookhound eval compare`: the last two runs of the same questions, one by one, with what differed between them. Each answer and each run keeps what made it, in `made_with` |
| Where do test questions come from? | The Review page. The owner turns a question that was judged into a test question by marking the right pages, in `examples` |
| Can the checker be trusted? | Compared with a person's labels, on a half that is never shown. Its error rates then correct the rate it reports for real answers, with a 95% range |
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

With `BOOKS_ONLY` on, `agent/guard.py` is the first step. It turns away what no book can answer, such as a price of today or a letter to write, with a reply that code wrote. Nothing is searched for it, and the Quality page counts it apart from refusals.

With `PERSONALISE_ASK` on, `agent/personal.py` turns a reader's wishes into a few sentences that follow the rules in the prompts of the planner and the writer. The check never gets them. Decision 57 has the order in which wishes win.

With `FEATURE_WARMTH` on as well, `agent/warmth.py` puts a friendly line before an answer and one after it. They are fixed lines that code picks, sent with the first and the last event of the stream. The graph never gets them, and they are not saved.

### The interview coach

With `FEATURE_PERSONA_AGENTS` on, the question box offers the agents of `GET /personas`, with **+** or by typing **@**. Decisions 60 and 62 to 64 have the reasons.

```mermaid
flowchart LR
  subgraph coach
    search[guard to reflect, with focus before the planner] --> brief --> write --> illustrate --> draw --> shorten --> verify --> exercise
    verify -->|unsupported claims| write
  end
  subgraph interviewer
    hear -->|an explanation| act --> mark --> check[verify]
  end
  exercise -->|the reader replies| hear
  hear -->|a question| search
```

| Step | What it does | Model calls |
| --- | --- | --- |
| `focus`, `brief` | Keep the reader's own example out of the search, choose the form, and tell the writer what the question is after | none |
| `illustrate` | The example with the reader's own numbers. The model names the part and its usual size, and code finds the sums and does them (`illustration.py`) | none to two, only when the question brings numbers |
| `draw` | The diagram, when the question needs one and the writer left it out | one at most |
| `shorten` | Sentences with more than 15 words shorter, and set phrases out. Code first, then the model | one at most |
| `exercise` | After the answer is shown: one question with a small table of made-up data, and two plain ones. Code checks the form, and works out the number when there is one. A second call compares the rows with the pages. When the form is not good, code can make the table for a measure that the pages explain | one to four, in place of the suggestions |
| `hear` | Decides whether a text explains or asks. Fixed rules first, and in doubt it is a question | none or one |
| `mark` | Compares each sentence of the reply with the pages of the answer before it and with those found for the interviewer's question, never with a search for the reply. Code makes the marks from the form (`rubric.py`) | one, and one for the check |

The executive advisor is the same graph once more, and decision 61 has the reasons. `@exec`, `@cxo` and `@cfo` call it.

| Step | What it does | Model calls |
| --- | --- | --- |
| `aim` | Before the plan: is it for a decision, a case for the board, the risks or an explanation? Code reads the budget, the people and the time from the question and does the sums (`numbers.py`) | none, and one small one when no rule fits |
| `reflect` | As in Ask Bookhound, with one more round of search at most, and what only the company knows is no gap | one |
| `frame`, `shorten` | Choose the form, and make long sentences shorter | none, and one at most |
| `verify` | One check more: each number stands in a passage that its sentence cites, or in the reader's words. Then code decides whether the suggestion may be shown, and adds the plan as a picture, the options that are always there and the first and last line to say | as in Ask Bookhound |
| `board` | One to three questions that a CFO would ask. Code drops one that breaks the rules | one, in place of the suggestions |
| `hear`, `mark` | A reply runs through the interviewer. On a decision it has lines of its own, such as the decision first and the cost of a mistake | as above |

A reply to the CFO is kept as `interviewer` with `asked_by`, so every count that leaves out one leaves out the other. It is not offered for practice on another day.

Asked again in the other length, a question is written from the passages of the answer that is there, without the planner and without a search.

A question on the reader's own life is, by the coach, answered without a search and without a model. The page then shows the stories of the reader that share words with it, matched in the browser.

| Table | What it keeps | Who writes it |
| --- | --- | --- |
| `reader_stories` | A reader's own stories, as they were typed | `api/src/coach.ts`, on a press. Nothing in `ai/` opens it |
| `practice_questions` | Questions that come back, with their made-up data, points, last marks and next date | `api/src/coach.ts`, on a press. The interviewer reads one row, and points from documents that are closed or opted out of AI are left out |

Both are read by `user_id` only. A marked reply is kept like an answer, but no measure, memory, test set or connector takes it for one. The words of a reply stay out of traces, also with `TRACE_CONTENT` on.

## Interface

All colours are variables at the top of `web/app/globals.css`, with a light and a dark value side by side. Text has a contrast of at least 4.5 to 1 in both. The fonts are part of the app, so nothing is fetched from the internet. Colours and the state of the sidebar are kept in cookies, because the desktop app uses a new port at each start and browser storage would forget them.

Want to read and finished are choices a reader makes and are stored. Reading now is worked out from the pages they opened. A document read to its last page appears under Finished with a hollow dot until the reader confirms it.

## Running on a Mac mini (`infra/ctl.sh`)

The Mac mini runs each service as a launch agent, with its own label, and `infra/ctl.sh` starts, stops and checks them. Postgres is shared with other projects, so the script checks it and never starts or stops it. Each service is started after the one it needs (api after ai, web after api), and a start waits until the service answers its own health check. A stop disables the agent as well as unloading it, so it stays stopped after a restart of the Mac, and the status says so. ai and worker wait for Postgres before they start. The status reports each part and the machine's disk, swap, Tailscale Serve entries, queue and restart counts. `docs/OPERATIONS-GUIDE.md` covers the commands and the restart behaviour.

## Find books online (`ai/bookhound/online/`, `web/components/OnlineSearch.tsx`)

A graph that searches, reads, checks and, once, searches again. The catalogues and a web search are asked at the same time, each with its own time limit. The local model reads the titles and short texts of the web results and names the books in them, code drops every name that does not stand in that text, and Open Library confirms the rest. Results are merged, compared with the reader's library under their permissions, ranked and cut to ten. The page hears each step, the titles before the covers.

```
words -> understand -> gather -> read_names -> confirm -> combine -> own -> ranking -> finish
           (rules)       ^      (local model)     |      (reader's library)           (covers)
                         +---- search_again ------+   once, when the web named too few
```

The model that reads the web has no tools and sees nothing of the library. Every outbound call passes `safe_http.py`, which is the only way out to the internet. Covers lie in a temporary folder that goes when the list is closed. The last 30 searches (`online_searches`) and the books a reader opened or saved (`online_books`) are in Postgres, for that reader only. Off until `ONLINE_SEARCH=on`. See `docs/ONLINE-SEARCH-GUIDE.md`.

## Desktop app (`desktop/`)

Electron starts Postgres, the Python service, the worker, the API and the web app, each on a free localhost port. The page is the same web app. A small preload script adds two abilities: the system folder picker, and the real path of a dropped folder so that it can be watched where it is.

- A random key is created at every start. Electron adds it to requests from its own window, and the API and Python refuse requests without it.
- The window is sandboxed and cannot leave the app. Web links open in the normal browser.
- A service that stops is started again. One that stops five times in a minute is reported.
- **Remote mode.** With `BOOKHOUND_SERVER` or a `server.json` in the app's data folder (`{"url": "https://..."}`), the app starts no services. It waits for the server, shows "Connecting to" its name, then loads the server's web address. If the server goes away, a page offers "Try again" and keeps trying. Only https is accepted, or `127.0.0.1`. The folder picker is the server's own browser, and a dropped folder is copied, not watched.
- **Light app.** Without the bundled runtime the app can only work in remote mode. Its first page asks for the address and writes `server.json`. A git hook builds it on the Mac before a push that changes it, and replaces the inside of the installed app. See [MAC-APP-RUNBOOK.md](MAC-APP-RUNBOOK.md) and decision 43.
- The page names the server through `HOST_LABEL` in the server's environment, such as "the Mac mini", and shows "Connected to" in a small line while the server answers.
- If the app itself crashes, the Python processes end by themselves, and the next start stops a leftover Postgres before opening the data.
- Closing the window on a Mac leaves the app running, so files keep being added. Quitting stops everything, Postgres last.

## Services (`api/src/services.ts`, `api/src/services/`, `web/app/services/`)

The Services page shows what runs, whether each part answers, and for the owner its version and advisory counts. It restarts a part when the owner asks. Full detail is in [SERVICES-GUIDE.md](SERVICES-GUIDE.md).

- **Status is a probe, not a process check.** Each component has its own probe with a timeout. All run at once, and the result is kept for five seconds. The worker has no port, so it is up when it wrote a heartbeat in the last 30 seconds.
- **Restart is an allowlist.** Six agents can be restarted, each with `launchctl kickstart -k` on a fixed label. Postgres and Colima have no entry. The command runs without a shell. The request is answered first, and the restart is confirmed only when a new process answers.
- **The api restarts itself through a record.** It writes the record, starts a detached `launchctl`, and the next start logs the outcome.
- **CVE counts come from a file.** A scan reads the lock files and the program versions, asks OSV.dev, and writes `services/cve-scan.json` in the data folder atomically. A failed component keeps its last good counts. The page reads the file and never calls a source.

## Notifications (`api/src/notify*.ts`, `web/notices.ts`, `web/components/Bell.tsx`)

The api writes notices and reminders to Postgres and sends them to the browser over server-sent events. Upload progress comes from Postgres triggers on `documents`, so a notification bug can never stop an upload or an ingestion step. The api schedules work every 30 seconds because the worker can be blocked for hours by one large file. Text is written when a notice is read, from codes and counts, so titles are never stored in a notice and a withdrawn book is hidden at once. Full design, kinds, runbook and limits are in `docs/NOTIFICATIONS-GUIDE.md`, and the reasons are decision 35.

## What is not done yet

- How far the two evaluators of finished answers agree with a person is not known yet. The experiment is in [EVALUATION-PIPELINE-DESIGN.md](EVALUATION-PIPELINE-DESIGN.md).
- Numbered sets of test questions that never change. Until about 20 are approved, a fingerprint says whether two runs used the same ones. [FEEDBACK-LOOP-DESIGN.md](FEEDBACK-LOOP-DESIGN.md).
- No BM25 extension. Rare words get a weight only where a passage has some of the words and not all. Decision 2 has the measurements.
- The services run on one Mac mini, and the tests run on Linux. The full desktop app has had little testing.
- No learned ranker. There is not enough click data to train one.
- No live comparison of two rankers. Interleaving is the right method at low traffic.
- Tables and figures are read as text only.
- Contacts, matters and other short structured records are not a content type yet.
- The Rust candidates are chunking and header removal, which are pure functions with tests. Neither is worth porting until profiling shows it matters.

## Graphs and traces

New to LangGraph or Langfuse? Start with [TRACING-GUIDE.md](TRACING-GUIDE.md).

With `RECORD_CONVERSATIONS=on`, Postgres also keeps what each conversation searched, found, cited and sent out, and how it ended. See [CONVERSATION-RECORD-GUIDE.md](CONVERSATION-RECORD-GUIDE.md).

| Feature | Graph | Trace |
|---|---|---|
| Ingestion | `ingestion/ingest.py`: one graph with a start for each stage, a branch for scanned pages, and a loop over batches of passages. `ingestion/flow.py` is its picture, and a test compares the two | `ingest: identify`, `ingest: extract`, `ingest: embed`. One session holds all stages of a document |
| Identification | `ingestion/identify.py`: rules, a decision model, vision | Inside `ingest: identify` |
| Search | `retrieval/search.py`: words and meaning side by side, then fusion, an optional reranker and the explanation | `search page`, or a step of an answer |
| Recommendations | `retrieval/recommend.py`: interests, five generators side by side, ranking, diversity | `recommend` |
| Answers | `agent/graph.py`: plan, act, reflect, write, verify, suggest | `ask_bookhound`. Its id is the run's id in Postgres, and one session holds a conversation |
| Tests | None, it runs the graphs above | `eval: ...`, with every metric as a score. Each graded answer also carries `eval: passed` |
| Evaluation of finished answers | `evaluate.py`: load, checks by code, an analyst and a judge side by side, each a graph of its own, then compare. Off until `JUDGE_MODEL` is set | `evaluate`. Its scores go on the trace of the answer |

`tracing.step` turns a node into a span and records counts, never content. A run that stops to make room for a question ends early without being marked as an error.
