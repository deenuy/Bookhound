# AI evals: the runbook

What to do, in which order, with every command. For the reasons, read [EVALS-GUIDE.md](EVALS-GUIDE.md). For Langfuse from the very beginning, with the vocabulary, read [TRACING-GUIDE.md](TRACING-GUIDE.md).

## On one screen

| I want to | Do this |
|---|---|
| See what the AI did for one question | Ask it, then open **Tracing** in Langfuse and choose the newest `ask_bookhound` |
| Say whether an answer was good | Bookhound, **Quality**, **Review answers** |
| Label a trace in Langfuse | Open the trace, **Annotate** |
| Label many in a row | Langfuse, **Human Annotation**, open a queue |
| Check every catalogue entry | `uv run bookhound eval identification` |
| Test search | `uv run bookhound eval retrieval` |
| Test whole answers | `uv run bookhound eval answers` |
| Measure the online book sources | `uv run --extra dev python evals/online_search_eval.py` |
| Test the AI that checks the answers | `uv run bookhound eval checker` |
| See the last run of each test | **Quality** in Bookhound. Earlier runs are in the traces named `eval: ...` |

**The rule behind all of it:** read first, repair what is plainly broken, and measure only what may come back.

## Before you start

1. **Run commands on the computer that holds the library**, in its `ai` folder:

   ```bash
   cd ~/bookhound/ai
   uv run bookhound eval --help
   ```

   Over SSH, `uv` may not be found. Then run `export PATH=/opt/homebrew/bin:$PATH` first.
