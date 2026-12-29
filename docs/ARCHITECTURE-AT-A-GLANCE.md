# The architecture in pictures

Four small programs, one database, local models. Everything runs on your computer.

![Browser to web to API to AI service. The worker reads files from your folder. All of them share one PostgreSQL with pgvector, and Ollama runs the models](images/architecture.svg)

Dark boxes are where the AI work happens. Numbers are ports, and all of them listen on this computer only.

## A file becomes something you can ask

```mermaid
flowchart LR
  file([PDF, EPUB, text]) --> identify[Identify<br/>title, author, cover]
  identify --> read[Read<br/>text of each page, OCR for scans]
  read --> cut[Cut<br/>passages, never across a page]
  cut --> embed[Embed<br/>one vector for each passage]
  embed --> check[Check<br/>words and vectors against the pages]
  check --> ready([Ready])
```

PostgreSQL is the queue. If the computer stops in the middle, the work goes on where it was.

## A search

```mermaid
flowchart LR
  q([Your words]) --> words[By words<br/>full-text index]
  q --> meaning[By meaning<br/>vector index]
  words --> fuse[Join the two lists<br/>by position]
  meaning --> fuse
  fuse --> page([Pages, each with the reason])
```

What you may see is decided inside both searches, in SQL, and never afterwards.

## A question

```mermaid
flowchart LR
  ask([Your question]) --> author[Whose words?]
  author --> plan[Plan] --> act[Search and read]
  act --> reflect{Enough?}
  reflect -->|no| act
  reflect -->|yes| write[Write]
  write --> verify{Backed by<br/>the page?}
  verify -->|no, once more| write
  verify -->|yes| answer([Answer with page citations])
```

The path is fixed and the model fills in the content. There are limits on rounds and on time. The agent's tools can only read.

## Where to look in the code

| Part | Built with | Start reading at |
| --- | --- | --- |
| Pages | Next.js, React, TypeScript | [`web/app`](../web/app), [`web/components/Ask.tsx`](../web/components/Ask.tsx) |
| API and permissions | Node, Fastify | [`api/src/server.ts`](../api/src/server.ts), [`api/src/db.ts`](../api/src/db.ts) |
| Ingestion | Python, LangGraph | [`ai/bookhound/ingestion/ingest.py`](../ai/bookhound/ingestion/ingest.py) |
| Search | Python, SQL | [`ai/bookhound/retrieval/search.py`](../ai/bookhound/retrieval/search.py) |
| The agent | Python, LangGraph | [`ai/bookhound/agent/graph.py`](../ai/bookhound/agent/graph.py), then `nodes.py` beside it |
| Prompts | Markdown | [`ai/bookhound/prompts`](../ai/bookhound/prompts) |
| Models | Any OpenAI-compatible server, Ollama by default | [`ai/bookhound/llm/models.py`](../ai/bookhound/llm/models.py) |
| Data | PostgreSQL, pgvector | [`db/schema.sql`](../db/schema.sql), all of it in one file |
| Tests and evals | pytest, Node test runner | [`ai/tests`](../ai/tests), [`ai/evals`](../ai/evals) |

Langfuse for traces, OpenSearch for logs and NATS for clicks can be added. Nothing depends on them.

**More:** [the architecture in words](ARCHITECTURE.md) · [why it is built this way](DECISIONS.md) · [run it](QUICKSTART.md)
