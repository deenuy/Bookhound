# From a thumb to a test question

**Status: step 1 is approved for the test databases and not built yet. Steps 2 to 4 are proposed.** The live database needs a separate yes for each step. This page says what is there, what is missing, and the smallest thing that closes the loop. The decision itself is number 50 in [DECISIONS.md](DECISIONS.md).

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
| Reader's verdict in Langfuse | Done, with a fixed id for each score, so a later one replaces it. **Gap:** it is tried once, so it is lost while Langfuse is away. The vote itself is safe in Postgres |
| A page where a person reads answers | Done: **Quality**, then **Review answers**, with the first step that failed |
| Claims checked against their passages | Done for every answer, not for a sample |
| Test questions, tuning and held out halves | In part. Questions are in a file in `DATA_DIR`. Only the labels for the checker are split in halves |
| Comparing two versions | In part. Runs are stored, and nothing lines them up question by question |
| Model, prompts, version and state of the library for each answer | **Missing.** The trace has some of it, the stored answer does not |
| A correction by the reader | **Missing.** Only a comment |
| Candidates, duplicates, numbered sets | **Missing** |

## Rules

1. A thumb never makes a test question. A person does, and says which pages are right.
2. A measure without the labels it needs is empty. It is never zero.
3. Checks by code, by a model and by a person are kept apart. They are never added up to one score.
4. A model does not certify its own answers. Its verdicts are shown as unproven until they were compared with enough labels from a person.
5. Questions, answers and corrections stay in Postgres. Langfuse gets codes and numbers, as [decision 33](DECISIONS.md) and the setting for text in traces ask.
6. Everything belongs to one reader. A question from someone else is never shown for review without their consent.
7. Deleting a conversation deletes its votes and its candidates. A test question that was approved stays, and the page says so before the approval.

## Tables

Three tables, one view and three columns. Everything is an addition, so older code runs on it unchanged.

```sql
-- What made this answer: app version, prompt labels, models, settings of the search, and a stamp of the library.
ALTER TABLE agent_runs ADD COLUMN IF NOT EXISTS made_with jsonb NOT NULL DEFAULT '{}';
-- What the answer should have said, in the reader's words. The answer itself is never changed.
ALTER TABLE answer_feedback ADD COLUMN IF NOT EXISTS correction text NOT NULL DEFAULT '' CHECK (char_length(correction) <= 4000);

-- Scores on their way to Langfuse. Written in the same statement as the vote, removed when they arrived. The newest value wins.
CREATE TABLE IF NOT EXISTS score_outbox (
  run_id   uuid NOT NULL REFERENCES agent_runs ON DELETE CASCADE,
  name     text NOT NULL,
  value    text NOT NULL,
  tries    int NOT NULL DEFAULT 0,
  next_try timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (run_id, name)
);

CREATE TABLE IF NOT EXISTS examples (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id      text NOT NULL,
  question     text NOT NULL,
  key          text NOT NULL,                     -- the same question again: words in small letters, the authors found, the open book
  status       text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'needs_correction', 'approved', 'rejected', 'duplicate', 'archived')),
  duplicate_of bigint REFERENCES examples ON DELETE SET NULL,
  half         text CHECK (half IN ('tune', 'held_out')),
  answerable   text CHECK (answerable IN ('yes', 'partly', 'no', 'ambiguous')),
  intent       text,                              -- author, title, topic, comparison
  authors      text[] NOT NULL DEFAULT '{}',      -- as the catalogue writes them, so two similar names stay two people
  parts        jsonb NOT NULL DEFAULT '[]',       -- [{part, covered, claims: [..]}]
  pages        jsonb NOT NULL DEFAULT '[]',       -- [{sha256, page, passage, grade}]. File, page and passage hash survive a new reading, a passage id does not
  answer       text NOT NULL DEFAULT '',          -- the reference answer
  checks       jsonb NOT NULL DEFAULT '{}',       -- {code: {..}, model: {..}, person: {..}}
  reviewed_by  text,
  reviewed_at  timestamptz,
  created_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (user_id, key),
  CHECK (status <> 'approved' OR (half IS NOT NULL AND answerable IS NOT NULL AND reviewed_by IS NOT NULL)),
  CHECK (status <> 'duplicate' OR duplicate_of IS NOT NULL)
);
-- Every answer that this question got. This is the history, and nothing is merged away.
CREATE TABLE IF NOT EXISTS example_runs (
  example_id bigint NOT NULL REFERENCES examples ON DELETE CASCADE,
  run_id     uuid NOT NULL REFERENCES agent_runs ON DELETE CASCADE,
  PRIMARY KEY (example_id, run_id)
);
-- Counted when asked and never stored, so a changed vote can not leave a wrong total.
CREATE OR REPLACE VIEW example_votes AS
  SELECT x.example_id, count(*) FILTER (WHERE f.good) AS up, count(*) FILTER (WHERE NOT f.good) AS down,
         count(DISTINCT f.user_id) AS readers, min(f.created_at) AS first_seen, max(f.updated_at) AS last_seen
  FROM example_runs x JOIN answer_feedback f USING (run_id) GROUP BY x.example_id;

-- One numbered set of test questions, as it was. A trigger refuses every change.
CREATE TABLE IF NOT EXISTS eval_sets (
  version    int PRIMARY KEY,
  items      jsonb NOT NULL,
  sha256     text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
```

