# Is the AI any good? How Bookhound measures itself

A demo shows that an answer can be good. An eval shows how often it is, and what to fix next. This guide explains the method and gives the steps. It assumes no background.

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

## Step 2. Measure

| Command, run in `ai/` | Answers |
|---|---|
| `uv run bookhound eval retrieval` | Is the right page found? |
| `uv run bookhound eval answers` | Is it cited, and does the agent decline when it should? Which part broke first? |
| `uv run bookhound eval checker` | Can the checker be trusted? |
| `uv run bookhound eval decisions` | Is the optional decision model sure when it says it is? |

Simple things are checked by code: a citation that does not exist, a statement without one. A model judges only what code cannot, one narrow yes or no question at a time.

### Questions about your own books

The questions in the repository are about the sample library. Make your own:

```bash
uv run bookhound eval draft --n 50
```

Each draft gets a different kind of question and a different wording, and must not be answered by the most similar other passage. The drafts go to `evals/golden.jsonl` in your `DATA_DIR`, never into the repository. Open the file, delete what nobody would ask, correct the rest and set `reviewed` to `true`. Add every real question that failed in step 1, and a few that your books do not answer, with `"answerable": false`. A hundred is a good aim.

### Is the checker right?

`statements supported` is one model's opinion of another's work. Before you quote it, compare it with yours:

1. `uv run bookhound eval draft-claims` collects statements from real answers with the passage they cite. Half are ones the checker doubted, as far as there are enough. It does not tell you which.
2. In `evals/decisions.jsonl` in your `DATA_DIR`, replace each `null` with `true` or `false`. Aim for 30 of each in the held out half, so about 120 in all.
3. `uv run bookhound eval checker` gives two numbers: how many good statements it accepts, and how many bad ones it rejects. Accuracy alone would hide a checker that says yes to everything.
4. It then corrects the reported rate for those errors and gives the likely range.

Disagreements are shown for one half of the labels only. Improve the prompt with those. If you also tune on the other half, its score stops meaning anything.

Do this again after changing the model or the prompt. Both change the checker.

## Step 3 and 4. Fix one thing, then compare

Correct an unclear instruction first. It needs no eval. For the rest, change one thing and run the same command again:

```bash
uv run bookhound eval answers --prompt write=v2     # another version of one prompt
uv run bookhound eval retrieval --gate              # fails if search got worse
```

Every run is stored and shown on **Quality**. With Langfuse connected each is also a trace, and every graded answer carries `eval: passed`, so you can open a failure step by step. See [TRACING-GUIDE.md](TRACING-GUIDE.md).

The automatic tests run on every change and hold search to a floor on the sample library. That shows that nothing known has broken. It does not predict how good answers are on your books.

## Not done yet

- Conversations are judged one answer at a time. Whether a follow-up question remembers the one before has no test.
- One person labels. A second opinion on the same answers would show where the definition itself is unclear.
- Reviews stay in Bookhound. They are not sent to Langfuse.

## What you can say about it

Say what was measured, on how many examples and with which range: "On 60 reviewed questions the right page was cited 85% of the time, likely between 74% and 92%." Those numbers are an example. Use yours, and say so when there are too few.

## Read more

The method follows the public teaching of Hamel Husain and Shreya Shankar on evals for applications: <https://hamel.dev/blog/posts/evals/>. The correction for an imperfect checker is from Rogan and Gladen, "Estimating prevalence from the results of a screening test", 1978.