2. **Make your Langfuse login**, then close sign-up. Both are in [Part 2 of the tracing guide](TRACING-GUIDE.md#part-2-log-in-for-the-first-time). Until sign-up is closed, anyone who can reach the page can join.
3. **Decide whether traces may hold text.** By default they do not: you see steps, times and scores, and `[content withheld]` in place of words. That is enough to find a slow or failing step. It is not enough to judge an answer.

   | You want to | Setting |
   |---|---|
   | Label in Bookhound, where the text is | Leave `TRACE_CONTENT=false` |
   | Read and label in Langfuse | Set `TRACE_CONTENT=true` in `.env`, then restart the services `ai` and `worker` |

   With `true`, questions, answers and passages are stored in Langfuse, and everyone with a login there can read them, whatever they may open in Bookhound. Collections that opted out of AI are never included. Only new traces get text.

## Your first session: 30 minutes

1. Ask Bookhound ten real questions. Include two that your books can not answer.
2. Open **Quality**, **Review answers**. Read each answer and its passages. Mark it good, or choose what went wrong **first** and write one sentence about what you saw.
3. Open the trace of one bad answer in Langfuse and find the step you blamed. Did it get what it needed from the step before?
4. Read your notes together. Give the same name to notes that describe the same mistake.
5. Repair the most common one. Often it is one unclear sentence in a prompt, and needs no eval.

Do this until about twenty mistakes are named. Then you know what is worth measuring.

## Traces

### Make one

Any use makes one: a question makes `ask_bookhound`, a search `search page`, the home page `recommend`, a book `ingest: identify` and later stages, a test `eval: ...`. It appears within about a minute.

### Find the right ones

| To see | Filter by |
|---|---|
| Real use only | Environment `default` |
| Test questions only | Environment `eval` |
| Model answers that could not be used | Remove the filter **Is Root Observation**, then level `WARNING`. The message names the field that was wrong |
| Answers you marked as bad | Score `reader: good`, value 0 |
| One book from file to index | Session `document` and its number |
| One conversation | Session of its first `ask_bookhound` |

### Read one

1. Start at the top: how long did it take, and which scores does it have?
2. Go down the steps in order and stop at the first that looks wrong. What follows from it is not a second mistake.
3. Look at what that step was given, not only at what it wrote. Good writing from a wrong page is a search problem.
4. On a call to a model, look at the version. It is the version of the prompt, so you can tell old behaviour from new.

### What the scores mean

| Score | From | Says |
|---|---|---|
| `answered` | Code | It gave an answer, and did not decline |
| `statements supported` | The AI checker | The share of statements that their source backs. An opinion, until you have tested the checker |
| `identification confidence` | Rules or a model | How sure it was about the kind of document. Not whether the title is right |
| `book: complete`, and `book: words kept`, `book: layout kept` and others | Code, at the end of every book | Whether the book arrived whole. Not whether search finds the right page |
| `eval: passed` | A test | This test question went right |
| `reader: good`, `reader: failed first` | You | Your verdict, sent from **Review answers** |
| `arguments_valid`, `constraint_preserved`, `evidence_gain`, `recovery_success`, `format_compliance`, `citation_support`, `cells_withdrawn` | Code, after each answer | Which step did its work. The table under the picture on **Ingestion** explains each |
| `task_success`, `false_refusal`, `recall_at_20`, `ndcg_at_10`, `mrr`, `hit_at_5`, `entity_resolution_correct` | A test | The same steps, where the right result is known |
| `correctness`, `completeness`, `faithfulness`, `intent_correct`, `tool_correct`, `analyst: failed first` | Two evaluators, later | An opinion of a model. Only with `JUDGE_MODEL` |

## Label

### Which way to use

| Way | Best for | Used by Bookhound's evals |
|---|---|---|
| **Review answers** in Bookhound | Answers. The text and the passages are there | Yes. It also puts your verdict on the trace |
| The claims file | Testing the checker | Yes |
| **Annotate** in Langfuse | One trace that you happen to have open | No, it stays in Langfuse |
| A queue in Langfuse | A set of traces, or a second person | No, it stays in Langfuse |

Start with the first. Use Langfuse when you want to label something that has no page in Bookhound, or to share the work.

### Prepare Langfuse, once

Langfuse asks what can be chosen before it lets you label. That is a score config.

1. Open **Project Settings**, then **Scores / Evaluation**.
2. **Create new score config** with the name `reader: good` and the type `BOOLEAN`.
3. Create another with the name `reader: failed first`, the type `CATEGORICAL`, and these categories: `nothing`, `library`, `plan`, `act`, `reflect`, `write`, `verify`.

Use exactly these names. Labels from Bookhound and from Langfuse then stand side by side. Think before you create one: a config can be archived, and the documentation does not offer a way to delete it.

| Category | The first thing that went wrong |
|---|---|
| `library` | The books do not hold it, or the page was read badly |
| `plan` | It looked for the wrong thing |
| `act` | The right page was not found |
| `reflect` | It stopped looking too early |
| `write` | It had the right page and wrote the wrong thing |
| `verify` | It let a wrong statement through |

### Label one trace

1. Open the trace and press **Annotate**.
2. Choose the two score configs.
3. Set `reader: good`. If it is not good, set `reader: failed first` too.
4. Add a comment with what you saw. This is the most useful part.
5. The result is under **Scores** on the trace.

### Label many: a queue

1. Open **Human Annotation** and press **New queue**. Name it after its purpose, such as `Answers, January`, and choose the two score configs.
2. In the list of traces, filter by name `ask_bookhound` and environment `default`. Tick the traces, open **Actions** and choose **Add to queue**.
3. Take a random mix. If you pick only the ones that look bad, you learn nothing about how often it goes wrong.
4. Open the queue and label. **Complete + next** moves on. The keys `1` to `9` choose a value, and `Cmd` with `Enter` completes.

Names of buttons differ a little between versions of Langfuse.

### Read the labels back

```bash
cd ~/bookhound/ai && uv run python - <<'PY'
from bookhound import tracing
lf = tracing._langfuse()
for s in lf.api.scores.get_many(name="reader: good", limit=100).data:
    print(s.source, s.value)
PY
```

`API` is what Bookhound sent. A label made by hand in Langfuse should show as `ANNOTATION`.

## Test the checker

`statements supported` is an AI judging an AI. These steps show how far to trust it.

1. `uv run bookhound eval draft-claims` collects statements from real answers, with their source, in `evals/decisions.jsonl` in your `DATA_DIR`. It needs real answers first.
2. Open the file. Replace each `null` with `true` if the passage says it, or `false` if it does not. Judge only from the passage, even when you know better.
3. `uv run bookhound eval checker`

| Line | Good sign |
|---|---|
| `accepts good claims, held out` | High. If not, it marks good answers down |
| `rejects bad claims, held out` | High. If not, wrong statements get through. This one matters more |
| `supported, corrected` and `likely range` | A narrow range. A wide one asks for more labels |
| `note: Too few labels` | Do not quote the numbers yet |

Until your own file exists, the command uses a few labels about the sample library. They show that it works, and say nothing about your books.

## Test search and answers

1. `uv run bookhound eval draft --n 50` writes questions from your own books. It needs books that are ready to search.
2. In `evals/golden.jsonl` in your `DATA_DIR`, delete what nobody would ask, correct the rest and set `reviewed` to `true`. Add questions that failed in real use, and some with no answer in your books.
3. Run the tests:

   ```bash
   uv run bookhound eval retrieval
   uv run bookhound eval answers
   ```

Without that file, the questions are about the sample library, and on your own books almost all would fail. That is not a fault.

`eval answers` asks every question for real. Count on about a minute for each, and run it when nobody is waiting for an answer.

## The routine

| When | Do |
|---|---|
| Every week | Review the new answers. Look at steps with level `WARNING` |
| After many new books | `eval identification`, and read twenty random entries yourself |
| Before changing a prompt, a model or search | Run the matching test and keep the result |
| After the change | Run it again. Keep the change only if the result is better, and read what got worse |
| After changing the chat model | `eval checker` again. A new model is a new checker |

To try a prompt without switching to it, add a second file such as `ai/bookhound/prompts/write/v2.md` and run `uv run bookhound eval answers --prompt write=v2`.

## Best practices

**Do**

- Read real cases before you choose what to measure.
- Ask for good or not good. Two people rarely mean the same by a 7.
- Test one narrow thing at a time, named after a mistake you have seen.
- Use plain code wherever code can decide. Use a model only where it can not.
- Hold back part of your labels, and look at their score only at the end.
- Say how many cases a number stands on, and its likely range.
- Change one thing at a time.
- Turn every mistake a reader reports into a test question.

**Do not**

- Do not take a model's verdict as the truth. Someone who knows the books decides.
- Do not measure "helpfulness" or "quality". Nobody can act on it.
- Do not let a model rewrite a prompt until the score looks good. It fits the examples and fails on the next one.
- Do not build a test for something that you can simply repair.
- Do not aim for 100%. A test that never fails has stopped telling you anything.
- Do not put questions or passages from your books into the repository.

## When something is not right

| What you see | What to do |
|---|---|
| No new traces | Check that Langfuse runs, and the keys in `.env`. See [the tracing guide](TRACING-GUIDE.md#when-something-is-not-right) |
| `[content withheld]` everywhere | Meant to be so. See "Before you start" |
| **Annotate** offers nothing to choose | Create the score configs first |
| Nothing under **Review answers** | Ask a question first. Only your own answers appear |
| The verdict is not on the trace | Langfuse was off at that moment. The verdict is safe in Bookhound. Save it again to send it |
| Almost everything fails in `eval retrieval` | The questions are about the sample library. Draft your own |
| `Too few labels` | Label more. Aim for 30 good and 30 bad in the held out half, so about 120 in all |
| A result jumps between runs | With few questions that is chance. Compare the ranges, not the numbers |

## What to say in an interview

- "I started by reading, not by measuring. In fifty random catalogue entries I found three faults that no score had shown, and repaired them in plain code."
- "Every AI feature is a graph and every run is a trace, so a bad answer leads to the step that caused it."
- "The checker is an AI, so I test it against my own labels, hold half of them back, and correct what it reports."
- "I give a range with each number. Nineteen of nineteen is not a hundred per cent."

Say as plainly what is missing: how many answers were reviewed, how many claims were labelled, and that one person did it.
