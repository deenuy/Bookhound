# Two pipelines: answering, and judging the answers

**Status: built, and off until `JUDGE_MODEL` is set.** The code is `ai/bookhound/evaluate.py`, and the results are on **Quality**, **Scorecard**. Not known yet: how far the evaluators agree with a person. Until enough answers are labelled, the page says "too few to say". The decision itself is number 51 in [DECISIONS.md](DECISIONS.md). It builds on [FEEDBACK-LOOP-DESIGN.md](FEEDBACK-LOOP-DESIGN.md).

## The idea

A reader waits for an answer. Nobody waits for a judgement of it. So they are two pipelines: the first answers and stores what it did, and the second reads what was stored, later, when the models are free.

```mermaid
flowchart TD
  subgraph online["While the reader waits"]
    Q[Question] --> G[Ask graph: author, plan, search, write, verify] --> A[Answer]
    G --> R[(agent_runs: answer, passages, steps)]
    G --> T[Langfuse trace]
  end
  subgraph later["When the models are free"]
    R --> W[Worker takes one finished answer]
    W --> C[Checks by code]
    C --> E1[Error analyst]
    C --> E2[Judge, another model]
    E1 --> J[Compare]
    E2 --> J
    J --> D[(evaluations)]
  end
  subgraph people["People decide"]
    D --> H[Review answers]
    H --> L[(reviews: a person's verdict)]
    L --> K[How far each evaluator can be trusted]
    L --> X[Candidate for a test question]
  end
  D --> S[Langfuse scores: codes only]
  D --> P[Quality page]
```

## Two evaluators, two questions

| | Error analyst | Judge |
| --- | --- | --- |
| Asks | Where did it go wrong first, if it did? | Is the answer right, as far as the passages show? |
| Reads | Question, plan, searches, passages with their authors, answer | Question, passages with their authors, answer, and a reference answer when a person wrote one |
| Gives | First step that failed, kind of failure, how bad, the evidence, an idea for a test | Pass, fail or unclear for: supported, right author, every part answered, refusal justified |
| May say | "Nothing went wrong" | "Unclear" |
| Model | `CHAT_MODEL`, the one that writes the answers | `JUDGE_MODEL`, from another family |

They are **steps with one task each, not agents that choose their own path**. The work is the same every time, so a free path would add cost and noise. The Ask graph keeps the freedom, because questions differ.

**Shared questions.** Both also answer two questions of the same wording: is this answer acceptable, and are the words credited to the right author. Without shared questions there is nothing to disagree about, because "where" and "whether" are different things.

**Kept apart.** Each evaluator is a graph of its own with an input of its own. A trial without a model showed why: when the steps of both were drawn in one graph, the second step of each could read what the other had written. With two small graphs, neither saw the other, also when they ran one after the other.

**No verdicts in the input.** Both get facts from code, such as who wrote each book. They do not get the result of `verify` or a reader's thumb, because either would lead them.

**What the code checks** is stored beside them: does each statement cite a passage that exists, and is each person who is named in a cited book.

**Trends are counted, not judged.** Which failures come back, how often, and since which version are queries over codes. A model reads one answer at a time.

## The graph

```
load -> check_by_code -> run_analyst -> compare
  |                   -> run_judge   ->
(left out)
```

`run_analyst` and `run_judge` each call a small graph of their own with an input of its own. `max_concurrency` is 1, so one model runs at a time. `compare` waits for both and runs once. The picture on the Ingestion page is compared with this graph by a test.

`load` reads Postgres and not Langfuse, because the text is withheld there. Each evaluator stores its own result as soon as it has one, so a stop or a crash never costs a finished evaluation.

`compare` decides if a person is asked, and why. The first that fits:

| Reason | When |
| --- | --- |
| `random` | A hash of the answer's id falls in the share for random reading, one in five. It comes first, so that it stays a fair sample |
| `thumb` | The reader pressed thumbs down |
| `author` | The code or an evaluator says that the words are credited to the wrong person |
| `disagreement` | The two differ on a shared question |
| `unclear` | An evaluator could not tell |

## Waiting for a person

The graph **ends** without waiting. An answer that needs a person appears in **Review answers**, and the review is stored as a row of its own. LangGraph can also pause a run with `interrupt` until someone answers. That is right when the next step needs the person, as before an email is sent. Here nothing waits for the answer, and it may come after weeks or never. A pause would need a checkpoint store with a second copy of private text, and an open run for each answer.

The person sees the answer and its passages first. **What the evaluators said is shown after the person has decided**, because otherwise their verdict would only repeat it.

A review never makes a test question by itself. It makes a candidate, as in the feedback design.

## The queue is a question to Postgres

**Not every answer is read.** Two calls to a model for an answer that shows no problem teach little. So the worker takes the random fifth, and any answer with a thumb down, a refusal, or a statement without support. The database function `in_random_share` chooses the fifth, so the worker and the Review page always mean the same answers. The checks by code run inside Ask, on every answer.

No event is sent and no broker is needed. The worker asks which finished answers have no evaluation from this version, and takes one with `SKIP LOCKED`, as it does for books. So Ask is not changed, an event can not be lost, and old answers are judged again when a version changes.

| Wanted | How |
| --- | --- |
| After each answer | The worker finds it when no question was asked for three minutes, the rule that ingestion follows |
| Thumbs down | Taken first. An answer that was judged already goes to a person at once, without another run |
| Refusals and failures | Taken second |
| At night | Nothing to schedule: the worker uses any quiet time |
| Before a release | `bookhound eval` on a numbered set, started by a person |

