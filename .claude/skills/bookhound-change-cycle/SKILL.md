---
name: bookhound-change-cycle
description: Takes a Bookhound change from an idea to a merged pull request, and cuts a release. Use before creating a branch, when committing, pushing, opening or merging a pull request, when raising the version or writing the changelog, and when asked to release.
---

# Bookhound change cycle

One change at a time, each kept in a pull request, so that no work is lost or overwritten.

## Before you start

```bash
git fetch -q --prune
git status --short                                     # clean, or only this change
git rev-list --left-right --count main...origin/main   # 0 0
gh pr list --author @me --state open                   # finish an open one first
```

Decide what kind of change it is.

| Kind | Needs | Version |
| --- | --- | --- |
| Fix that restores documented behaviour | A test that failed before, where tests exist | Third number |
| New or changed feature | README and docs in the same change | Second number |
| Choice between real alternatives | A numbered entry in `docs/DECISIONS.md` | As above |
| Docs, tests or tooling only | Nothing more | None |

## Make the change

1. `git checkout main && git pull --ff-only && git checkout -b fix/short-name`, or `feat/`, `docs/`, `chore/`.
2. Make the smallest change that does the job. Report anything else you find instead of fixing it here.
3. If readers would notice it, run `make version V=0.3.1` and write the entry in `CHANGELOG.md`.
4. Run `make check`, and the evals that `INSTRUCTIONS.md` lists for that part.

If the same check fails after three attempts, stop. Say which check, the last error and what you tried.

## Write it down

A changelog entry is for readers, not for programmers. Start with the result in bold, then say what was wrong and what happens now. No file names.

> - **Folders on an unplugged drive stay in the library.** Before, their documents disappeared until the drive came back.

The commit title is one sentence that a reader would understand, with the version when there is one. The body says why, and lists the parts that changed.

> Folders on an unplugged drive stay in the library (0.3.1)

## Commit and open a pull request

```bash
git add path/one path/two          # by name, never -A
git commit
git push -u origin fix/short-name  # only when the owner has asked
gh pr create --fill --label bug
```

The title of the pull request is the commit title. The body follows the template and ends with these lines.

```text
Docs: Updated | Checked, still true
Decisions: Updated | No impact
Checks: Passed | Failed (what) | Not run (why)
Not tested: what, and why
```

## Merge

Only after the owner agrees and the checks pass.

```bash
gh pr checks --watch
gh pr merge --squash --delete-branch
git checkout main && git pull --ff-only
```

If `main` moved and the same files changed on both sides, stop and report before merging.

## Release

Only when the owner asks, from `main`, after `make check` passes.

```bash
git tag -a v0.4.0 -m "Bookhound 0.4.0" && git push origin v0.4.0
```

The tag starts `.github/workflows/release-mac.yml`. It refuses a tag that differs from the version in the files. The app is signed and notarised only when the Apple secrets are set, so say which one happened. Then publish the changelog entry as the release notes.

```bash
awk "/^## What's New/ {n++} n == 1" CHANGELOG.md | tail -n +2 > /tmp/notes.md
gh release create v0.4.0 --title "What's New in Bookhound 0.4.0" --notes-file /tmp/notes.md
```
