---
name: bookhound-evals
description: How to find out what is wrong with Bookhound's AI and whether a change helped. Use it when an answer, a search result, a catalogue entry or a newly read book looks wrong, when someone asks for an eval, a judge, a metric or a score, before and after a change to a prompt, a model, search or ingestion, and when a score looks surprising.
---

# Evals for Bookhound

Start from what went wrong, not from what could be measured. Most faults need a repair and no eval.

To read a run, find a slow step or decide on a release, use `bookhound-observability`.

The method follows Hamel Husain in "How to Build Evals That Actually Improve Your AI Agents", What's AI by Louis-François Bouchard, <https://www.youtube.com/watch?v=JXJptjmoWHE>.

The details are in the guides. Read the one you need: `docs/EVALS-GUIDE.md` (why), `docs/AI-EVAL-RUNBOOK.md` (every step and command), `docs/TRACING-GUIDE.md` (Langfuse). Run commands in `ai/`, on the computer that holds the library.

## Who does what

| The agent may | Only a person may |
|---|---|
| Collect cases, group notes, suggest names for mistakes | Say whether an answer is good |
| Write code checks, draft questions and claims | Set `reviewed` to `true`, or replace a `null` in the claims file |
| Run evals and report them with their range | Decide that a judge agrees well enough |
| Propose one change to a prompt | Accept what "good" means when two cases conflict |

Never label your own drafts, and never report a number from unreviewed questions without saying so in the same sentence. A model that judges a model is an opinion until a person's labels say how often it is right.

## 1. Look first

Read real cases before you name a metric. About twenty mistakes is a good start. Stop when new cases show nothing new.

| Look at | Where |
|---|---|
| Answers | The person opens **Quality**, then **Review answers**. The text is there |
| One run, step by step | Langfuse, **Tracing**, name `ask_bookhound`, environment `default` |
| Answers already marked bad | Langfuse, score `reader: good` with value 0 |
| Model output that could not be used | Langfuse, remove **Is Root Observation**, then level `WARNING` |
| One book from file to index | Langfuse, session `document` and its number, or `uv run bookhound logs --document 42` |
| Books that did not arrive whole | Langfuse, score `book: complete` with value 0 |

Traces say `[content withheld]` unless `TRACE_CONTENT=true`. Do not turn that on yourself: it stores private text, so it is the owner's choice.

For each case write one sentence about **the first step that went wrong**. What follows from it is not a second mistake. Then give the same name to notes that describe the same mistake, and count them.

## 2. Reproduce it

Make the mistake happen again with one input: the same question, the same book, the same page. If you can not, say so, and do not build a test for it yet. If nobody has seen it and you can not cause it, leave it.

## 3. Check the test before you blame the system

A bad score has two possible causes. Look at five failures by hand before you change anything.

> Example. A new check searched by meaning for 14 words out of the middle of a passage, and expected its page. Only 29% came first. The vectors were fine: 14 loose words have no meaning of their own, and finding exact words is the job of word search. With the whole passage, 98% came first. The test was repaired, not the search.
>
> The same run marked one book as incomplete. That was real: its letters were drawn as shapes, so its pages looked empty and no text was read.

When you change a test after seeing its result, write down why. The reason must hold without the better number.

## 4. Repair what is plainly broken

A rule that is wrong, an instruction that is unclear, a file that is not read: repair it and add an ordinary test in `ai/tests/`. No eval is needed.

## 5. Decide whether an eval is worth it

Build one only if every answer is yes:

1. Has it happened in real use, or can you cause it?
2. Is it common, or costly when it happens?
3. Can it come back, or is the repair uncertain, so that versions must be compared?
4. Will somebody act on the number?

Weigh that against the work. A code check costs minutes. A judge costs hours of a person's labels, again after each change of model or prompt.

## 6. Choose the cheapest check that can decide

| The question | Use | Already there |
|---|---|---|
| Can code count or compare it? | Code | `uv run bookhound eval ingestion`, `uv run bookhound eval identification` |
| Is there a known right page? | Reviewed questions | `uv run bookhound eval retrieval`, `uv run bookhound eval answers` |
| Did a "can't find it" report get fixed? | Replay | `uv run bookhound eval reports` |
| Does it need judgement? | A judge, tested against labels | `uv run bookhound eval checker` |

Questions come from `uv run bookhound eval draft --n 50`, and claims from `uv run bookhound eval draft-claims`. Both write to `evals/` in `DATA_DIR`. **Stop there and ask the person to review the file.** Text from someone's books never goes into the repository.

## 7. If it must be a judge

1. **One narrow question, yes or no.** "Does this passage say what the sentence claims?" Never "helpful", never a mark out of ten.
2. **A person labels** passes and fails, about 30 of each in the held out half.
3. **Part of the labels stays unseen.** `eval checker` splits them by itself and lists disagreements for the other half only. Never copy a held out case into the prompt, and do not steer by the held out score while you improve the prompt.
4. **Read the disagreements and change one thing**: the rule that was unclear, or an example that was missing. A model may suggest it. Do not let one rewrite the prompt until the number rises: such prompts grow, fit the examples and fail on the next one.
5. **Report both rates**: good claims accepted, and bad claims rejected. One accuracy hides a judge that says yes to everything.
6. **Take the smallest model that agrees well enough.** Try others with `CHAT_MODEL=another-model uv run bookhound eval checker`, choose on the half used for improving, and look at the held out half once.

## 8. Change one thing, then compare

1. Run the matching eval and keep the result.
2. Change one thing. For a prompt, add `ai/bookhound/prompts/write/v2.md` and run `uv run bookhound eval answers --prompt write=v2`.
3. Run the same eval again. `uv run bookhound eval retrieval --gate` fails if search got worse.
4. Read what got worse, not only the average. If the ranges overlap widely, say that you can not tell.

`eval answers` asks each question for real, about a minute each. Run it when nobody is waiting for an answer.

## 9. Report

Say what was measured, on how many cases, with which range, who labelled them, and what was not tested. Name the next most common mistake. If the honest answer is "read twenty more", say that.

## Stop and ask the person when

- labels or reviewed questions are needed, or two cases disagree about what is good
- a judge would be shown to readers before it was tested against labels
- a change touches `search.py`, `db/schema.sql` or `.env`, or needs text in traces
- the only evidence for an improvement is another model's opinion
