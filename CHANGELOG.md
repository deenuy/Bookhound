# Changelog

Changes that a person who runs Bookhound would notice, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

Sections are Security, Added, Changed, Fixed and Removed. While the version starts with 0, a new feature or a breaking change raises the second number and a fix raises the third. An entry says plainly when a release needs a database or settings change.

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
