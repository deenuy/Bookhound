# Product requirements

What a feature is for, what it must do, and how to tell that it does. How it is built is in [ARCHITECTURE.md](ARCHITECTURE.md), why it is built that way is in [DECISIONS.md](DECISIONS.md), and what comes next is in the [roadmap](../ROADMAP.md).

Older features are described in their own guides and are added here when they change.

- [Recently opened](#recently-opened)
- [Ask your library](#ask-your-library)
- [Answers that fit the question](#answers-that-fit-the-question)
- [Export a conversation](#export-a-conversation)
- [Feedback on answers](#feedback-on-answers)
- [Books that are ready](#books-that-are-ready)
- [Your profile](#your-profile)
- [AI usage](#ai-usage)

## Recently opened

**State:** released.

### The need

A reader searches, opens a book, and moves on. A day later they want that book again and remember roughly when they had it open, or what they searched for, but not its title. The list of recent searches holds the words and not the books. **Continue reading** holds only books in which a page was read.

### What it must do

| Number | Requirement |
|---|---|
| R1 | The home page shows a horizontal line of the books opened last, newest first, below the search box |
| R2 | It holds up to ten books. The oldest drops off when another is opened |
| R3 | Each book appears once, at the time it was last opened. Opening it again moves it to the front |
| R4 | Each entry shows the day and time, the cover and the title. Today and yesterday are named, and older days show the date |
| R5 | When a search led to the book, its words are shown, and pressing them runs that search again |
| R6 | It counts a book opened from anywhere in the app: search results, the library, a shelf, a suggestion or a citation |
| R7 | A new opening shows without reloading the page, also when it happened in another tab |
| R8 | It works by touch, trackpad and keyboard, on a phone and in dark mode |

"Books" means every kind of document in the library, papers and articles included.

### Where the data comes from

The recorded clicks, and nothing else. No new table and no second record of what someone did. The query is described in the [clicks guide](CLICKSTREAM-GUIDE.md#how-recently-opened-is-made).

### Privacy

- A reader sees only their own books, and never one they may no longer open.
- With recording off, nothing is added, and the section says so.
- Deleting the activity empties it. Taking a search out of **Recent** removes its words here.

### Left out

- Books opened by typing an address or from another program, because no click is recorded.
- More than ten books, filters, and removing a single book. The **Activity** page has the latest clicks.
- The section on the search results page, where it would push the results down.

### How to tell that it works

The automated test is "recently opened shows each book once" in `api/test/activity.test.ts`. It covers R2, R3, R5 and the privacy rules. By hand:

1. Search for something, open a result, and go back to the home page. The book is first, with today's time and the words of the search.
2. Open an older book from the line and go back. It has moved to the front and appears once.
3. Turn recording off on the **Activity** page and open another book. The line does not change, and says that recording is off.

## Ask your library

**State:** built and in `main`.

### The need

An answer from a local model takes a minute or more. Without a sign of what is happening it looks broken. A long answer in plain text is hard to scan, code in it can not be copied, and a full list of sources under each answer pushes the next question out of sight.

### What it must do

| Number | Requirement |
|---|---|
| A1 | One box searches or asks. A switch shows which, and Enter does it |
| A2 | While it works, the page shows what it looks for, each search, the books found and the time so far |
| A3 | When the answer starts, this folds to one line, such as "Worked for 1m 7s", that opens again |
| A4 | The page shows headings, lists, tables and code when an answer has them. Which form an answer takes is under [Answers that fit the question](#answers-that-fit-the-question). Code, tables and the whole answer can be copied |
| A5 | Each statement links to the page it came from |
| A6 | The sources are behind a button with their number |
| A7 | Statements and code that the passages do not support are always shown, never behind a button |
| A8 | Up to three questions to ask next follow the last answer. A press asks one in the same conversation |
| A9 | The box stays in reach while a long answer is read, and an answer can be stopped |
| A10 | Beside an open book the same answers fit the narrow panel, and a citation turns to its page |
| A11 | A question is kept when it is asked, and appears in **Recent** at once |
| A12 | Leaving or reloading the page does not stop an answer. Coming back shows it where it is now. Only the stop button stops it |
| A13 | A question that was stopped, or cut off by a restart, says so and can be asked again with one press |
| A14 | Formulas in LaTeX are drawn as mathematics, inside a sentence, in a table or on their own line, and can be copied as LaTeX |
| A15 | Code shows its language and has colours for comments, text, numbers and common words. Copying gives the plain code |

### How the workflow supports it

The LangGraph workflow is plan, search, reflect, write, verify and then suggest. An answer is saved and shown when it is checked, so the questions to ask next never delay it. The drawing is in [ARCHITECTURE.md](ARCHITECTURE.md).

### Safety

- Everything runs on the owner's computer, and the assistant only reads.
- Text from a model or a book is never run as HTML, and an address in it is not made a link.

### Left out

- Pictures and pages from the web in an answer.
- A message when an answer is ready after the reader left the page.

### How to tell that it works

The automated tests are in `api/test/markdown.test.ts` and `ai/tests/`. Whether the writing got better or worse is measured with `bookhound eval answers`, as the [evals guide](EVALS-GUIDE.md) explains. By hand: ask for a comparison with an example in code. Watch the books appear, copy the code, open the sources, and press one of the questions below.

## Answers that fit the question

**State:** released in version 0.7.0. `ANSWER_MODE=prose` gives running text as before. The comparison with running text below says whether it stays the default.

### The need

Every answer came out as paragraphs. A reader who compares two methods wants a table, one who asks what a term means wants a definition, and one who asks which books they own wants the books. In running text the reader has to find the answer inside the answer, and has to match a number in brackets with a list further down.

### What it must do

| Number | Requirement |
|---|---|
| F1 | An answer is made of typed parts: summary, comparison table, definition, quotation, list of books, steps, "not in your library", and plain text for the rest. The answer service says what each part is, and the page decides how it looks |
| F2 | The direct answer comes first, in at most three sentences |
| F3 | The kind of question decides which parts are allowed and which one has to be there. The table below is kept in one place in the code, `agent/kinds.py` |
| F4 | The kind of question changes only the form. What is searched, and in which books, stays the same |
| F5 | Every statement, and every cell of a table, has its own source. The source names the book and page, opens it there, and shows the passage when the pointer or the keyboard is on it. A cell that its source does not back says "Not covered", and the reader is told how many there were |
| F6 | A source that is not among the passages found is dropped and counted, before any model checks the answer. A quotation is shown only when its words stand in the passage |
| F7 | A list of books comes from the catalogue. A model may choose among the books found, and never writes a title |
| F8 | What the passages do not cover is said once, by name, and the rest is answered. A summary of a named book or paper uses only that one |
| F9 | A matter of form never costs the reader the answer. A form that can not be used is asked for once more, and then the answer is running text |
| F10 | The questions to ask next are short buttons. The whole question shows on hover and is what gets asked |
| F11 | A table fits a phone and the narrow panel beside an open book, without scrolling sideways |
| F12 | A page or program that knows only text still gets the whole answer as text. Copying, exporting and the search in old answers use that text |
| F13 | A greeting or a thank you gets a short reply, and nothing is searched |

| Kind of question | Has to have | May have |
|---|---|---|
| On a subject | summary | steps, a quotation, further points |
| About one book, or in an author's words | summary | a quotation, further points |
| Comparison | summary and a table with a column for each thing compared | |
| What a term means | definition | a quotation, further points |
| Summary of a book | summary | its parts in order |
| Which books | list of books | |
| Not in the library | what was searched, and that it is not there | |
| Greeting | one short line | |

A follow-up such as "and for papers?" takes the kind of the question before it.

### How to tell that it works

- `ai/tests/test_blocks.py` has one question of each kind, the broken forms, and the sources and quotations that have to be dropped. `web/test/answer.test.ts` has the page's side.
- **Format compliance** on the Quality page is the share of answers with the form their question asks for. Running text in its place counts against it. The goal is 95%.
- The comparison with running text, `make eval-visual-ab`, asks the same questions both ways and compares the screens. Blocks stay the default when all of this holds: preferred in 60% of the pairs that are no tie, at least 30% fewer words on the screen, the answer in view without scrolling in 90%, running text needed in at most 5%, citations and support no worse than 2 points, no more questions declined, and at most 10% slower.

### Left out

- Charts and pictures. The passages are text, and a chart would show numbers that nobody can check.
- Blocks that a reader can edit or rearrange.

## Export a conversation

**State:** built and in `main`.

### The need

An answer is often wanted somewhere else: in notes, in a document, or in a message to a colleague. Copying from the page loses tables, code and formulas.

### What it must do

| Number | Requirement |
|---|---|
| E1 | **Export** below the last answer saves the whole conversation as PDF or Markdown |
| E2 | Markdown keeps tables, code blocks with their language, and formulas in LaTeX, which stand between dollar signs because most editors read that |
| E3 | A PDF shows headings, tables, code and formulas as on the page, always in light colours, with text that can be searched and copied |
| E4 | Both hold the question, the answer, the sources with their page, and the statements that the sources do not back |
| E5 | The file is named after the first question |
| E6 | Beside an open book, Markdown is offered. The page there also shows the book, which does not belong in the file |

### Privacy

- The file is made in the browser. Nothing is sent anywhere.
- It has the title and page of each source and no address of the server.

### How to tell that it works

The automated test is "a conversation as a Markdown file" in `api/test/markdown.test.ts`. By hand: ask something whose answer has a table, code and a formula, and export both files. Open the Markdown in an editor that shows LaTeX, and search the PDF for a word from the code.

## Feedback on answers

**State:** built and in `main`.

### The need

A reader sees at once whether an answer helped. Without a quick way to say so, the only signal is that they asked again. A bare "no" does not tell what to fix.

### What it must do

| Number | Requirement |
|---|---|
| F1 | Every saved answer has a thumb up and a thumb down, on the Ask page and beside an open book |
| F2 | One press is enough. It is saved at once, and pressing it again takes it back |
| F3 | A thumb down opens a small panel: Out of date, Inaccurate, Wrong sources, Too long, Too short, and a comment |
| F4 | Several reasons can be chosen. Reasons and comment are each optional, and closing the panel keeps the thumb |
| F5 | Each verdict is stored with the answer, the page and the LangGraph workflow that wrote it |
| F6 | The presses are in the clickstream like any other button |
| F7 | It works by touch and keyboard, on a phone and in dark mode |

### Privacy

- Only the reader who got the answer can judge it.
- The comment stays in Postgres. Clicks, logs and Langfuse get the verdict and the reason codes at most.
- A verdict stays when the activity is deleted, because it belongs to the answer. Removing the conversation removes it.

### How to tell that it works

The automated tests are in `api/test/feedback.test.ts`. By hand: press the thumb down, choose two reasons, send, and reload. The thumb is still down, and `answer_feedback` has one row with both reasons.

## Books that are ready

**State:** built and in `main`.

### The need

A folder fills, and the library is read for hours. The reader wants to know what became of each book, by name, without hearing about books they may not open.

### What it must do

| Number | Requirement |
|---|---|
| B1 | A book that becomes ready for the first time gives its readers one notification, after the check at the end of ingestion |
| B2 | A book that is ready but not complete says so |
| B3 | A retry, a re-read or a restart gives no second notification |
| B4 | Every book has a notification of its own. Books are never put together in one, however many arrive |
| B5 | Pressing the notification opens the book |
| B6 | Books that were ready before this version give nothing |
| B7 | Each uploaded file has one notification, which follows it until it is ready or has failed. The person who uploaded it is not told twice |
| B8 | A book that failed is told to the owner, by name and with the reason, and again only when it fails again. A notification that can not be written never slows or fails a book |
| B9 | The bell opens a list with a picture for each kind, the age, and a dot on what is unread. The dot marks one as read, and one button marks all |
| B10 | Show only unread hides the rest. The choice is remembered in this browser and holds for the panel and the page |

### Privacy

- A reader hears only about books they may open. The notification holds the id, and titles are looked up when it is read.
- A book that is withdrawn leaves no name.

### Left out

- E-mail and messages outside the app.

### How to tell that it works

The automated tests are in `api/test/notify.test.ts` and `ai/tests/test_notify.py`. By hand: add three files at once, and each has a notification of its own that ends as ready or failed.

## Your profile

**State:** built and in `main`. Sign in with Google is the next step and is not built.

### The need

Everything a reader does belongs to that reader: questions, searches, books opened, notes and notifications. The reader wants to see that it does, under their own name, and wants to find it all again when the way to sign in changes.

### What it must do

| Number | Requirement |
|---|---|
| P1 | The profile page shows the picture, name, login, location and role of the reader |
| P2 | Without a picture, the first letters of the first and last name are shown |
| P3 | The reader can change the name, the location and the picture. The location is what the reader types. It is never detected or looked up |
| P4 | The page counts the reader's own questions, searches and books read, and leads to them |
| P5 | Until the reader enters a name, the name from Tailscale or the computer is used |
| P6 | One key, the login, joins a reader to everything they made. It never changes |
| P11 | The reader chooses a time zone from the list. This computer's zone is offered. The server keeps only a zone name the system knows |
| P12 | The zone is kept once, with the notification settings, which use it for quiet hours and the digest. Until one is saved, the page offers this computer's zone and does not claim that one was chosen |
| P13 | The Library part shows the role, the computer that keeps the library, the collections the reader may see, and when the history began |
| P14 | The Security part shows how the reader signs in, the password, and the devices that are signed in. The reader can sign out every other device. A session token never leaves the server |
| P15 | Each reader sees and changes only their own profile, zone and devices. Another reader's are never shown |
| P16 | The page is made of cards with one row for each fact, and long forms stay closed until they are asked for. The menu at the lower left leads to the account, preferences, notifications and help, and signs out |
| P17 | The profile can only be read until the reader presses **Edit**. Then **Save** keeps every change together, the picture too, and **Cancel** keeps none |

### Sign in with Google, when it is built

| Number | Requirement |
|---|---|
| P7 | The first sign-in with a verified address that is also the login of a reader leads to that reader, with the whole history. Nothing is copied or moved |
| P8 | After that, the reader is found by the id that Google gives a person, not by the address, because an address can change |
| P9 | Only people the owner has allowed get in, whatever Google says |
| P10 | A picture or name that the reader chose here is not replaced by the one from Google |

### Data

| Table | Holds |
|---|---|
| `accounts` | One row for each reader: name, location, picture, an optional password |
| `sessions` | The devices that are signed in: a hash of the cookie, the browser's short name and when it signed in |
| `notification_prefs` | Holds the time zone, with the notification settings |
| `identities` | Who that reader is at another sign-in service. Empty until Sign in with Google exists |

The page uses `GET /api/me`, `GET /api/account`, `GET` and `POST /api/account/profile` (name, location, zone and picture), `GET /api/account/photo`, and `GET` and `DELETE /api/account/sessions` for the devices. The notification settings take the browser's zone only as a first guess (`zone_guess`).

### Privacy

- The profile stays in your database and is shown to nobody else.
- Sign in with Google will tell Google when a reader signs in. That is why a local password was chosen first (decision 19), and it stays possible to run without Google.

### How to tell that it works

The automated tests are in `api/test/account.test.ts`. By hand: change your name, location and time zone, and see them in the menu at the lower left. Set a password, sign in on a second browser, and sign out the other device from the Security part.

## AI usage

**State:** built and in `main`.

### The need

Today every model runs on the owner's computer and costs nothing. Tomorrow one may be a paid service. The owner wants to know what each part of the work takes before that day, what it would cost, and wants a limit that holds.

### What it must do

| Number | Requirement |
|---|---|
| U1 | Every call to a model is written down once, with its tokens, model, step, feature, reader and whether it was usable. Tries that failed count too |
| U2 | Cached input and thinking are counted apart, because services bill them differently |
| U3 | The cost of a call is set when it is made, with the price of that day. A later price does not change it |
| U4 | A cost that is not known is said to be unknown, and never shown as zero |
| U5 | A page shows cost, tokens and calls by day, feature, model, step and reader, for a week to a year |
| U6 | The owner enters prices. None are built in, because they go out of date |
| U7 | For each price the page shows what the work of the period would have cost |
| U8 | A budget for a month can stop paid calls. Models on the owner's own computers go on, and a book waits rather than fails |
| U9 | The owner sees all use, and another reader only their own |
| U10 | Deleting a book, a question or an account does not delete what it cost |

### Data

| Table | Holds |
|---|---|
| `model_calls` | One row for each call. It existed before and has seven new columns |
| `model_prices` | Dollars for a million tokens, with the day from which they hold |
| `app_state`, key `ai_budget` | The budget and whether to stop |

The page uses `GET /api/usage`, `POST /api/usage/prices` and `PUT /api/usage/budget`.

### Privacy

- No question and no book text is kept in these tables.
- Prices are typed in. Nothing is looked up on the internet.

### Left out

- Limits for each reader, and a notification when most of the budget is spent.
- Comparing with the invoice of a service.

### How to tell that it works

The automated tests are in `ai/tests/test_usage.py` and `api/test/usage.test.ts`. By hand: ask a question, open AI usage, choose Ask, and see its calls. [USAGE-GUIDE.md](USAGE-GUIDE.md) explains the page.

## The Ingestion page

**State:** built and in `main`.

### The need

The parts of the pipeline could be seen in five places: the Add page, `make progress`, a command that prints the graph, the traces, and the shelf. The owner wants one page that says how big the library is, how a file becomes a book, and what became of each one.

### What it must do

| Number | Requirement |
|---|---|
| I1 | Big numbers at the top: documents, books, academic papers, articles, reports, passages and vectors |
| I2 | The owner also sees the storage: vectors, database, original files and the total. Another reader does not, because sizes on the disk are of the whole library |
| I3 | A number that needs an explanation has a small "i" with one plain sentence. Nothing else stands under it |
| I4 | A picture of the pipeline as one flow: what is code, what calls a model and which one, every decision with both ways out, the loop, the queue between the phases, and what happens after a failure. A test compares it with the LangGraph graphs that run, so it can not go out of date. It can be looked at and not changed, and the same is there in words |
| I4a | Every box shows what it uses, with a mark and the name: the library, the model, and the table or column its result is written to. A box that is a node of LangGraph carries its mark, so it is plain what the graph does and what is done around it. A test looks up every table and column in the database |
| I4b | The last part of the picture shows how quality is watched: the trace of each run, the scores, the answers that a person reads and labels, the golden questions, the evals and the change that follows. It shows only what exists, and which steps a person does |
| I4c | Each part of the page can be hidden under its heading, and the browser remembers it |
| I5 | The step that runs now is lit in the picture, and its book is the first in the history, marked Now. The page renews itself every five seconds while it is on the screen |
| I6 | A history of the books: the one in work, marked Now, then the last processed first, and those that wait at the end. For each: state, pages, the models that worked on it, vectors, catalogue entry, cover, and how long ago it was processed, such as 3h or 2d, with the exact time in a note. An arrow in the heading shows the order. Correcting a title does not move a book |
| I7 | The history can be cut down to one state and searched by title |
| I8 | A state is an icon with a shape and a colour of its own. Its note, which a mouse, a finger, the keyboard and a screen reader can all reach, gives the words and what is missing. A book that is ready without any text is never shown as plainly ready. A cover is Original, from the document itself, or Custom, drawn by Bookhound |
| I9 | Each reader sees only the collections they may open |
| I10 | A book shows its title on one line and its author, and nothing else. A small "i" gives the full title, every author and the year it was published |

### Data

| Place | Holds |
|---|---|
| `documents.ready_at` | When a document could first be searched. For documents from before this column it is the last change, the best that is known |
| `documents.cover_kind` | `own` or `drawn`, written with the cover. The page says Original or Custom |
| `documents.catalogue_model`, `documents.embed_model` | The models behind the catalogue entry and the vectors, written with them. Empty text means rules and no model. What read the pages is in `extractor` |
| `app_state`, key `step` | The document and the step in work. A hint for the page, and nothing decides by it |

For books from before the three columns, the first start of the service fills in what is recorded: the kind of a cover from its picture, the model of the vectors from `embedding_profile`, and entries that rules made alone. Anything else shows as "not recorded", and nothing is guessed.

Everything else is counted when it is asked for. The page uses `GET /api/ingestion/stats`, `GET /api/ingestion/flow` and `GET /api/ingestion/books`.

### How to tell that it works

The automated tests are in `ai/tests/test_pipeline.py`. By hand: add a document and watch its steps light up one after another.

## The light Mac app

### The need

The library runs on a computer that is always on. The laptop should show it like an app of its own, keep no copy of the library, and be rebuilt without anyone thinking of it.

### What it must do

| Number | Requirement |
|---|---|
| M1 | The app shows the library kept on another computer. It installs no database, no models and no services |
| M2 | The first start asks for the address, checks it, and keeps it |
| M3 | It says when the library is away, and comes back by itself |
| M4 | A push that changes the app builds, tests and installs it first, without anyone thinking of it. A push that does not change it is not slower |
| M5 | If a test of the app fails, nothing is installed and nothing is pushed |
| M6 | An open app is closed for the change and opened again |
| M7 | **One app and one icon.** An update overwrites the app. It never leaves a second one in Applications, Launchpad, Spotlight or the Dock |
| M8 | One command goes back to the build before |
| M9 | One command builds the app from the code on this Mac and puts it in place |

### Left out

An app for other people to download, because that needs an Apple Developer account. Builds on GitHub: its free Macs were often not to be had. Intel Macs, Windows and Linux.

### How to tell that it works

The tests in `desktop/test/` run the built app, the install script and the hook. By hand: `make mac-app-status`, and the steps in [MAC-APP-RUNBOOK.md](MAC-APP-RUNBOOK.md).
