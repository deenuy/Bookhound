# Changelog

Changes that a person who runs Bookhound would notice, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

Sections are Security, Added, Changed, Fixed and Removed. While the version starts with 0, a new feature or a breaking change raises the second number and a fix raises the third. An entry says plainly when a release needs a database or settings change.

## Unreleased

### Added

- **Answers that are easy to read.** The page shows headings, lists, tables and code when an answer has them, and code and tables have a copy button. The instructions for the model still ask for short paragraphs, because a version that asks for more layout made more unsupported statements. While it works you see what it looks for and which books it found. Afterwards that is one line, and the sources are behind a button. Code that is not in your books is pointed out, like any other statement without a source.
- **An answer is no longer lost.** A question is kept when it is asked and shows in Recent at once. Reload or leave the page, and the answer is made to the end and is there when you come back. Only the stop button stops it. No database change.
- **Formulas and coloured code.** LaTeX in an answer is drawn as mathematics by KaTeX, on your own computer. Code has colours.
- **Export a conversation** as PDF or Markdown, with its tables, code, formulas and sources.
- **What to ask next.** Up to three questions follow an answer, and a press asks one in the same conversation. It costs one more call to your model after the answer is shown. `FOLLOW_UPS=false` turns it off.
- **Say whether an answer was good.** Each answer has a thumb up and a thumb down. A thumb down asks what was wrong, with five reasons and a comment, all optional. Verdicts are kept in the new table `answer_feedback`, which the database gets by itself. The comment never leaves it. Reload tabs that were open during the update. See `docs/CLICKSTREAM-GUIDE.md`.
- **One box to search and ask.** A switch says which, and Enter does it.
- **A sharper hound.** The mark is redrawn as clean shapes in the header, the browser tab, the README and the Mac app. The Mac icon is a full square that macOS shapes itself, so it no longer has a ring inside a frame. The browser tab follows light and dark, and Bookhound has a picture of its own on a phone's home screen. See `docs/BRAND-GUIDE.md`.
- **A light Mac app that updates itself.** `make mac-app-deploy` builds the app that shows a library on another computer, and puts it in Applications. A first start asks for the address. New builds are made by GitHub, proved to come from this repository, and installed when the app is closed. There is one app and one icon, whatever the number of updates. See `docs/MAC-APP-RUNBOOK.md`.
- **Ingestion page.** It shows the library in big numbers (books, papers, articles, passages, vectors, storage), the pipeline as one flow with its decisions, its models and the step that runs now, and for each book its state, pages, the models that worked on it, vectors, catalogue entry, whether its cover is original or custom, and how long ago the last step was. The picture names the library, the model and the table behind each step, and ends with how traces, scores and evals lead to a better version. Each part of the page can be hidden. Explanations are behind a small "i". The database gets four new columns by itself, and the first start fills them in for the books you have, without reading a book again. See `docs/INGESTION-RUNBOOK.md`.
- **AI usage.** A new page shows the tokens and the cost of every model call by day, feature, model, step and reader. Enter the price of a paid service and see what your work would have cost there. A budget for a month can stop paid calls. Models on your own computer cost nothing and are never stopped. The table of model calls gets seven new columns by itself. See `docs/USAGE-GUIDE.md`.
- **A calmer sidebar.** Library, My collections and Notebooks start folded and open with their arrow, which this browser remembers. The count of ready documents above your name is gone, and so is the Notes page. Highlights and notes stay in the book, beside the page they belong to.
- **Your profile.** The Account page shows your picture or initials, name, login and location, and counts your questions, searches and books read. Press Edit to change them, and Save keeps every change together. You can choose a time zone, which notifications use too. It also shows the computer that keeps the library, the collections you can see and your signed-in devices, and you can sign out the others. The database gets a location column, an empty table for other sign-in services and a device name on each session by itself.
- **Books that are ready.** The bell tells you when a book can be searched. Every book and every uploaded file has a notification of its own, which says ready, ready with something missing, or failed and why. Books that were ready before this version give nothing. The database gets a new column and a trigger by itself. See `docs/NOTIFICATIONS-GUIDE.md`.
- **Clearer notifications.** The bell opens a list with a picture for each kind of notice, its age, and a blue dot on what is unread. Press the dot to mark one as read. Show only unread hides the rest, here and on the Notifications page, and this browser remembers it.
- **A home page in line.** Recently opened, Recently added and Want to read stand in the middle, under the search box.
- **Recently opened.** The home page shows the last ten books you opened on a line of dates, newest first, with the search that led to each. It is made from the clicks that are already recorded, so it follows the switch on the Activity page. No database change.
- **How far is my library?** `make progress` says how many books are ready, what is being read, what failed and about how long the rest takes. `make progress ASK="when will it finish?"` asks your local model. See `docs/INGESTION-RUNBOOK.md`.
- **What is missing, said out loud.** The Add page, `make progress` and the message at the end of an import now name the books that are ready but not complete. They also say how many files of a kind Bookhound can not read, such as PowerPoint, are in your folders. The database gets two new columns by itself.
- **Read old books again after an update.** Each book remembers which version read it. `bookhound read-outdated-again` queues the older ones. Nothing is stored twice.
- **A database for experiments.** `docs/OPERATIONS-GUIDE.md` shows how to keep `bookhound_dev` next to the library, and how to rename the library's database. `make server` now uses the name in `.env` and no longer assumes `bookhound`.
- **Every book is checked when it is done.** Its words, its code and tables and its vectors are counted against its pages. The results are scores in Langfuse, and `bookhound eval ingestion` checks the whole library.
- **A Services page.** It shows what runs and whether each part answers, with a version and, for the owner, the counts of Critical, High, Medium, Low and unrated advisories. The owner can restart a part on the Mac mini and scan now. Non-owners see names and status only. See `docs/SERVICES-GUIDE.md`.
- **A Node version of its own.** `.nvmrc` names it, and the background services use nvm's copy when there is one.
- **Notifications.** A bell with an unread count shows when an upload finishes, a book you want to read is due, a large import finishes, processing stalls or pauses, several files fail together, or the disk is nearly full. Uploads get one message that updates as its files are read. Reminders can repeat, be snoozed or finished, and wait out quiet hours. Browser messages are opt-in on a button press and work only while Bookhound is open. The database gets four new tables and one function by itself. `docs/NOTIFICATIONS-GUIDE.md` explains it.
- **Find books online.** A new page searches Open Library and the Internet Archive for books you do not have yet, and shows the cover, the details, whether your library already has it, and a link to the source. Off until `ONLINE_SEARCH=on` is set. Only the words typed leave this computer, and only after you press Search online. Firecrawl can be added as an optional web source. No database change.
- **Your library on another computer.** The Mac app can show a library that runs on a Mac mini. It says when it is connected and reconnects by itself.
- **Better catalogue entries.** The first ten pages are read instead of three, and a vision model fills in a missing title or authors.
- **A vision model for scans.** Set `OCR_MODEL`, for example to `glm-ocr`. Its text is used only where the built-in text recognition agrees.
- **A read-only MCP connector.** `bookhound mcp-serve` lets Claude Code, Claude Desktop and your own scripts search your library. Off until `MCP_SERVER=on`, with one credential per project. On the Mac mini, `bash infra/services.sh mcp` runs it as a background service. `docs/MCP-SETUP-RUNBOOK.md` sets it up from a fresh clone. The tools cannot write, and the JSON Schema contract is in `docs/mcp-connector.schema.json`. See `docs/MCP-GUIDE.md` and `docs/MCP-CLIENT-RUNBOOK.md`.
- **Every AI step can be followed.** Ingestion, search, recommendations and answers are graphs, and Langfuse shows each run step by step with quality scores. Text is withheld by default.

