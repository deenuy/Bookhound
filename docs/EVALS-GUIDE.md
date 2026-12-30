# Is the AI any good? How Bookhound measures itself

A demo shows that an answer can be good. An eval shows how often it is, and what to fix next. This guide explains the method and gives the steps. It assumes no background. To get straight to work, use the steps in [AI-EVAL-RUNBOOK.md](AI-EVAL-RUNBOOK.md).

## The loop

```mermaid
flowchart LR
    A["1. Read real answers<br>and name the mistakes"] --> B["2. Measure the<br>common mistakes"] --> C["3. Fix one thing"] --> D["4. Check that<br>nothing else broke"] --> A
```

The order matters. Measuring before reading gives you numbers for mistakes you may not have.

## Words

| Word | Meaning |
|---|---|
| Error analysis | Reading real answers and writing down what went wrong |
| Failure mode | A kind of mistake that keeps coming back, with a name you gave it |
| Golden question | A test question with a known right page, checked by a person |
| Checker, or judge | A model that decides whether a statement follows from its source |
| Held out | Labels that nobody looks at while improving something. They give the honest score |
| Regression | Something that used to work and no longer does |
| Likely range | Where the true value lies, 19 times out of 20. Few examples give a wide range |

## Step 1. Read answers

Open **Quality**, then **Review answers**. You see one of your own answers at a time, in a random order.

1. Read the question, the answer and the passages it had.
2. Decide: good, or not good. There is no "7 out of 10". Two people rarely mean the same by a 7.
3. If it is not good, choose **the first thing that went wrong**. If the right page was never found, the writing is not to blame.
4. Write what you saw in your own words. Leave the name empty at first.
5. After about twenty mistakes, read your notes together and give the same name to notes that describe the same mistake.

Stop when new answers show no new kinds of mistake. The page then counts them, by kind and by the step where they began. The largest count is what to fix.

The first pass has to be done by someone who knows the books. A model can suggest names for your notes, but it cannot tell you what you care about.

### The first round, and what it taught

The first thing read was not an answer. It was a random fifty of the catalogue entries, because the app had made about a thousand of them and nobody had looked at one. Most of the trouble was easy to see and needed no eval:

| Seen by reading | Cause | Repair |
|---|---|---|
| A summary that thanked the author's family or listed the publisher's staff | The rule took the first long paragraph, whatever it said | It now looks for a sentence that describes the book, and leaves the summary empty when there is none |
| No author, although the file name has one | Authors were optional in the format given to the model, so it left them out | They are required, and the file name is used when the first pages agree with it |
| A whole cover as the title | The largest type on the page held everything | Such a title is refused |

Only then came a measurement. `uv run bookhound eval identification` looks for these faults in every entry with plain code, in seconds and without a model, so that they can not come back unseen. The rules were changed while looking at some books and judged on others.

That is the pattern to repeat: read, repair, and measure only what may return.

## Step 2. Measure

| Command, run in `ai/` | Answers |
|---|---|
| `uv run bookhound eval retrieval` | Is the right page found? |
| `uv run bookhound eval answers` | Is it cited, and does the agent decline when it should? Which part broke first? |
| `uv run bookhound eval coach` | Can an answer of the interview coach be said in the time, is it backed, does its first sentence answer this question, and are the picture, the reader's own example and a question to practise there? Rows with a `reply` ask whether a true reply is marked as one. Your own questions go to `DATA_DIR/evals/coach.jsonl` |
| `uv run bookhound eval exec` | Does a briefing of the executive advisor help to decide, does it use the numbers that the reader has, and is a reply to the CFO marked fairly? Code judges how a briefing is built and never its wording. Your own questions go to `DATA_DIR/evals/exec.jsonl` |
| `uv run bookhound eval lookups` | Are the names and titles of the catalogue found, also with a slip? No language model and no labels needed |
| `uv run bookhound eval checker` | Can the checker be trusted? |
| `uv run bookhound eval identification` | Which catalogue entries have a fault that code can see? |
| `uv run bookhound eval decisions` | Is the optional decision model sure when it says it is? |
| `uv run bookhound eval progress` | Has search got better from one version to the next? See the next section |

Simple things are checked by code: a citation that does not exist, a statement without one. A model judges only what code cannot, one narrow yes or no question at a time.

### Questions about your own books

The questions in the repository are about the sample library. Make your own:

```bash
uv run bookhound eval draft --n 50
```

Each draft gets a different kind of question and a different wording, and must not be answered by the most similar other passage. The drafts go to `evals/golden.jsonl` in your `DATA_DIR`, never into the repository. Open the file, delete what nobody would ask, correct the rest and set `reviewed` to `true`. Add every real question that failed in step 1, and a few that your books do not answer, with `"answerable": false`. A hundred is a good aim.

Questions can also come from real use. On **Quality**, then **Review answers**, a question that you voted on or reviewed becomes a test question when you mark the pages that answer it. The database puts half of them aside as held out: their results are only in the totals.

