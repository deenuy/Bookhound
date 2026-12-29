# Which way to show an answer is better?

The same questions are asked twice: A gives running text and B gives typed blocks (`ANSWER_MODE`). Then the screens a reader would see are compared. It measures and changes nothing: not the search, not the writer.

```bash
cp evals/visual_ab/cases.example.yaml evals/visual_ab/cases.yaml   # then write questions about your own library
make start                                                          # in another terminal, with DEV_USER=eval, so that the page opens the test answers
make eval-visual-ab
```

It takes hours with a local model. `AB_RUN=evals/visual_ab/runs/NAME` goes on with a run that was stopped. The questions, answers and pictures come from your library, so git leaves them out.

| Step | Does |
|---|---|
| `run.py` | Asks each question both ways three times, at temperature 0 with a fixed seed. The two ways follow each other and take turns in going first. It stops at the start when no passage holds the words of a question |
| `shots.mjs` | Opens each answer on the real page in the Chrome that is installed, at the size of a computer and of a phone. Measures the words on the screen and whether the key answer is in view. Hides the duration, which would tell the judge something that is not on trial. `PAGE_A` and `PAGE_B` may be two versions of the page |
| `judge.py` | `pairs`: a model that sees pictures compares both screens, twice, with the places swapped. Only a verdict that stays the same counts. `faithful`: the judge of the evaluation pipeline reads each answer against its passages. Needs `JUDGE_MODEL`, best from another family than `CHAT_MODEL` |
| `report.py` | `report/index.html` with the goals, the numbers with their 95% intervals and the pictures, and `report/SUMMARY.md`. Repeat it after you rated the pairs |
| `review.py report` | Twelve pairs without labels for a person. Ratings are kept in `report/human_ratings.json`, and the report then says how far the judge and the person agree |

## Read the numbers with care

- An interval draws whole questions, because three repeats of one question are not three independent questions. With about thirty questions it is wide, and a goal of 2 points can be missed by chance.
- Time depends on what else the computer does. The tokens written for the answer and its check do not, so the report shows both.
- Citation precision is the opinion of the checker inside Ask, and faithfulness that of the judge. Neither is a person.
- In Langfuse the answers have the tags `eval:visual_ab`, `mode:A` or `mode:B`, `case_id:…` and `intent:…`.