- **Extra copies out of the way.** Set `DUPLICATES_DIR` and second copies of a book are moved there, with a list of what came from where.
- **Activity.** A new page shows what you come back to, your last 30 days and each click as it happens, and these feed the suggestions. Clicks are kept as ids on your own computer, never as text. You can download them, delete them or turn recording off. The database gets one new table and two columns by itself.
- **An optional event stream.** Set `NATS_URL` to send clicks through a NATS JetStream server on the same computer. Without it they go straight to the database.
- **Logs you can follow.** Every service writes one line per event. A reader's error ends with a reference, and `bookhound logs --request`, `--document` or `--run` shows what happened. `docs/LOGGING-GUIDE.md` says what is never logged, and the logs are rotated once an hour.
- **Review answers.** A new page, reached from Quality, shows your own answers one at a time. Say what went wrong first, name the kinds of mistake, and see which is most common.
- **A check on every catalogue entry.** `bookhound eval identification` finds titles, authors and summaries that are clearly wrong. Quality shows the counts.
- **A checker that is itself checked.** `bookhound eval checker` compares the check behind "statements supported" with your labels and corrects what it reports. Results on Quality now show a likely range. `docs/EVALS-GUIDE.md` explains the method.
- **A runbook for evals**, in `docs/AI-EVAL-RUNBOOK.md`: how to read traces, label answers in Bookhound and in Langfuse, and run every test.
- **Mac mini services from make.** `make server-start`, `make server-stop`, `make server-restart` and `make server-status` start, stop and check the launch agents in order, each one checked before the next. Status gives one line per part, exit codes 0 to 3, and `JSON=1`. A stop keeps them stopped after a restart of the Mac. After the update, run `bash infra/services.sh` once, so the agents get the wait for Postgres. `docs/OPERATIONS-GUIDE.md` has the cheat sheet and the restart test.
- **A guide to clicks and reviews**, in `docs/CLICKSTREAM-GUIDE.md`: how it works, a runbook for developers and a walkthrough for an interview.
- **A first-time guide to the traces**, in `docs/TRACING-GUIDE.md`, and `bookhound draw-graphs` to draw every graph from the code.
- **One command for the first set-up, and one for a clean start.** `make setup` prepares a computer, and `make clean-start` installs every package again and starts, without touching your library.
- **A guide to the settings.** `.env.example` explains every variable with an example, and `docs/SETTINGS-GUIDE.md` has three complete samples.
- **Checks for known vulnerabilities.** `make audit` lists them for the Node and Python packages, and `make audit-fix` updates those that have a fix. GitHub runs the same check every day, and the README shows the result.

