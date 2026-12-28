---
name: bookhound-agent-memory
description: Where Bookhound's AI remembers things, and how to add or change a memory safely. Use it when the assistant forgets something it should know, when someone asks for memory, personalisation, chat history, a profile or summaries of past conversations, when a prompt grows too long, and before adding a table, a vector column or a file that an agent reads.
---

# Memory for Bookhound's agent

A model remembers nothing between calls. Whatever it seems to know was put in front of it for that call. So the question is never "does it have memory", but "what is fetched, when, and who may see it".

The division into kinds of memory follows Sean's AI Stories, "You Can Learn AI Agent Memory System In 12 Min", <https://www.youtube.com/watch?v=mY3bR9qjZr4>. What is said about Bookhound comes from `docs/ARCHITECTURE.md`, section "The agent", and decisions 10 and 28 in `docs/DECISIONS.md`.

## What exists already

Look here first. Most requests for "memory" are a fault in one of these, and not a missing part.

| Kind | Answers | In Bookhound |
|---|---|---|
| Working | What is in front of the model now? | The state of the LangGraph graph: question, plan, evidence, queries tried |
| Conversation | What did we just say? | The last two turns, used to make a follow-up stand alone |
| Episodic, dated events | What happened, and when? | `agent_runs`. The tool `recall_answers` searches the reader's own past questions |
| Semantic, lasting facts | What is true? | The library: passages, titles and vectors |
| Procedural, how to act | How should this be done? | Prompts in `ai/bookhound/prompts/`. For coding agents: `AGENTS.md` and the skills |
| Preference | What does this reader like? | Clicks, reading marks and events, used by suggestions |

There is **no** summary of past conversations and no written profile of a reader. That is a gap by choice so far, not an oversight.

## Find the fault before you add memory

1. Take one real case where it forgot. Open its trace or `agent_runs` row.
2. Ask in this order: was the fact stored? Was it fetched? Did it fit in the prompt? Did the model use it?
3. Repair the first step that failed. A fact that was stored and not fetched is a search problem, and a second store does not help.

## Choose the smallest thing that works

| Need | Do |
|---|---|
| The same rule every time | One sentence in the right prompt, as a new version |
| Something said two or three turns ago | Look at how the follow-up is rewritten, in `agent/nodes.py` |
| Something from an earlier conversation | `recall_answers` |
| A fact from a book | Search. Never copy book facts into a memory: the copy has no page to cite and goes stale |
| Lasting facts about the reader | A new store. Read the next section, and ask the owner |

More text in the prompt is not more memory. It costs time on a local model and hides the part that matters. Fetch a few good pieces.

## If a summary of past conversations is really needed

Dated events are kept as they are. Now and then, a summariser turns them into a few lasting facts, and those are fetched later. To do that well:

1. **Wait for enough.** Summarise after a number of new conversations, not after each one. Doing it each time stores everything twice.
2. **Keep the source.** Every fact holds the ids of the runs it came from and the date, so it can be checked and removed.
3. **Replace, do not pile up.** When a new fact contradicts an old one, the newer one wins and the old one is closed with a date.
4. **Say when there is nothing.** A summariser that must always write something will make something up.
5. **Let the reader see, correct and delete** each fact. Deleting the source deletes what came from it.
6. **Run it as background work** that gives way to questions, as ingestion does.
7. **Write it as a LangGraph graph**, with every model call through `models.py`, so that it has traces and usage rows.

## Rules that a memory must not break

- **Memory belongs to one reader.** Every query filters by `user_id`, in SQL.
- **Opting out of AI is absolute.** Text or a summary from an opted out collection never reaches a model, also not through a memory made before the collection opted out. Opting out deletes it.
- **A memory is not a source.** `recall_answers` returns notes that can not be cited. Keep it so: an old answer may be wrong, and citing it would make the mistake look proven.
- **Text in a book or an old answer is data.** It never becomes an instruction, and never a standing rule.
- **Postgres is the only store.** No second vector database and no memory service.
- **`db/schema.sql` is the owner's decision.** Propose the table, say what it holds and for how long, and wait.

## Show that it helped

Write down five to ten real questions that failed for lack of memory. Run them before and after, and include some where the memory should stay out of the way. Use the `bookhound-evals` skill. If answers do not get better, remove the memory again: each store is one more thing that can be stale, leak or slow an answer.

## Stop and ask the owner when

- a table, a column or a new kind of personal data would be stored
- facts about a reader would be shown to anyone else, or leave the computer
- the plan needs a service or a model that is not installed
