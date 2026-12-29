# Contributing

Bug reports, sample files that break extraction, and searches that fail are as useful as code. Everyone who takes part follows the [code of conduct](CODE_OF_CONDUCT.md).

Looking for a place to start? Try an issue labelled `good first issue` or `help wanted`, or an item in [ROADMAP.md](ROADMAP.md).

## Before a large change

Open an issue first. `docs/DECISIONS.md` records what was chosen and what would change the choice. If you want to change one, start from the condition written there.

## Set up

```bash
./setup.sh    # tools, .env, database and packages, then a check that all of it works. On Windows: setup.ps1
make demo     # a sample library with no models
make check    # tests, build and type checks
make audit    # known vulnerabilities in the packages
```

"By hand" in the README has the same steps by hand.

## What a change needs

- **Search or ranking:** run `bookhound eval retrieval` before and after, and put both results in the pull request, with the questions that got worse. A better average is not enough by itself.
- **Prompts or the agent:** run `bookhound eval answers` before and after, and name the models you used.
- **Ingestion:** add a small sample that failed before. Generate it in `ai/evals/make_samples.py` so that no copyrighted file enters the repository.
- **Permissions:** every query that returns text or titles must go through `Scope.where()`, or `VISIBLE` in the API. Add a test for a reader who must not see the result.
- **A new dependency:** say why the code can not be written in a few lines instead, and name its licence.

Keep the code short and use plain words in the interface. Add your name to [AUTHORS.md](AUTHORS.md) in the same pull request. Contributions are accepted under the Apache License 2.0, as section 5 of the licence describes.
