# Bookhound

Bookhound is an open source, local-first app for searching, reading and questioning a private library of PDFs, EPUBs and papers.

@AGENTS.md

## How to work here with Claude Code

The section above is loaded in every session. It holds the scope, the map of the code and the rules that must not break. Two more files are read only when they are needed.

- Read `INSTRUCTIONS.md` before you change code. It has the setup, the steps for common changes and the checks for each part.
- Read `docs/DECISIONS.md` before you replace a library, a database, a model or a protocol. Most of the obvious alternatives were considered, and some were measured.

### Safety hook and skill

- A hook checks every command and edit. When it stops you, read the reason and choose another way. Do not reword the command to get past it. When it asks, the owner is deciding, so wait.
- Use the `bookhound-change-cycle` skill for branches, commits, pull requests, versions and releases.
- Use the `bookhound-agent-memory` skill before adding anything an agent should remember, and `bookhound-agent-triggers` before anything runs an agent by itself. Use `bookhound-agent-harness` to review or design an agent.
- Use the `bookhound-observability` skill to read a run, and when a new AI step is added.
- Use the `bookhound-evals` skill when an answer, a search result or a book looks wrong, and before and after a change to a prompt, a model, search or ingestion.

### Before editing

- Say in a sentence or two what you will change and which services it touches. Use plan mode when a change touches more than one of `ai/`, `api/`, `web/` and `desktop/`, or changes `db/schema.sql`, permissions, sign-in or the embedding model.
- Read the file you are about to change and the test that covers it. Files are short on purpose, so read them whole.
- Search for an existing helper first. `web/lib.ts`, `web/components/ui.tsx`, `api/src/db.ts` and `ai/bookhound/db.py` hold most of them.

### While editing

- Make the smallest change that solves the problem, and leave unrelated code alone.
- Edit the source, never the built copies in `desktop/runtime/`, `web/public/pdfjs/` or `web/.next/`.
- Never run a command that deletes a database, a library folder or the `library-data` folder without asking. Notes and highlights exist only in the database.
- Do not start a full ingest of the real library to test something. Use the sample library or `--limit`.

### Before saying it is done

- Run the checks for the part you changed, listed in `INSTRUCTIONS.md`, and report what they printed.
- Say plainly what you did not test. Real models, a Mac and a large library are the usual gaps.
- When only some files changed, name those files. Do not package the whole project again unless asked.
- Commit or push only when asked.
