# The record of conversations

What did Ask Bookhound search for this answer? Which passages did it find, and which did it use? Did anything leave the computer? What could the library not answer this week? The record answers these questions from your own database. It is off until you turn it on, and nothing of it goes to another computer.

Ask Bookhound is text only, so there is nothing about sound in it.

## Turn it on

1. Set `RECORD_CONVERSATIONS=on` in `.env`.
2. Restart all services with `make restart`. The web service, the answer service, the worker and the connector each read the setting when they start.
3. Ask a question, then leave the page. The conversation ends, and its summary is written.

```bash
cd ai
uv run bookhound conversation-story <id of the conversation> --user <login>
uv run bookhound weekly-report --user <login> --days 7
```

The id of a conversation is in the address of its page, after `run=`. Both commands print the text of private books and questions, so look where you send their output.

To stop, set it to `off` and restart. What was recorded stays until you delete the conversations.

## What is kept, and where

Questions, answers and tokens were kept before, and stay in their old tables. The record adds only what was missing, and two views put it in one shape.

| Question | Where |
| --- | --- |
| When did it start and end, and why did it end? With which models, prompts, settings and library? | `conversations` |
| What was said, how long did it take, which steps ran, what failed? | the view `turns`, over `agent_runs` and `model_calls` |
| What was searched, and how long did it take? | `retrievals` |
| Which passages were found, with which scores, and which were used? | `retrieved_chunks` |
| Which passage stands behind which statement? | `citations`. The words of the passage are in `agent_runs.sources` under the same number |
| How much of the answer do the books back? | the view `answer_quality` |
| What did another app read through the [connector](MCP-GUIDE.md)? | `mcp_calls` |
| What left the computer, word for word? | `egress_log` |
| When did Ask read or change what it remembers about you? | `memory_changes` |
| When was a book added, removed or read again, or the model for meaning changed? | `library_events` |
| How busy was the computer? | `system_health` |
| The whole conversation in one row | `conversation_summary` |

Times are stored in UTC and shown in the time of the computer that runs the command.

### When a conversation ends

| `end_reason` | When |
| --- | --- |
| `user_closed` | The reader left the page or opened another conversation, and no answer was being made |
| `timeout` | Nothing was asked for 30 minutes. It ended with its last answer |
| `engine_error` | An answer failed |
| `crash` | The service stopped in the middle of an answer. This is noticed when it starts again |

A later question opens the conversation again, and its summary is written anew when it ends. Each step is written as it happens, so a crash loses only the step that was running. An answer that the reader stopped has the code `STOPPED`, which is no error.

### What stays empty

An empty field means that Bookhound does not know, never that the value is zero.

| Field | Why |
| --- | --- |
| `context_used_pct`, `context_truncated` | The models do not report how full their context is |
| `gpu_pct` | macOS tells it only to an administrator |
| `ollama_queue`, `model_load_ms` | Ollama does not report them in the form that Bookhound uses |
| `judge_score` | Until the [judge](EVALUATION-PIPELINE-DESIGN.md) has read the answer |
| `supported` of a citation | When the check of the answer did not finish |
| `test_run_id` | Tests are not recorded |
| `similarity_score` | When a passage was found by its words alone |

## What leaves the computer

Each request is noted just before it is sent, with its exact text, the host and the rule that allowed it. Keys are not noted, because they travel in the headers. A picture is noted by its size.

| Destination | What |
| --- | --- |
| `web_search`, `book_metadata_api` | [Find books online](ONLINE-SEARCH-GUIDE.md), with each redirect. A search server on your own computer is noted too, because it passes the words on |
| `model_service` | A model on a computer that is not yours |
| `trace_service` | A [Langfuse](TRACING-GUIDE.md) on a computer that is not yours |
| `security_advisories` | The daily check of the [Services](SERVICES-GUIDE.md) page for known vulnerabilities |
| `model_download` | The name of a model that is fetched |

With an outside model for meaning, the text of every book that is read goes out, and so the note holds it too. Mind the space.

Not noted: what other programs send by themselves. Ollama, your search server, and the libraries that fetch the files of a model (Docling and the reranker) make their own requests. Bookhound notes that it asked, and can not see the rest. The setup script runs before there is a database.

## Who can read it

- Every row belongs to one reader, and both commands show one reader their own.
- A book is named from the catalogue at the moment of reading, by the same rule as everywhere. Once a book is closed to a reader, its title, the statements from it and the answers that used it are hidden.
- A collection that is kept from AI is never searched by Ask, so it is never in the record of a conversation.
- A reader who turned off the recording of their activity has no record. What left the computer for them is still noted, because that note protects them.
- Deleting a conversation deletes its record. Forgetting a search, online or in the library, deletes what was sent for it. Calls of the connector belong to no conversation, and go with `RECORD_KEEP_DAYS` only.
- Nothing of the record goes to Langfuse, and no model reads it.

## How long

`RECORD_KEEP_DAYS=0` keeps everything. With a number, the worker deletes older searches, calls of the connector, words sent out, notes on memory and samples of the computer. Conversations, questions, answers, citations, summaries and changes of the library stay. What is deleted can not be brought back.

## For another app that calls the connector

Send your own ids in `_meta` of each call, and `mcp_calls` keeps them. Then one request can be followed through both apps.

```python
await session.call_tool("bookhound_search_passages", {"query": "..."}, meta={"turn_id": "...", "trace_id": "..."})
```

Each id has up to 128 letters, digits, dots, dashes, underscores or colons. Anything else counts as not sent, and the call works all the same. The tools do not change. `bookhound conversation-story <turn id or trace id> --user <MCP_USER>` prints the calls.

The connector still only reads. It leaves each call as a small file in the data folder, and the worker makes the row.

## When something is missing

| You see | Look at |
| --- | --- |
| No conversation with that id | Was the setting on when the question was asked, and were all services restarted? Is the recording of activity on for this reader? |
| No calls of the connector | Is the worker running? The files wait in `mcp-calls` in the data folder until it is. A file that ends in `.unreadable` was damaged |
| `record.failed` in the logs | A note could not be written. The answer was given all the same. `code` says why |