### Did a change make something worse?

```bash
uv run bookhound eval answers --times 3
# change one thing, then
uv run bookhound eval answers --times 3
uv run bookhound eval compare
```

It lists each question that passed in most runs before and fails in most now, and says what differed. It exits with 1 when something got worse.

### Is the checker right?

`statements supported` is one model's opinion of another's work. Before you quote it, compare it with yours:

1. `uv run bookhound eval draft-claims` collects statements from real answers with the passage they cite. Half are ones the checker doubted, as far as there are enough. It does not tell you which.
2. In `evals/decisions.jsonl` in your `DATA_DIR`, replace each `null` with `true` or `false`. Aim for 30 of each in the held out half, so about 120 in all.
3. `uv run bookhound eval checker` gives two numbers: how many good statements it accepts, and how many bad ones it rejects. Accuracy alone would hide a checker that says yes to everything.
4. It then corrects the reported rate for those errors and gives the likely range.

Disagreements are shown for one half of the labels only. Improve the prompt with those. If you also tune on the other half, its score stops meaning anything.

Do this again after changing the model or the prompt. Both change the checker.

A larger model is not a better judge by itself. To find the smallest one that agrees with you well enough, compare them on the half used for improving, then look at the held out half once, for the one you chose:

```bash
CHAT_MODEL=another-model uv run bookhound eval checker
```

Do not let a model rewrite the prompt until the numbers look good. It adds rules that make no sense. Read the disagreements, and change the one sentence that was unclear.

## Step 3 and 4. Fix one thing, then compare

Correct an unclear instruction first. It needs no eval. For the rest, change one thing and run the same command again:

```bash
uv run bookhound eval answers --prompt write=v2     # another version of one prompt
uv run bookhound eval retrieval --gate              # fails if search got worse
```

Every run is stored and shown on **Quality**. With Langfuse connected each is also a trace, and every graded answer carries `eval: passed`, so you can open a failure step by step. See [TRACING-GUIDE.md](TRACING-GUIDE.md).

The automatic tests run on every change and hold search to a floor on the sample library. That shows that nothing known has broken. It does not predict how good answers are on your books.

## Search quality over time

`uv run bookhound eval progress`, run in `ai/`, asks the same questions of the same books every time, so a change in search shows as a change in the chart on **Quality**, under Search.

- **The questions** are one term from the index at the back of each book, with the pages that index gives for it. A page in a longer range the index names counts for more than a page it names alone. Only books whose index can be read are used.
- **The test set** is made by the first run and kept in `evals/progress.json` in `DATA_DIR`. Later runs read that file and never remake it. A set that is changed by hand is refused. To start a new line, move the file away: the chart then starts a new line, and the old one is kept in the database.
- **Half the questions are held out.** No setting is tuned on them, and the chart shows only them. The table shows both halves.
- **The search** is the one readers use, asked for keyword, meaning and both together. The run reads more passages than the first ten, and counts a page that appears twice once, so the first ten are ten different pages.
- **The measures** are nDCG@10, Recall@10 and MRR@10 per question, averaged. The 95% range comes from drawing the books again, many thousands of times with a fixed seed, because questions from one book rise and fall together. A change is called better or worse only when its whole range is clear of zero. With fewer than ten books there is no verdict.
- **Books that are missing** from the library are counted, and that run is not compared with others.
- **What is stored** is the version, the commit when known, the embedding model, the search settings, and a fingerprint of the library and of the text of the books. A run row has no title, term or passage, and the questions are shown by number. The words of the questions are not sent to traces, even when Langfuse is connected.
- **The cost** is two calls to the embedding model for each question, and the run takes minutes on the server. Run it when nobody is waiting for an answer.

Limits. Index terms are words of the book, so they favour search by words, and they are not questions as people ask them. An index does not list every page that would help, so the true scores are higher than the ones shown. The set holds only books with a readable index, so it is not the whole library.

## Not done yet

- Conversations are judged one answer at a time. Whether a follow-up question remembers the one before has no test.
- One person labels. A second opinion on the same answers would show where the definition itself is unclear.
- Claims are labelled in a file. A page for it would be quicker.
- Catalogue entries are checked by code and by reading, but there is no page to mark them good or not.

## What you can say about it

Say what was measured, on how many examples and with which range: "On 60 reviewed questions the right page was cited 85% of the time, likely between 74% and 92%." Those numbers are an example. Use yours, and say so when there are too few.

## When not to build an eval

For one reader, reading is most of the work. Build a measurement only when a mistake is common or costly, may come back, and can not simply be repaired. Never measure "helpfulness" or a mark out of ten: no one can act on it. A model's opinion is not the truth, whichever model it is. Someone who knows the books decides that.

## Read more

The method follows the public teaching of Hamel Husain and Shreya Shankar on evals for applications: <https://hamel.dev/blog/posts/evals/>. The correction for an imperfect checker is from Rogan and Gladen, "Estimating prevalence from the results of a screening test", 1978.