All answers are judged while there are few. When there are many, a share is chosen by a hash of the id, and thumbs down and failures are always kept.

**Never its own work.** Evaluations are not in `agent_runs`, so they can not be found by the query.

**Left out:** questions back to the reader, answers that did not finish, and answers with a passage from a collection that is now opted out of AI or withdrawn. The last is stored as `skipped`.

## Tables

`evaluations` has one row for each answer, evaluator and version, and a version is the prompt and the model together. The row of the code is also the place in the queue, and holds why a person should read the answer. `reviews.chosen` keeps that reason with the person's verdict. The definitions are at the end of `db/schema.sql`.

Three tries, and then `failed`. **A missing verdict stays missing**: the database refuses a finished evaluation without a verdict, and a verdict on one that is not finished.

## Langfuse

Scores go onto the trace of the **original answer**, by the names that are in `ai/bookhound/measures.py`: `correctness`, `completeness` and `faithfulness` from the judge, `intent_correct`, `tool_correct` and `analyst: failed first` from the analyst. "Unclear" is no score. Nothing is said about a step that comes after the first mistake. The evaluation has a trace of its own, named `evaluate`, in the environment `eval`. Questions, passages and reasons stay in Postgres.

They travel through `score_outbox`, and so do a reader's thumb and review. A score is written in the same statement as the thumb or review, and before an evaluation is closed. The worker sends it, waits longer after each failure, and removes it when it has arrived. Each score has a fixed id, so sending twice changes nothing. The scorecard says when scores are stuck.

## How far can an evaluator be trusted?

Compared with a person's verdict, on answers that were not used to improve its prompt:

| Measure | Meaning |
| --- | --- |
| Good answers accepted | Of the answers a person passed, how many it passed |
| Bad answers caught | Of the answers a person failed, how many it failed. What is left over reached the reader |
| Flags that were right | Of the answers it failed, how many a person failed too |
| Disagreement | How often the two differ on the shared questions |
| First step right | How often the analyst names the step that the person names |
| Time | Seconds for each answer, and how long readers waited longer |

The words are used in full, because "true positive" is used both ways round: some count a good answer as positive, others a caught failure.

**Rates use only answers that were chosen at random.** Those shown because of a disagreement are harder, and would bend the rates. Below 30 good and 30 bad answers the result is shown as "too few to say".

## The experiment that decides whether both stay

The question: **does a second model find enough more bad answers to be worth its time?** It was planned before building. The owner chose to build first, so it decides now whether the evaluators stay on.

| | What judges | Shows |
| --- | --- | --- |
| 0 | Today's checks in `verify` | What there is for nothing |
| A | The writing model, with the judge's prompt | What a better question gives |
| B | Another model, the same prompt | What independence gives |
| C | B and the analyst, a flag when either says so | What the second evaluator gives |

A person's labels are the ruler for all four, so they are not a configuration. All see the same answers. Answers to the same question are counted as one group, because they are alike.

**Decided in advance.** B is kept if it catches more bad answers than A without refusing clearly more good ones. The analyst is kept if it names the right step more often than the first failed check of the code does. If the ranges overlap widely, the simpler one stays. "It is not worth it" is a result too.

The same model as judge is not wrong in itself. What counts is agreement with people, and [a widely used guide](https://hamel.dev/blog/posts/evals-faq/can-i-use-the-same-model-for-both-the-main-task-and-evaluation.html) says so. [Research](https://arxiv.org/abs/2508.06709) also shows that some models favour their own answers, so it is measured here and not assumed.

## Memory

A second model of similar size may not fit beside the first one, the embeddings and the other services: the server used swap space already with one. Its size in memory is measured first. Until then evaluators run one at a time, and the judge's model leaves memory when the queue is empty or a question arrives (`keep_alive`). A question that arrives during a call waits for that call, so the calls are short: one answer, one criterion group. How much longer a reader waits is measured before this goes live. If it can be felt, evaluation moves to the night.

## What is left to do

1. **Label answers** on **Review answers**. The page shows first the ones that were picked.
2. **Run the experiment** above on those labels, and keep, change or drop each evaluator.
3. **Measure how much longer a reader waits** when a question arrives during an evaluation.

## Left out on purpose

| Left out | Why |
| --- | --- |
| A message broker | Postgres is the queue already |
| A checkpoint store and paused runs | Nothing waits for the person |
| Freely acting agents | The task is the same every time |
| A severity score that a model makes up | Three levels by rule: wrong author or invented claim is high, a missing part is medium, the rest low |
| Both evaluators in one prompt | One question each gives clearer verdicts and shows which one is worth keeping |
| Automatic changes of prompts, ranking or test questions | A person decides |

## What has to be shown

| Test | Expected |
| --- | --- |
| The analyst's opinion is put in its graph | The judge's input does not have it, and the other way round |
| The judge's model is missing | `failed` after three tries, the analyst counts, no score is sent |
| The worker is killed during an evaluation | Taken again after the lease, and one row at the end |
| A question while evaluation runs | Ask is as fast as without it, within a limit set beforehand |
| Wrong author with a page that supports the words | "Supported" passes and "right author" fails |
| A justified refusal | Passes, and counts as no failure |
| A collection is opted out afterwards | `skipped`, and no model sees the text |
| The answer is deleted | Its evaluations are gone |
| Older code on the new table | Asking, voting and reviewing work as before |
| From the browser | One question on the Ask page leads to a row, a score on the same trace with the label `dev`, and an entry in Review answers |

**Going back:** stop the evaluation worker. Ask never knew about it.
