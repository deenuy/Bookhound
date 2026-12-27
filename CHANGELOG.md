# Changelog

Changes that a person who runs Bookhound would notice, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

Sections are Security, Added, Changed, Fixed and Removed. While the version starts with 0, a new feature or a breaking change raises the second number and a fix raises the third. An entry says plainly when a release needs a database or settings change.

## Unreleased

### Added

- **Your library on another computer.** The Mac app can show a library that runs on a Mac mini. It says when it is connected and reconnects by itself.
- **Better catalogue entries.** The first ten pages are read instead of three, and a vision model fills in a missing title or authors.
- **A vision model for scans.** Set `OCR_MODEL`, for example to `glm-ocr`. Its text is used only where the built-in text recognition agrees.

- **Every AI step can be followed.** Ingestion, search, recommendations and answers are graphs, and Langfuse shows each run step by step with quality scores. Text is withheld by default.

- **Extra copies out of the way.** Set `DUPLICATES_DIR` and second copies of a book are moved there, with a list of what came from where.

- **Activity.** A new page shows what you come back to, your last 30 days and each click as it happens, and these feed the suggestions. Clicks are kept as ids on your own computer, never as text. You can download them, delete them or turn recording off. The database gets one new table and two columns by itself.
- **An optional event stream.** Set `NATS_URL` to send clicks through a NATS JetStream server on the same computer. Without it they go straight to the database.
- **Review answers.** A new page, reached from Quality, shows your own answers one at a time. Say what went wrong first, name the kinds of mistake, and see which is most common.
- **A checker that is itself checked.** `bookhound eval checker` compares the check behind "statements supported" with your labels and corrects what it reports. Results on Quality now show a likely range. `docs/EVALS-GUIDE.md` explains the method.
- **A guide to clicks and reviews**, in `docs/CLICKSTREAM-GUIDE.md`: how it works, a runbook for developers and a walkthrough for an interview.
- **A first-time guide to the traces**, in `docs/TRACING-GUIDE.md`, and `bookhound draw-graphs` to draw every graph from the code.

### Changed

- Indexing gives way while you ask questions, and continues where it stopped.

### Fixed

- An EPUB that was unpacked into a folder is added as one book, not as loose web pages.
- The services keep working after Postgres restarts.
- Every cover on a shelf has the same height, and a book without a cover yet shows its title on its own page.

## What's New in Bookhound 0.3.0 - 2026-12-26

The first public release.

### Added

- **Search that explains itself.** Keyword and meaning search work together. Results are grouped by document, show why they matched, and open into every match by chapter. When a document is missing from the results, Bookhound names the stage that lost it.
- **Answers with evidence.** Every claim cites the exact page and is checked against it. If the library does not hold the answer, Bookhound says so.
- **A library that builds itself.** Add folders or drop in PDF, EPUB, text, Markdown, HTML and saved email. Each file is identified, read, with OCR for scans, and indexed.
- **Reading, notes and notebooks.** Built-in PDF and EPUB readers with highlights and bookmarks, and notebooks that narrow a search to chosen documents.
- **Shelves that look like shelves.** Covers stand in rows with your progress under them. Books keep their own covers, and papers get a clean drawn one.
- **Reading lists and collections.** Want to read, Reading now and Finished, the last two as a timeline, and your own collections such as LLM or Journals. A filtered list can be added to a collection in one go.
- **Private by design.** Models run on your computer through Ollama. A folder can opt out of AI, and an account can have a password.
- **Two ways to run it.** A Mac app with everything inside, or a server on a Mac mini reached through Tailscale.
- **One command for each job.** `make` sets up, runs, tests and packages the project, and shares a Postgres server with other projects.

### Known problems

- Tested on Linux with small sample libraries. The Mac app, the Mac mini scripts and real models have not been tested on a Mac yet.
- With `RERANK_MODEL` set, search can send passages from a collection that opted out of AI to the reranker on your computer. It is empty by default. Leave it empty if you have such a collection.
