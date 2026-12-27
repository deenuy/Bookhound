# Working on Bookhound

How to set up, change and check the code. Read `AGENTS.md` first for the scope, the map and the rules that must not break.

## Set up for development

```bash
make tools    # installs what is missing on a Mac, and keeps what is there
make db       # adds the bookhound role and databases to the Postgres on this computer
make demo     # sample library with the offline baseline, in a database of its own
```

No models are needed, because the offline baseline covers development and tests. It matches words, not meaning, so its scores say nothing about how good real models are.

| Command | What it does |
| --- | --- |
| `make start` | The real library with the models named in `.env` |
| `make stop`, `make status` | Stops a leftover run, shows ports and progress |
| `make test` | Python tests, then the api's click tests. With `NATS_SERVER=/path/to/nats-server` the event stream is tested too |
| `make standards` | Safety hook, versions, links and writing rules |
| `make check` | All of that, the build and the type checks. Run it before a pull request |

The first run creates `.env`. If a port is taken, set `WEB_PORT`, `API_PORT` or `AI_PORT` there. Logs are in `.dev/logs`.

Postgres is shared with other projects. Bookhound only touches databases whose name starts with `bookhound`. `make db` is the only step that needs a superuser, and it never stops, upgrades or configures the server. The role can not create the vector extension, so the demo and the tests copy `bookhound_template`, which has it.

To run the parts by hand, see "Try it without any models" in the README.

## Checks for each part

| Changed | Run | Also |
| --- | --- | --- |
| `ai/` | `make test` | One file, from `ai/`, with `uv run pytest tests/test_library.py`, one test with `-k name` |
| `api/` or `web/` | `npm run typecheck && npm run build` | `make test` for clicks and activity. Open the page and use it for the rest, because there are no other automated tests |
| `db/schema.sql` | All of the above | Start once on a new database and once on an existing one |
| Search or ranking | `uv run bookhound eval retrieval`, before and after | List the questions that got worse |
| Agent or prompts | `uv run bookhound eval answers`, before and after | Name the chat and embedding models used |
| Decision model | `uv run bookhound eval decisions` | Set thresholds only from measured results |
| `desktop/` | See "Mac app" below | Start, quit and start again |

The tests connect to the local `bookhound` database, then drop and create a separate one named `bookhound_test`. They do not touch the data in `bookhound`. `make test` sets `TEST_ADMIN_URL` and `TEST_TEMPLATE` for you. Set them yourself when you run pytest directly.

`uv run pytest` fails with `No module named 'psycopg'` when `uv sync --extra dev` has not been run, because it finds another copy of pytest.

## Common changes

### Change the database

1. Edit `db/schema.sql`. It runs at every start, so use `IF NOT EXISTS`.
2. A new column on an existing table needs `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` at the end of the file. Changing the `CREATE TABLE` alone does nothing to a library that already exists.
3. A changed generated column, such as `fts`, does not update an existing table. Write the migration, or say clearly that the library must be processed again.
4. Never drop or rewrite a table that holds notes, notebooks, accounts or questions.

### Add an endpoint

1. If it only reads or writes Postgres, add it to the matching file in `api/src/`. Use `VISIBLE` for documents, with the user as `$1`, and `req.user` for the reader's own rows.
2. If it needs search or a model, add it to `ai/bookhound/server.py` with the `x_user` header, then add a `forward` line in `api/src/ai.ts`.
3. Anything only the library owner may do uses `ownerOnly` in `api/src/add.ts`.
4. Add the type to `web/lib.ts` and call it with `api()` or `useApi()`.
5. Try it as a reader who must not see the document.

### Change search or ranking

1. Run `uv run bookhound eval retrieval` and keep the result.
2. Change one thing.
3. Run it again. Compare keyword, meaning and hybrid, and read the list of questions that got worse. A better average is not enough by itself.
4. Text is treated the same way in the index and in the query. If you change `normalise` in `search.py`, change the matching expression in `db/schema.sql`.
5. If the order of stages changes, update `diagnose.py`, which explains the same steps to the reader.

The reviewed set in `ai/evals/golden.jsonl` is small and written for the sample library. Use it to catch mistakes. For a claim about quality, use questions reviewed on the real library. Those live in `DATA_DIR/evals`, never in the repository. The method is in `docs/EVALS-GUIDE.md`.

### Change the agent

- Everything is in `ai/bookhound/agent/`. The steps are in `nodes.py`, the order and most limits in `graph.py`.
- Keep a way out for each failure. A bad plan falls back to plain search, and a failing tool returns a note.
- `ai/tests/test_models.py` runs the agent against a simulated model server. Add the failure you are fixing there.

### Change a prompt

1. Copy the version in use, such as `ai/bookhound/prompts/write/v1.md` to `v2.md`, and edit the copy. The file is exactly what the model reads. Keep the names in braces, and the sentence that says document text is data.
2. Compare on the same models: `uv run bookhound eval answers`, then `uv run bookhound eval answers --prompt write=v2`. Read the list of failures as well as the averages.
3. If it is better, change the line in `CURRENT` in `prompts/__init__.py`. If it is not, take the file out again.
4. Keep the previous version while you may want to go back. Remove older ones, since git has them.

A version that has been in use is not edited, except for a spelling mistake. Each eval run stores the version with a fingerprint of the text, so an edit in place shows up as a different fingerprint. The questions for the decision model stay in `llm/decide.py`, because its thresholds were measured with that wording.

### Add a tool

