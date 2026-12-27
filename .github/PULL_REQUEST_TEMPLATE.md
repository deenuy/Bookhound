## What changes, and why

<!-- One or two sentences. Link the issue: Fixes #123 -->

## How it was checked

<!-- Commands you ran and what they printed. For search, prompts or the agent, add the eval results from before and after, and the questions that got worse. -->

## Not tested

<!-- Real models, a Mac and a large library are the usual gaps -->

## Status

Docs: Updated | Checked, still true
Decisions: Updated | No impact
Checks: Passed | Failed (what) | Not run (why)

## Checklist

- [ ] The title is one sentence a reader would understand, with the version if it was raised
- [ ] A change that readers notice has an entry in CHANGELOG.md
- [ ] `make check` passes
- [ ] A bug fix has a test that failed before, where tests exist
- [ ] Any query that returns document text or titles uses `Scope.where()` or `VISIBLE`, and was tried as a reader who must not see it
- [ ] README, `docs/` and `AGENTS.md` still tell the truth
- [ ] No copyrighted or personal files, and a new dependency has a reason and a licence that fits Apache 2.0