Two more triggers: an approved question can not change its half, and a candidate that lost its last answer is removed.

**Why six states and not nine.** Being checked is a state of the work, not of the question, so it is not stored as a status. Reviewed, approved and golden would be one press of the same button.

## What is kept with each answer

**What made it** (`made_with`): the version of the app, the prompt labels, the chat, embedding and reranking models, the settings of the search, the version of the checks, and a stamp of the library. The stamp is a hash over the files that are ready, so it changes when a book is added, removed or replaced.

**Which passages it had** (`sources`, which exists): beside the document and the page, the place in the list, the score, the fingerprint of the file, and a hash of the passage. The hash is made from the words in small letters without signs and line breaks, so a new reading that only changes the layout gives the same one. When it is gone after a new reading, the file and the page still lead to the place, and the link is shown as "moved" and not as proven.

**Labels** (`checks`, which exists): codes only, made by code. They go to Langfuse too, and the text does not.

| Label | Values | Rule |
| --- | --- | --- |
| Topic | One of the 16 topics that books have, or `unclear` | The topic that most of the cited books share. Without a clear one it says `unclear`, and it never guesses |
| Intent | `author`, `document`, `library` | An author was found, a book was open, or neither |
| Outcome | `answered`, `partly`, `refused`, `asked_back`, `stopped`, `failed` | From the checks and the parts |
| Failure | `no_evidence`, `wrong_author`, `unsupported`, `not_finished`, `error`, or empty | The first one that fits. A person's review can say otherwise and wins |
| Outlier | `slow`, `all_rounds`, `no_words`, or empty | Simple facts with fixed limits, such as more than two minutes. A statistical rule needs far more answers |

**Three verdicts, never mixed.** Satisfied is the thumb. Correct is a person's review. Right pages are marked by a person. Each is empty until someone gives it.

## How it works

```text
on a thumb (one transaction, no model):
    save the vote, the reasons and the correction
    put the score in the outbox
    candidate = find by (reader, key) or make one, status pending
    link the answer to the candidate
    if the vote is down or there is a correction, and the candidate was approved: mark it for another look, change nothing else

every minute, in the ai service:
    for each score in the outbox that is due, SKIP LOCKED:
        send it with its fixed id. When it arrived, remove it if its value is still the same
        otherwise wait longer each time, up to an hour, and never give up
        after ten tries it is also shown on the Services page, with a button to try now

when a candidate is opened for review:
    code checks: citations exist, the author asked for wrote the cited book, the pages still exist, each part is covered, was it a refusal
    model check: the verdicts stored with the answer, shown as "not proven" until the checker has enough labels
    similar questions: nearest five by meaning, only as a hint. Different authors or a different open book: never offered as the same

on approval:
    needs: is it answerable, at least one right page unless it is not, a person
    half = by the hash of the first question of its group, so near copies never stand on both sides

make a set:
    copy every approved question into eval_sets under the next number, with a hash
```

**Which half.** A question about one book and a rewording of it must be in the same half, or the held out half is not unseen. The report on the held out half shows totals only, no questions. Anyone who opens a held out question to repair something moves it to the tuning half, and that is written down.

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
the same numbered set, the same library stamp, each question at least 3 times in both versions
for each question: how many of its runs passed, before and after

STOP    a search without words, or a wrong attribution that a person confirmed
LOOK    a question that passed in most runs before and fails in most runs now, listed one by one
LOOK    questions that got worse outnumber those that got better
OK      otherwise. A person still decides
```

A raw "lower than before" is not used. With a few dozen questions the average moves by itself between two runs of the same version. The report says how many questions, how many runs, the range, the set and the library stamp, and it shows results by kind of question.

## What it costs

- **Time for the reader:** one more small write with a thumb. Nothing waits for Langfuse or a model.
- **Time for the server:** no new model work while people ask. The comparison is the expensive part, about a minute for each run on a small server.
- **Space:** a few kilobytes for each question. A set is a copy of all of them.
- **Time for a person:** the real limit. Marking right pages for one question takes minutes.

## In what order

1. **Nothing is lost.** What made each answer, passage hashes, labels, the correction, and the outbox. It needs two columns and one table.
2. **Candidates and review.** The review page gets approve, reject, duplicate, and right pages. No second page. The triggers that protect the halves come with the tables they protect.
3. **Numbered sets and the comparison.** The questions from the file are taken in with the state they have. The trigger that keeps a set unchanged comes here.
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
| Similar author names | Two candidates |
| Same question again | One candidate with both answers in its history |
| Approved question | In the next set, and not in earlier ones |
| Rejected question | In no set |
| Held out question | In no tuning list, no failure list and no prompt |
| Langfuse away for a day | Every score arrives later, once |
| A book read again | The marked passage is found by its hash, or shown as moved |
| Older code on the new tables | Asking, voting and reviewing work as before |
| Another reader | No access to question, answer, passages or candidate |