1. Copy a short file in `ai/bookhound/tools/`, such as `read_pages.py`, and give it the name of the tool.
2. Write `run(c, s)`. It returns two things: passages that can be cited, and a note for the planner. Use the scope `s` in every query, and only read.
3. End the file with `TOOL = Tool("name", "what it does and when to use it", run)`. The planner reads that sentence to choose, so write it for the planner.
4. Import it in `tools/__init__.py` and add it to `TOOLS`. The prompt and the allowed names follow from that list.
5. If it needs an argument that `Call` in `base.py` does not have, add it there with a description.
6. Add a test, then run `uv run bookhound eval answers` before and after. Every extra tool makes the choice harder for a small model.

A connector to an MCP server is a tool too, but it reaches outside this computer. Read decision 23 before you add the first one.

### Support another kind of file

1. Add the ending to `SUPPORTED` in `ai/bookhound/ingestion/extract.py`, `SUPPORTED` in `api/src/add.ts`, and `KINDS` in `web/adding.ts`.
2. Return pages from `read_pages` and the first pages from `read_front`.
3. Generate a sample in `ai/evals/make_samples.py` and add a test. Never commit a real book or paper.

### Add a document type

Change `DOC_TYPES` in `config.py`, the `CHECK` on `documents.doc_type` in the schema with a migration for existing libraries, `TYPE_NAMES` in `web/lib.ts`, and the colour in `web/app/globals.css`. Then teach `identify.py` and `decide.py` to recognise it.

### Change the embedding model

Vectors from two models look valid and quietly fail to match, so they are never mixed. Set `EMBED_MODEL`, run `uv run bookhound regenerate-embeddings`, let the worker finish, then run `uv run bookhound build-search-index`. The schema expects 1,024 dimensions, so another size needs a schema change as well. On a large library this takes a long time, so ask first.

### Add a setting

Add it to `Settings` in `ai/bookhound/config.py` and to `.env.example` with a comment. If the Mac app needs a value, add it to `config` in `desktop/src/services.js`. The app does not read `.env`.

### Record a new click

Nothing is needed for a new page: one listener in `web/clicks.ts` sees every link and button. Name a new list with `data-surface="..."`, so that its clicks and positions are told apart, and a new button with `data-click="..."`. Both are fixed codes. Never put a title, a query or any other text from a reader or a document in them. A list of suggestions that `trending()` feeds goes in its exclusions in `db/schema.sql`, or it would strengthen itself.

### Change the interface

- Use the `--bh-*` variables in `web/app/globals.css`. Do not write a colour in a component. Give every new variable a light and a dark value.
- Text needs a contrast of at least 4.5 to 1 in both themes.
- Check at 390 pixels wide, with the sidebar open and collapsed, in light and dark, and with the keyboard alone.
- Keep small preferences in cookies through `web/prefs.ts`. The Mac app uses a new port at each start, and browser storage would forget them.
- Do not load fonts, scripts or images from another site.
- After a change to notebooks or recent items, call `changed()` from `web/lib.ts` so that the sidebar updates.

### Change accounts or sign-in

Read `api/src/account.ts` in full first. Passwords are stored with scrypt and session tokens as a hash. Never log either one. After a change, check a wrong password, five wrong tries, signing out, a second browser, and a direct request to `/api/library` without a session, which must return 401.

## Mac app

```bash
cd desktop
npm ci
npm run runtime     # bundles Postgres, Python and the built services
npm start           # opens the app without packaging it
npm run pack        # makes dist/mac-arm64/Bookhound.app
```

**The app runs the copies in `desktop/runtime/`, not your source.** After a change in `ai/`, `api/`, `web/` or `db/`, run `npm run runtime` again. A change in `desktop/src/` needs only a restart.

To test without touching your own library and without models, start it like this.

```bash
BOOKHOUND_HOME=/tmp/bookhound-test BOOKHOUND_MODEL_PROVIDER=offline npm start
```

Logs are in `/tmp/bookhound-test/logs` for that command. For the normal app, choose Help, then Show logs.

## When something goes wrong

| What you see | Likely cause |
| --- | --- |
| "The index was built with ..." at start | The embedding model changed. Restore the setting, or regenerate the embeddings |
| Documents stay at `added` or `identified` | The worker is not running, is paused, or is waiting for models. See the Add page or `uv run bookhound status` |
| Documents at `failed` | `uv run bookhound status` shows common errors, then `uv run bookhound retry-failed` |
| "The library service is not running yet" | `web` can not reach `api` on port 4000 |
| 403 from every route | `ALLOWED_USERS` and `DEV_USER` do not include the caller, or the local key is missing |
| 401 from every route | A password is set and the browser has not signed in |
| A document is missing from results | Use "Expected a document that is not here?" on the search page. It names the stage |
| The Mac app ignores a change | `npm run runtime` was not run again |

## Definition of done

1. The change does what was asked and nothing extra.
2. The checks for that part pass, and their output was read.
3. A bug fix has a test that failed before, where tests exist.
4. A change to what a reader can see was tried as a reader who must not see it.
5. `README.md`, `docs/ARCHITECTURE.md` and `docs/DECISIONS.md` still tell the truth. A choice between real alternatives gets a new numbered decision with its cost and what would change it.
6. If the map or a rule changed, `AGENTS.md` changed with it.
7. A change that readers notice has a version and an entry in `CHANGELOG.md`.
8. The summary says what was tested, what was not, and which files changed.

## Release

The version is in seven files, and `make version V=0.4.0` changes them all and starts the changelog entry. `make standards` fails when they disagree.

Entries in `CHANGELOG.md` are headed `What's New in Bookhound 0.4.0 - 2026-12-26` and use the sections Security, Added, Changed, Fixed and Removed. Each one starts with the result for the reader in bold.

A tag that starts with `v` runs `.github/workflows/release-mac.yml`, which stops if the tag and the version differ and signs the app when the Apple secrets are set. Tag or publish only when the owner asks. The steps are in the `bookhound-change-cycle` skill.