### Changed

- **A quieter Ingestion page and sidebar.** Cards of one size, lines instead of boxes in the table, a filter that reads at a glance, and the same look in light and dark. The colours are the brand's, and every space and size is in one file, `web/app/tokens.css`. No database change.
- **A calmer home page.** The three suggested questions under the search box are gone.
- **An answer is not cut off when you close the page.** It is made to the end and saved. Before, leaving stopped it.
- **Code and tables keep their lines in passages.** They were joined into one line before. Books that were already read keep the old passages until `bookhound reprocess-document ID`.
- **Books are finished one at a time, and scans wait until last.** Before, no book could be asked about by meaning until every book had been read.
- PDFs that draw every letter as a shape were marked ready without any text. They are read like scans now.
- Some EPUBs failed with "No text found" although they have text, because their package file writes its tags with a prefix. They are read now. Run `bookhound retry-failed` once.
- A file without a chapter list gets one from its numbered headings, for the chapter shown with each passage.
- Indexing gives way while you ask questions, and continues where it stopped.
- The Mac mini services wait for Postgres when they start, instead of crashing until it answers. Reinstalling them no longer races launchd, and the Serve step leaves other entries alone.

### Fixed

- **C++ and C# are names, not the letter C.** Search finds names that end in a sign as they are written, also with quotation marks, OR and a leading minus, and counts only those passages.
- **The exact title comes first.** A document that only mentions your words in its summary is now listed after the passages, no longer as if it had that name. The MCP connector calls such a match `summary`.
- **Fewer far-fetched matches by meaning.** `MIN_SIMILARITY` is now 0.5, measured with the default embedding model. An `.env` file that sets it keeps its own value, so change it there. A made-up word can still find a few passages.
- **Search says what it can not see yet.** A book that waits to be read is marked, and an empty result says how much of the library is read. A new search keeps Exact words, Meaning and the kind of document.
- **Time left counts scanned pages.** The Add page now uses the same estimate as `make progress`, and says when it waits because you asked a question.
- **Better titles and authors for new books.** A publisher's template text, such as "AUTHOR NAMES HERE", is no longer taken for a name. Authors separated by a bar are split, a scrambled accent is repaired, and one large word on a cover is no longer the whole title.
- The title filter in the Library works while you type. Quoted text no longer ends in the middle of a word. The message that processing has stopped is marked as read once it goes on.
- One bad file can no longer hold up the library. A file that crashes the worker, or keeps it busy for 25 minutes without a finished page, is left out after three tries.
- A scanned page that was once stored blank is read again, and a document that failed gets a drawn cover.
- An EPUB that was unpacked into a folder is added as one book, not as loose web pages.
- The services keep working after Postgres restarts.
- Summaries describe the book. Before, many repeated the author's thanks or the publisher's address. Titles no longer hold a whole cover, and authors named in the file name are found.
- An answer from a model that could not be used now shows as a warning in its trace, and counts as an error on Quality.
- A model or database that is down no longer uses up the three attempts of every document, and the worker waits longer between tries when the database is away.
- Stopping a service no longer leaves a document locked for half an hour. The worker gives it back at once.
- Errors say what happened and what to do. The reader no longer sees Python or database messages, and a failed request always quotes its reference.
- Logs no longer carry file names, folder names, questions or logins, and a model call that fails is logged once with its cause.
- A damaged EPUB fails with a clear message, not with "'NoneType' object has no attribute 'group'".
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
