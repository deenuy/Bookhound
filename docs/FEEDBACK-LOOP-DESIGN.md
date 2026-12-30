# From a thumb to a test question

**Status: steps 1 and 2 are built, with the comparison of two runs from step 3.** Numbered sets wait until about 20 questions are approved. The live database needs a separate yes before each version is installed. The decisions are numbers 50 and 53 in [DECISIONS.md](DECISIONS.md).

## The idea

A thumb says that a reader was pleased or not. It does not say that the answer was right. So a thumb makes a **candidate**, and only a person turns a candidate into a **test question**. Test questions are run before each release. No prompt, model or ranking ever changes by itself.

```mermaid
flowchart LR
  A[Answer] --> F[Thumb, reason or correction]
  F --> C[Candidate]
  F --> O[Outbox] --> L[(Langfuse score)]
  C --> K[Checks by code]
  K --> R{A person reviews}
  R -->|not right yet| C
  R -->|no| X[Rejected or duplicate]
  R -->|yes| G[Test question]
  G -->|improve with these| T[Tuning half]
  G -->|never look at these| H[Held out half]
  T --> S[Numbered set] --> E[Compare two versions]
  H --> S
```

## What is there already

| Wanted | Today |
| --- | --- |
| Thumbs, reasons, a comment, changing or taking back | Done. One row for each answer and reader, so a double click or a retry changes nothing |
| Link to the trace | Done. The trace has the id of the answer |
| Reader's verdict in Langfuse | Done, with a fixed id for each score, so a later one replaces it. It waits in `score_outbox` until it has arrived |
| A page where a person reads answers | Done: **Quality**, then **Review answers**, with the first step that failed |
| Claims checked against their passages | Done for every answer, not for a sample |
| Test questions, tuning and held out halves | Done. Approved questions join those from the file in `DATA_DIR` |
| Comparing two versions | Done: `bookhound eval compare`, and **Quality**, then **Answers** or **Search** |
| Model, prompts, version and state of the library for each answer | Done, in `made_with`. Answers from before it say nothing |
| A correction by the reader | Done, beside the comment |
| Candidates, duplicates, right pages | Done, on the page **Review answers** |
| Numbered sets | **Not yet.** Each run keeps a fingerprint of its questions instead |

## Rules

1. A thumb never makes a test question. A person does, and says which pages are right.
2. A measure without the labels it needs is empty. It is never zero.
3. Checks by code, by a model and by a person are kept apart. They are never added up to one score.
4. A model does not certify its own answers. Its verdicts are shown as unproven until they were compared with enough labels from a person.
5. Questions, answers and corrections stay in Postgres. Langfuse gets codes and numbers, as [decision 33](DECISIONS.md) and the setting for text in traces ask.
6. Everything belongs to one reader. A question from someone else is never shown for review without their consent.
7. Deleting a conversation deletes its votes and its candidates. A test question that was approved stays, and the page says so before the approval.

## Tables

One table, one function and three columns. Everything is an addition, so older code runs on it unchanged. The definitions, with a comment for each column, are in [schema.sql](../db/schema.sql).

| What | Holds |
| --- | --- |
| `agent_runs.made_with` | What made the answer: app version, prompt labels, models, settings of the search, version of the checks, and a stamp of the library |
| `answer_feedback.correction` | What the answer should have said, in the reader's words. The answer itself is never changed |
| `eval_runs.cases` | The result of each test question, so that two runs can be lined up |
| `examples` | One row for each question that a person decided about: approved, rejected, duplicate or taken out |
| `question_key` | The same question again: its words, the open book, and the conversation when it was a follow-up |
| `score_outbox` | Scores on their way to Langfuse |

**A candidate has no row.** The first design had a table of candidates, a table that linked them to answers, a view that counted votes, and two triggers. A candidate is only a question that was judged and has no decision yet, so a query finds it. Then nothing can disagree with the votes: a vote that is taken back takes its candidate away, and a double click can not make two.

**The half can not be changed.** It is computed by the database from the question, so no trigger has to protect it.

**Why four states.** Waiting is the absence of a decision. Being checked is a state of the work and not of the question. Reviewed, approved and golden would be one press of the same button.

## What is kept with each answer

**What made it** (`made_with`): the version of the app, the prompt labels, the chat, embedding and reranking models, the settings of the search, the version of the checks, and a stamp of the library. The stamp is a hash over the files that are ready, so it changes when a book is added, removed or replaced.

**Which passages it had** (`sources`, which exists): beside the document and the page, the place in the list, the score, the fingerprint of the file, and a hash of the passage. The hash is made from the words in small letters without signs and line breaks, so a new reading that only changes the layout gives the same one. When it is gone after a new reading, the file and the page still lead to the place.

**Labels** (`checks`, which exists): codes only, made by code. They go to Langfuse too, and the text does not.

| Label | Values | Rule |
| --- | --- | --- |
| Topic | One of the 16 topics that books have, or `unclear` | The topic that most of the cited books share. Without a clear one it says `unclear`, and it never guesses |
| Intent | `author`, `document`, `library` | An author was found, a book was open or named, or neither |
| Outcome | `answered`, `partly`, `refused`, `asked_back` | From the checks and the parts. A question without an answer has no labels and is counted apart |
| Failure | `wrong_author`, `unsupported`, `not_finished`, or `none` | The first one that fits. A refusal is an outcome and no failure, because it can be right. A person's review wins |
| Outlier | `slow`, `all_rounds`, or `none` | Unusual is not wrong. Simple facts with fixed limits, such as more than two minutes. A statistical rule needs far more answers |

