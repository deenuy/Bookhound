# Changelog

Changes that a person who runs Bookhound would notice, newest first. Versions follow [Semantic Versioning](https://semver.org/).

Sections are New Features, UX Improvements, Bug Fixes and Changed. Small changes are left out, and the history of the commits has them all. While the version starts with 0, a new feature or a breaking change raises the second number and a fix raises the third. An entry says plainly when a release needs a database or settings change.

## What's New in Bookhound 0.17.3 - 2027-01-01

### Bug Fixes

- **Fixed uneven rows on the Quality page.** All rows under Needs attention and Evaluation coverage have the same height.
- **Fixed a menu entry that stayed hidden in a low window.** The menu scrolls to the open page also when its last entries arrive late.

There is no change to the database or the settings.

## What's New in Bookhound 0.17.2 - 2027-01-01

### Bug Fixes

- **Fixed pages that did not load in new versions of Chrome.** In 0.17.1 a page could stop with "This page couldn't load".

There is no change to the database or the settings.

## What's New in Bookhound 0.17.1 - 2027-01-01

### UX Improvements

- **Improved details on the Quality page.** Rows have the same height, headings stand above their numbers, and text has one size.
- **Improved the menu in a low window.** It scrolls to the entry of the page that is open, so that you always see where you are.

### Bug Fixes

- **Fixed the keyboard focus after closing conversation details in a narrow window.** It returns to the conversation that you had opened.

There is no change to the database or the settings.

## What's New in Bookhound 0.17.0 - 2027-01-01

### New Features

- **Added the most important finding to the top of Quality.** It names a metric that missed its target, shows the result beside the target with its range, and opens the evidence with one press. Without such a metric it says what has not been measured yet.
- **Added filters, sorting and details to the quality metrics.** Each metric opens to show what it means, how it was measured, on which version and models, why there is no verdict, and what to do next.
- **Added conversation details beside the list of conversations.** The answer, its passages, the check of each claim, your feedback, the time and the tokens are in one place, and the list keeps its position.

### UX Improvements

- **Improved the look of the whole app.** It uses the letters of your computer, calmer colours and more even spacing. Text stays readable in the light and the dark theme.
- **Improved the menu.** Its entries are in three groups: Workspace, Library and Monitor. The five newest questions are shown, with a link to all of them, and the version is at the bottom.
- **Improved the other tabs of Quality.** Each part opens by itself, so there is less to scroll. Filters, the open part and the selected conversation stay in the address of the page.
- **Improved the words on Quality.** Needs review, Repeated questions, Agent changes, Clarifications, Declined and Supported claims take the place of longer names.

### Bug Fixes

- **Fixed columns that could not be reached in a narrow window.** On Services the Scan and Restart columns scroll into view, and so does the cost of each day on AI usage.
- **Fixed missing severities on Services.** More security advisories now show how severe they are, and a scan file that can not be read no longer breaks the page.
- **Fixed unclear figures on AI usage.** A period without calls costs $0.00 and no longer says "no price", the price fields say that they are dollars, and every step has a plain name.

No figure, target or verdict on Quality is calculated in a new way. There is no change to the database or the settings.

## What's New in Bookhound 0.16.2 - 2027-01-01

### Bug Fixes

- **Fixed the order of results for a full question.** When few pages have every word, a rare word such as a name or a technical term now counts for more than common words, so the right document comes first more often. It does not find more documents than before.

### UX Improvements

- **Improved the explanation in "Trace it".** It shows how much of the question's rare words a page has, and how that changes its place.

Some searches take 0.1 to 0.2 seconds longer. There is no change to the database or the settings.

## What's New in Bookhound 0.16.1 - 2026-12-30

### Bug Fixes

- **Fixed a confusing count of labels on the Quality page.** Under Answers, the labels that Bookhound gives by itself are now called automatic, so they are not mistaken for yours.

There is no change to the database or the settings.

## What's New in Bookhound 0.16.0 - 2026-12-30

### UX Improvements

- **Improved the Quality page: four tabs in place of seven.** Overview shows what needs attention and the targets. Answers, Search and Library each hold everything about their subject, and links on the longer tabs lead to each part.
- **Improved where test results stand.** Tests of answers are beside your conversations and tests of search are beside your searches, and each tab says which tests have not run yet.
- **Improved the list of conversations.** It shows ten at a time, so that what follows is easier to reach.

### Changed

- **Changed where the stages of the library are shown.** They are on Ingestion only. Documents that failed are still on the Quality page, under Library.

Links to the earlier tabs still work. There is no change to the database or the settings.

## What's New in Bookhound 0.15.1 - 2026-12-30

### Bug Fixes

- **Fixed the count of statements for a conversation with a reply.** What was taken out of the marks for your reply was counted as a statement of the answer.
- **Fixed an empty row on the Scorecard** when no answer has a label of that kind yet.

### UX Improvements

- **Improved the note on searches that found nothing.** It says that a low share does not show that the results were good, because search by meaning nearly always finds something.

There is no change to the database or the settings.

## What's New in Bookhound 0.15.0 - 2026-12-30

### New Features

- **Added what Bookhound understood, on the Quality page.** Each question shows what it was taken to ask for, which author or book was recognised, and who answered.
- **Added counts of how conversations go on.** You see how often a question was asked again in much the same words, went to another agent, or was answered with a question back.
- **Added two labels to Review answers.** Say what you had asked for, and whose words. The Scorecard then shows precision and recall from your labels, and nothing before there are any.
- **Added a 95% range to results on the Scorecard,** with the number of cases, where the value comes from, and a note on how the figures are made and what they do not show.
- **Added the id in front of every question and search on the Quality page,** so that you can say exactly which one you mean.

### UX Improvements

- **Improved the verdicts on targets.** A target is met or missed only when the whole range is on one side of it. What a model says about answers has no verdict until enough labels of a person show that it can be trusted.
- **Improved the names of measures that promised too much.** "Citation precision" is now "Statements backed by a source", and it also counts what was taken out of an answer.
- **Improved small numbers.** Below 30 cases you see the counts and not a percentage.
- **Improved the layout of Quality.** Tables have fewer columns, results stand in groups, the details of an answer are in three parts, and tests that nobody has run are in one list.

### Bug Fixes

- **Fixed the share of catalogue entries that passed the automated checks.** For an older check the page showed the share that had failed.
- **Fixed ranges that looked too certain** when a test asked each question several times.

The first start adds two empty columns to the table of reviews. Nothing that is there changes. A new setting, `QUALITY_LEAVE_OUT`, can leave test searches out of the figures by their time. It is empty unless you set it.

## What's New in Bookhound 0.14.1 - 2026-12-30

### Bug Fixes

- **Fixed credit for things you did not say.** The Executive Advisor marks a reply to your CFO only for what is in it. A saving, or a date to stop, counts when you say it in plain words.
- **Fixed the marks for "How does it pay back?".** They look at the amount, where the money comes back from, how much each time, and when you check. Side topics no longer count.
- **Fixed a benefit that was shown as "Not covered".** When the briefing gives a checked reason for the first option, the table shows that reason with its source.
- **Fixed agents that could not be chosen in a new search.** The **+** is always in the search box, and you can also begin a question with a name such as **@coach**.

There is no change to the database or the settings.

## What's New in Bookhound 0.14.0 - 2026-12-29

### New Features

- **Added a picture to the Interview Coach's answers.** It shows how something works as a diagram, or as a few short steps. An everyday comparison and a phrase help you to remember it, and both say that they are not from your library.
- **Added a switch between 30 seconds and 2 minutes.** The other length is written from the same pages.
- **Added examples with your own numbers.** Name them in your question, and the coach works the example out and shows what it assumed.

### UX Improvements

- **Improved what the Interview Coach gives you to say.** The first sentence answers the question you asked now. Sentences are short, in plain words, and the sources stand under them.
- **Improved the questions to practise.** You weigh something or work it out, and one look at the table is no longer enough. A table that says the opposite of your pages is not shown.
- **Improved how a reply is read.** It is clearer whether your text was taken as an answer or as a question, and you can switch it.
- **Improved the briefings of the Executive Advisor.** They use the budget, the people and the time that you name, and show what follows from them. Next to the options from your books stand a small trial and doing nothing. A recommendation says what to do first, what to measure and when to stop, with a picture of the plan and short lines to say in the meeting.
- **Improved questions that have to win a board over.** Ask it to convince the board, and the briefing begins with what the spending brings, then names its cost and its limits.
- **Improved the questions of your CFO.** They are about money, risk and the decision, and no longer about technical details. All of them are shown, so you can choose one.
- **Improved the note on checked statements.** It also says how many entries were taken out.

### Bug Fixes

- **Fixed marks that were too low.** A point counts when you say it in your own words, and one wrong sentence no longer takes away all marks for a reply. The wrong sentence is quoted, also when it claims that something is always so and no page backs it.
- **Fixed replies that were compared with other pages than the answer before them.**
- **Fixed a next question that your reply had answered already.**

The agents are still off until the owner sets `FEATURE_PERSONA_AGENTS=on`. There is no change to the database.

## What's New in Bookhound 0.13.0 - 2026-12-29

### New Features

- **Added agents to the question box.** Press **+** or type **@** to choose who answers. They use the same books, the same search and the same checks as Ask Bookhound.
- **Added an Interview Coach.** It answers in words that you can say aloud, in half a minute or in two, with its sources. When a drawing helps, it shows how the parts work together, and an arrow that no page backs is left out.
- **Added an interviewer who checks what you understood.** It asks one short question at a time, some with a small table of made-up data that says so. Reply in your own words, and it marks the reply against your books: what is right, what is missing and what to say next time. A question of yours is still answered.
- **Added an Executive Advisor.** Choose it with **+**, or type **@exec**, **@cxo** or **@cfo**. It writes a short briefing: what it means for the business, the reasons with their pages, the options side by side, and what you still need to find out. A recommendation is marked as a suggestion, and appears only when at least two checked reasons are left. Each number shows whether it comes from a page or from you. Then your CFO asks one short question and marks your reply, or shows you the answer.
- **Added the page Practise.** Keep a question, and it comes back: tomorrow after a weak reply, and later each time after a good one. Your own stories for questions such as "Tell me about a time when" stay there too, in your words. Only you see them, and no model reads them.

### UX Improvements

- **Improved the space under an answer.** The list of sources is folded, so the answer is easier to read. **Sources** opens it, beside **Passages**, which also shows the words behind each source. The numbers in the text still show their source when you point at them.
- **Improved the look of a quotation.** Its number stands at the end of the quotation, and no longer on a line of its own.

The agents are off until the owner sets `FEATURE_PERSONA_AGENTS=on`. The first start adds two empty tables to the database, for stories and for questions to practise. Nothing that is there changes.

## What's New in Bookhound 0.12.0 - 2026-12-29

### New Features

- **Added Search quality over time to the Quality page.** Each run of the search test is one point on three charts: how high the right pages stand, how many are in the first ten, and how soon the first one comes. Every run asks the same questions of the same books, and each point has its range, so a change in search can be told from a change in the books.
- **Added a sentence under the charts that says whether search has got better.** It says better only when the change is clear of zero, and it names what it is compared with. A letter shows where the version, the books or the search settings changed, and a list says what it was.

### UX Improvements

- **Improved the choice of length on the page Personalise Ask Bookhound.** Short and Thorough now set how much room an answer has, and so does a number of sentences in your own words. Before, the choice made little difference.
- **Improved asking a follow-up.** Your new question and its answer come into view by themselves, until you scroll.

### Bug Fixes

- **Fixed Recently added showing books that could not be searched yet.** It now shows the books that became ready last, in the same order as the notifications. The library can be sorted that way too.

### Changed

- **Prevented the words of the test questions from reaching traces, when Langfuse is connected.** The search test does not send them to the trace service.

This release needs no database or settings change.

## What's New in Bookhound 0.11.1 - 2026-12-29

### UX Improvements

- **Improved how sources are shown in an answer.** A small number follows each statement in place of the name of the book, so the text reads without breaks. The numbers start at 1 and follow the order of reading. Point at one to see the book, the page and the passage, or choose it to open the page.
- **Added the list of sources under every answer.** Each number stands beside its book and page. **Passages** shows the words behind them. A copy, a PDF and a Markdown file have the same numbers.

This release needs no database or settings change.

## What's New in Bookhound 0.11.0 - 2026-12-29

### New Features

- **Added a friendly line before and after each answer.** Ask tells you at once that it is looking, now and then with your name, and closes with a word that fits the result. If an answer takes long, it says so once, and if it fails, it says sorry. The answer itself, its sources and its checks stay the same. It is off until the owner sets `FEATURE_WARMTH=on`, and it needs `PERSONALISE_ASK=on`.
- **Added Warmth and Your name to the page Personalise Ask Bookhound.** Choose Off, Light or Warm, and what to call you.

### Bug Fixes

- **Fixed questions that were turned away showing "No fault found" on the Quality page.** They now say "Turned away", and a question back to you says "Asked back". Neither counts as something that needs a look.
- **Fixed the guardrail turning away requests about the answer you just got.** You can ask to translate or rewrite an answer or a page of the open book.
- **Fixed an opened conversation being hard to read on a phone.**
- **Fixed the note about the connection covering the question box for a few seconds.**

## What's New in Bookhound 0.10.0 - 2026-12-29

### New Features

- **Added Conversations to the Quality page.** Each conversation is one row with its questions, tokens, slowest answer, statements backed and your thumbs up or down. Open it to see the scores of every answer, and to go to its traces. You can show only those that need a look.
- **Added a link to the scores under every answer.** It opens the conversation on the Quality page.
- **Added a guardrail for questions that no book can answer.** A share price of yesterday, the weather or a letter to write is turned away at once, with a hint on what to ask instead. Nothing is searched for it, and the Quality page counts it apart. It is off until the owner sets `BOOKS_ONLY=on`.

### Bug Fixes

- **Fixed the question box moving down while an answer was written.** It now stays at the bottom of the window from the start.

## What's New in Bookhound 0.9.0 - 2026-12-29

### New Features

- **Added a page to personalise Ask Bookhound.** Say who you are and how you like to be answered, and choose a length and a depth. Try it on a question before you save. Neither that question nor its answer is kept. It is off until the owner sets `PERSONALISE_ASK=on`. This release adds one table.
- **Added a spelling check for authors and titles.** While you write a question, Ask offers the right spelling of a name that is in your library. Nothing is changed until you accept it.
- **Added a test of answers for one kind of reader.** `bookhound eval answers --profile` shows whether wishes make answers less accurate, or the right pages harder to find.

### Changed

- Your wishes change how an answer is written, and never what counts as true. The check of each statement does not see them, and what you ask for in a question always wins.

## What's New in Bookhound 0.8.0 - 2026-12-29

### New Features

- **Added a setup that shows its hand first.** `./setup.sh` lists every part, the version you have, the version it would install and how many known vulnerabilities that version has, by critical, high, medium and low. Then it asks once, and shows each step as it is done.
- **Added a check that the installation works.** At the end of the setup, and any time with `make verify`, sample documents are read in, searched by words and by meaning, and asked a question. Each line is something that was really done.
- **Added a prompt for coding agents.** The setup ends with the commands to start the app, and with a short text that lets a coding agent do all of it.
- **Added three short runbooks.** From nothing to a running app, the architecture in pictures, and how to add documents. The README begins with them.
- **Added a web search to Find books online.** It looks for what people recommend, reads the results with the model on your computer, checks each book in a public catalogue, and searches once more when it found too few. You see up to ten books with cover, title, author and year. The owner turns the web search on in the settings.
- **Added saved books, opened books and recent searches to Find books online.** A heart keeps a book to buy later. Your last 30 searches can be opened again without asking the internet, and each list can be cleared. This release adds two tables to the database by itself.

### UX Improvements

- **Improved the look of Find books online.** It has the search box and the covers of the home page, titles appear while covers are still on their way, and a book without a cover gets a drawn one.
- **Improved searching for an author.** "Books by" and a name shows only books that this person wrote. A search needs at least four letters.
- **Improved what happens when a setup step fails.** The end of the log is shown at once, and the next run goes on from there.

### Bug Fixes

- **Fixed the setup on a new Mac.** Homebrew no longer offers search by meaning for PostgreSQL 17, so a new Mac now gets PostgreSQL 18. A server that you have already stays as it is.
- **Fixed search by meaning in the sample library**, which found nothing because its limit was made for the real models.

### Changed

- Covers of online results are temporary. They are deleted when you close the results.

### Known limitations

- New books that only the web knows often come without an author or a year.
- On Windows only the start of the setup is tested.
- For some parts nobody publishes a count of known vulnerabilities. They show a dash, not a zero.

## What's New in Bookhound 0.7.2 - 2026-12-29

Comparison tables put each fact under the right name, and leave out what the sources do not back.

### Bug Fixes

- Fixed comparison tables that showed the facts about one thing under the name of the other.
- Fixed the columns of a comparison that names no two things, such as "compare the main ways to copy a database".
- Prevented table entries that their source does not back. The table says "Not covered" there, and a line below says how many there were.

## What's New in Bookhound 0.7.1 - 2026-12-29

A summary keeps to the book or paper you name, and the Mac app has no separate title bar any more.

### UX Improvements

- Improved the top of the Mac app. The window buttons, the name, the version and the sidebar button are on one line, with the sidebar open or closed, and the free space there moves the window.

### Bug Fixes

- Fixed summaries of a book or paper that also used other books and credited them to the one you named.
- Fixed the menu on a phone and in a narrow window, which showed a second button and cut off the one that closes it.

## What's New in Bookhound 0.7.0 - 2026-12-29

Answers take the form that the question asks for, and every statement shows where it comes from.

### New Features

- Added answers that fit the question: a table when you compare things, a definition when you ask what something means, your books with their covers when you ask which ones you have, and numbered steps when you ask how to do something.
- Added a source to every statement and every cell of a table. It names the book and page, shows the passage when you point at it, and opens the page.
- Added short buttons for the questions to ask next. The whole question shows when you point at one.
- Added a way to say what an answer should have said, and to turn a question you judged into a test question for later versions. Nothing becomes a test question by itself.
- Added a comparison of typed answers with running text on your own library, for those who develop Bookhound.

### UX Improvements

- Improved questions that name a book as their source: only that book is searched, and the answer says so when it holds nothing on the subject.
- Improved the choice between authors when a name is written with an initial.
- Improved the note on what your library does not cover. It names each missing part once.
- Improved tables on a phone and beside an open book. They no longer have to be scrolled sideways.
- Improved greetings and thanks. They get a short reply at once, and nothing is searched.

### Bug Fixes

- Fixed statements that were credited to a person who did not write the cited book.
- Fixed parts of a question that were answered with passages on another subject.

### Changed

- Changed the database: this version adds a table and some columns when it starts. Nothing is removed, and older answers look as before.
- Changed the look of answers by default. Set `ANSWER_MODE=prose` to get running text as before.

## What's New in Bookhound 0.6.0 - 2026-12-29

Questions about an author find the right author, and every answer can be measured, from the plan to the last sentence.

### New Features

- Added a search for the author before a question is answered. A name with a slip in it is still found, and Bookhound asks which person you mean when several fit, so words are not credited to the wrong one.
- Added answers to the parts of a question that the library can answer, with a note on what is missing, instead of declining the whole question.
- Added a Scorecard to the Quality page: a target and the present value for understanding, search, answers and speed, with the number of cases behind each. What nobody has measured says so.
- Added two AI evaluators that read finished answers while the computer is free, so no answer gets slower. One looks for the first step that went wrong, the other judges the result with a different model. They are off until you choose a model for the judge in the settings.
- Added the way of an answer to the picture on the Ingestion page, with a table of what each step makes sure of and how it is measured.
- Added a test that types the names and titles of your own library, some with a slip, and shows whether they are found. It needs no preparation.

### UX Improvements

- Improved Review answers: it shows first the answers that most need a person, says why, and shows what the evaluators thought once you have decided.
- Improved the list of missed test questions with the place where the right page was found, so a page that came late is told apart from one that never came.

### Bug Fixes

- Fixed thumbs and reviews that never reached their trace when Langfuse was away. They now wait and are sent later.

### Known limitations

- How well the evaluators agree with a person is not known yet. In a first trial they often disagreed with each other, so read their verdicts as hints until you have reviewed some answers.
- An author who is written with the initial A is not always recognised.

## What's New in Bookhound 0.5.6 - 2026-12-28

Bookhound can live in your Documents folder on a Mac.

### Changed

- Changed how the background services start on macOS, so Bookhound can live in your Documents folder without giving every script on the computer access to all your files. macOS asks about the programs that Bookhound uses, and you can allow only those.

## What's New in Bookhound 0.5.5 - 2026-12-28

Traces that belong to the question, the reader and the conversation again.

### UX Improvements

- Improved the name of a question's trace in Langfuse, from "ask" to "ask_bookhound", so it is easy to pick out in a list. Older traces keep their old name.

### Bug Fixes

- Fixed thumbs, reviews, the reader and the conversation missing from the traces of questions asked in the app, so a trace shows what a person thought of the answer.

## What's New in Bookhound 0.5.4 - 2026-12-28

A tidier sidebar.

### UX Improvements

- Improved the recent searches and questions in the sidebar: they are indented and fold away like the other menus, and stay the way you left them, making room for the rest.

## What's New in Bookhound 0.5.3 - 2026-12-28

A Quality page that shows what to fix next, and a privacy fix for libraries that more than one person uses.

### UX Improvements

- Improved the Quality page with five tabs, Overview, Search, Catalogue, Evaluations and Pipeline, so each question has its own place and a link that opens it directly.
- Improved every figure on the Quality page with a short note on what it counts and how many searches or questions stand behind it, so a percentage is never read without its sample.
- Improved the Overview with a list of what needs attention, where each item links to the place that shows it, so the next thing to fix is easy to find.
- Improved the list of failed documents with the step that stopped, the reason and the time of the last change, so a failure can be understood before a document is opened.

### Bug Fixes

- Fixed the Quality page showing titles and answer text from documents a reader may not open, so each reader sees only what they are allowed to see.
- Fixed the counts of documents and of reports on the Quality page including other readers, so each reader sees only their own.
- Prevented a result from looking reviewed when it used questions that nobody has reviewed, because each run now records which questions it used.

### Changed

- Changed the build of the Mac app on GitHub to start by hand only, so a release never starts one unasked.
- Changed the Quality page so it shows the commands for evaluations under "For developers" and does not run them, so a long evaluation never ties up the model that search and answers share.

## What's New in Bookhound 0.5.2 - 2026-12-28

A starter setup for macOS, Linux and Windows.

### New Features

- Added a starter setup for macOS, Linux and Windows that shows what is missing, asks before it installs, and opens a sample library, making the first look possible without any preparation.
- Added a list of everything Bookhound needs, with versions, memory and disk, so you know before you begin whether your computer is enough.
- Added a guard that stops books, logs, databases and secrets from entering the repository, preventing a private library from being published by accident.

### UX Improvements

- Added the version that is running beside the name. It follows a new release within a minute, also on a page that was open all along, and one press loads the new pages.

## What's New in Bookhound 0.5.1 - 2026-12-28

### UX Improvements

- Improved the row of recently opened books: each cover stands alone under a short age such as 7h or 2d, so more of your books fit and a single press opens one again.

### Bug Fixes

- Fixed warnings that were counted under two names on the Logs page, so that one press shows all of them.

## What's New in Bookhound 0.5.0 - 2026-12-28

Bookhound's own logs can now be searched like its books.

### New Features

- Added a Logs page that searches the logs of every service from the last 45 days, by words, exact codes and time, making it quick to follow one question or one book from start to end. It is off until you turn it on, and it needs OpenSearch.
- Added separation from other projects on a shared OpenSearch server, preventing Bookhound from reading, changing or deleting anything that is not its own.

### Known limitations

- The words that people search for or ask are never in the logs, so you find the event, its time and its result, and not the text.
- The server that holds the logs has to be installed and started by you, and it uses close to 1 GB of memory. Settings: `LOG_SEARCH`, `OPENSEARCH_URL` and `LOG_SEARCH_DAYS`. No database change.

## What's New in Bookhound 0.4.0 - 2026-12-28

Bookhound now shows its work: how a book gets into the library, how an answer is made, and how you can tell whether either is any good.

### New Features

- Added a live picture of the ingestion pipeline with every decision, model, table and recovery path, making it easy to see how a file becomes a book you can search and ask.
- Added a completeness check for every book that compares its words, code, tables and vectors with its pages, so a book that arrived with gaps says so.
- Added step-by-step traces for ingestion, search, recommendations and answers, with document text withheld by default, making it possible to find the step where a result went wrong.
- Added an evaluation toolkit for retrieval, answers, catalogue entries and whole books, making it possible to compare keyword, meaning and hybrid search on the same questions before keeping a change.
- Added an evaluation of the answer checker against human labels, so that a score for supported statements comes with a likely range.
- Added answer reviews, where you name the first step that failed, making it clear whether to work on the library, the search or the writing.
- Added thumbs up and down with optional reasons on every answer, making feedback a single press.
- Added answers that finish and stay saved when you leave the page, with readable tables, code and formulas.
- Added follow-up questions after an answer, making it faster to go deeper in the same conversation.
- Added export of a conversation as PDF or Markdown, complete with sources, tables and code.
- Added optional reading of scanned pages by a local vision model, used only where classical text recognition agrees, to bring scans into search without trusting a model blindly.
- Added catalogue entries completed by a local vision model when rules can not find a title or an author.
- Added a read-only connector for the Model Context Protocol, making your library searchable from Claude and other AI tools without giving them a way to change it.
- Added an AI usage page with tokens and cost by day, feature, model and reader, and an optional monthly budget that stops paid calls.
- Added online book discovery through Open Library and the Internet Archive, off by default, showing whether your library already has a book.
- Added private activity insights that feed your suggestions, kept on your own computer as ids and never as text, which you can download, delete or turn off.
- Added notifications for each book that is ready, incomplete or failed, together with reading reminders that respect quiet hours.
- Added a light Mac app that shows a library kept on another computer, making a laptop a window on a server that is always on.
- Added a services page with health, versions and known vulnerabilities, making it possible to look after a home server from the browser.

### UX Improvements

- Improved the home page by joining search and questions in one box, with the books you opened last at the top.
- Improved the sidebar by folding its menus and removing counters, to leave more room for your library.
- Improved the account page with a profile, a time zone and a list of signed-in devices that you can sign out.
- Improved the look of the web and Mac apps with one brand, in light and dark.

### Bug Fixes

- Fixed searches for names such as C++ and C#, which were read as the letter C.
- Fixed the order of results so that a document with exactly the title you typed comes first.
- Fixed far-fetched matches by meaning with a similarity limit that was measured instead of guessed.
- Fixed PDFs that draw letters as shapes, which were marked ready although no text had been read.
- Fixed EPUBs that were refused as empty because of how their contents file was written.
- Fixed titles and authors that were taken from a publisher's template text.
- Prevented one bad file from holding up the whole library, by leaving it out after three tries.
- Prevented a short outage of the database or a model from using up the attempts of every book.
- Prevented file names, questions and logins from reaching the logs.

### Changed

- Code and tables are now kept whole when a book is split, so an answer can cite a listing as it was printed. Books read before need to be read again for this.
- Books are now finished one at a time, so the first ones can be asked about while the rest are still waiting.
- Indexing now gives way to your questions and continues where it stopped.
- Highlights and notes are now shown beside the page they belong to, and the separate notes page is gone.
- The database is now extended by itself at the first start. If your settings file sets a minimum similarity, compare it with the new default.

### Known limitations

- The questions for measuring search and answers are still being reviewed by a person, so this release makes no claim about accuracy.
- The background services are tested on one Mac mini with Apple silicon, and the full Mac app has had little testing.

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