**Three verdicts, never mixed.** Satisfied is the thumb. Correct is a person's review. Right pages are marked by a person. Each is empty until someone gives it.

## How it works

```text
on a thumb (one statement, no model):
    save the vote, the reasons and the correction
    put the score in the outbox. The comment and the correction are not in it

every minute, in the worker:
    for each score in the outbox that is due, SKIP LOCKED:
        send it with its fixed id. When it arrived, remove it if its value is still the same
        otherwise wait longer each time, up to an hour, and never give up

on the page Review answers, for the owner:
    candidates = questions with a vote or a review and without a decision, those with a thumb down first
    approve: is it answerable, at least one right page unless it is not, and a written answer when the wrong person was credited
    a thumb down after the decision only asks for another look

in bookhound eval:
    approved questions join those from the file, and are shown by number, because every reader can open the results
    a question whose book is gone, or not open to everyone, is left out and counted
```

**Which half.** The words of the question decide it. A rewording can land in the other half, and then the held out half is not unseen, so a person marks it as a duplicate and it stays out of the tests. The results of held out questions are shown as totals, and the list of failures leaves them out.

## Measures

| Name | By | Filled in when |
| --- | --- | --- |
| Empty searches, repeated searches, extra rounds | Code | Always |
| Wrong attribution | Code | The question names a person. A hit is read by a person before it blocks anything |
| Claims supported | Model, already for each answer | The check finished |
| Recall, precision and nDCG in the first 6, reciprocal rank | Code | A person marked the right pages |
| Parts covered, false refusal, correctness | Person, later a proven checker | The question is approved |
| Recovered after a second round | Code | There was a second round and right pages are known |

Details that change the numbers:

- **Pages, not books.** The right book at the wrong page does not help an answer.
- **Precision divides by what was returned**, at most 6, and its best value depends on how many right pages exist. With one right page it can not pass 0.17, so it is read next to recall and never alone.
- **Not marked is not wrong.** When a new version finds a page that nobody has judged, the page is shown for marking, and the score says how many were not judged.
- **No sampling with a random number.** A retry would choose again. A hash of the answer's id chooses the same ones each time. Answers taken because they failed are counted apart from the sample.

## Comparing two versions

```text
the same questions, by their fingerprint. A different library or fewer than 3 runs for each question is said beside the result
for each question: how many of its runs passed, before and after

LOOK    a question that passed in most runs before and fails in most runs now, listed one by one
OK      otherwise. A person still decides
```

A raw "lower than before" is not used. With a few dozen questions the average moves by itself between two runs of the same version. The report says how many questions, how many runs, the range, the set and the library stamp, and it shows results by kind of question.

## What it costs

- **Time for the reader:** one more small write with a thumb. Nothing waits for Langfuse or a model.
- **Time for the server:** no new model work while people ask. The comparison is the expensive part, about a minute for each run on a small server.
- **Space:** a few kilobytes for each question. A set is a copy of all of them.
- **Time for a person:** the real limit. Marking right pages for one question takes minutes.

## In what order

1. **Nothing is lost.** Built: what made each answer, passage hashes, labels, the correction, and the outbox.
2. **Candidates and review.** Built. The review page has approve, reject, duplicate, and right pages. No second page.
3. **Numbered sets.** The comparison is built. A set that is copied and never changes is only needed when old results have to be run again.
4. **More measures**, once there are labels to compute them from.

Each step is of use alone. Step 3 waits until about 20 questions are approved. The answers that are saved already are read first, because no code can replace that.

**Before a step may be released:**

- the change to the database was applied twice, and then used with the older code, in a test database
- the automatic tests pass, with Langfuse away, slow and back again
- one thumb was followed from the page in a browser to its score in Langfuse, with the test database and the label `dev`, so real figures stay clean
- nothing that Ask or search did before is worse or slower

**Left out on purpose:** learning from votes, changing prompts or ranking by itself, training, a second model as judge, a queue service, and a Langfuse dataset, which would copy private questions into another store.

**Going back:** install the version before. The additions stay in the database and disturb nothing, which the test with the older code has to show. Removing them would delete votes and corrections, so it is never part of going back.

## What has to be shown

| Situation | Expected |
| --- | --- |
| Thumb up | A pending candidate, never a test question |
| Thumb down | A candidate at the top of the review list |
| Double click, or the same request twice | One vote, one candidate |
| Changed or withdrawn vote | The counts follow at once |
| Correction | Stored beside the answer, which stays as it was |
| Wrong author in an answer | The code check is red, and approving needs a corrected answer |
| Similar author names | Two candidates, because the words differ |
| Same question again | One candidate with both answers in its history |
| Approved question | In the next run, and the run before is not compared with it, because the fingerprint differs |
| Rejected question | In no test |
| Held out question | In no tuning list, no failure list and no prompt |
| Langfuse away for a day | Every score arrives later, once |
| A book read again | The marked page still counts, because it is named by the file and not by a passage id |
| Older code on the new tables | Asking, voting and reviewing work as before |
| Another reader | No access to question, answer, passages or candidate, and only a number in the results |
