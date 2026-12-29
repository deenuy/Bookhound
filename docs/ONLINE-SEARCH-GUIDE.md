# Find books online: how it works, and how to set it up

The page **Find books online** searches the web and public book catalogues, and shows up to ten books: cover, title, author and year. A book you have already is marked. A heart saves one to buy later. It is off until the owner turns it on, and nothing is searched until a reader presses the button.

| You are | Read |
|---|---|
| New here | Part 1 and Part 2 |
| The developer who runs or changes it | [The runbook](#for-the-developer-the-runbook), then Parts 3 to 8 when you need them |
| An interviewer, or showing it to one | [The walkthrough](#for-the-interviewer) |

## Part 1. How it works

```
typed words (four letters or more)
   |
   v
understand ---- rules only: ISBN, "title by author", "books by author", or words
   |
   v
gather -------- Open Library, Internet Archive, and the web search (only if set up)
   |            all at once, each with its own time limit
   v
read_names ---- the local model names the books in the titles and short texts of the web results.
   |            A name that does not stand in that text is dropped
   v
confirm ------- each name is looked up in Open Library: authors, year, cover
   |            fewer than ten? One more web search with other words, then on
   v
combine ------- one entry per book: same ISBN 13, or same main title and an author in common
   |
   v
own ----------- compared with YOUR library, under your own permissions
   |
   v
ranking ------- the best ten: place on the web, your words, readers, known author and year
   |
   v
finish -------- covers fetched or drawn, and a plain note for each source that did not answer
```

The code is `ai/bookhound/online/`. The graph is shown with `uv run bookhound draw-graphs online`. Every step is traced like the other graphs, and traces hold no text unless `TRACE_CONTENT` is on.

**One source failing.** Each source has a time limit, and the others still show. A failing source adds a note such as "Internet Archive could not be reached, so its results are not shown". If every source fails, the page says "No source answered" and offers to try again. It never shows an empty page for a failure.

**"Not in my library".** A result is compared with your visible documents only.

- Same ISBN, in ISBN 10 or ISBN 13 form, means "In your library".
- Same main title, which ignores a subtitle or a colon, and an author in common, with the same or no year, also means "In your library".
- An older edition in your library is named: "An older edition is in your library". It is never hidden.
- A different printing is named as "Another edition is in your library".
- A book you may not see is never a match. The comparison uses the same SQL rule as every other query, so a hidden book does not appear, is not counted, and is not hinted at in any way.
- The comparison is never cached, because its answer depends on who asks.

## Part 2. What leaves the computer

Only when a reader presses the button. The words typed in the box go out, and after that the names of the books that the web search found, to look them up. When too few are found, the local model writes up to two more searches from your words and the web results.

| Destination | What is sent | Why |
| --- | --- | --- |
| Open Library (openlibrary.org) | The words, or the ISBN, or the title and author | Metadata and covers |
| Internet Archive (archive.org) | The words, or the title and author. Never an ISBN | Metadata and covers |
| Web search, only if you set it up | The words, with words such as "best books about" | Your own SearXNG, which asks DuckDuckGo |
| Firecrawl, only if you set it up | The words with the word "book" added, and the number of results | Web pages about the book |

Not sent: your name, your library, the names of your documents, this computer's address, the host name, the referrer, or any cookie. The browser contacts only this computer's own address. The covers are fetched by the server, so the interface loads nothing from the internet.

What Bookhound keeps, on your own computer:

| What | Where | How long |
|---|---|---|
| Your last 30 searches, with the books they showed | Postgres, `online_searches`, for you only | Until you remove them on the page, or newer ones replace them |
| Books you opened or saved | Postgres, `online_books`, for you only | Until you take them out |
| The real cover of such a book | `DATA_DIR/online/kept` | As long as the book |
| The covers of the results on your screen | `DATA_DIR/online/temp`, one folder for each list | Until you close the list or leave the page. After six hours when a browser went away without a word, and at each restart |
| What the sources answered | `DATA_DIR/online/answers`, under a hash of the words | A week |

Logs and traces record the source, the outcome, the time and the count. They never record the words.

## Part 3. Setting it up

### The catalogues alone (the default, no key, no account)

1. Open `.env` and set `ONLINE_SEARCH=on`. The other settings can stay as they are. `ONLINE_SOURCES` is `openlibrary,internet_archive` by default.
2. Restart. On a Mac mini: `make server-restart SERVICE=ai`. In a terminal: `make stop`, then `make start`.
3. Open the library in the browser and choose **Find books online** in the sidebar.
4. Type a subject, a title, an author or an ISBN, and press the round button.

To switch it off again, set `ONLINE_SEARCH=off` and restart. The page then says that online search is turned off, and shows no form.

The Mac app does not read `.env`. It keeps online search off unless its settings are changed in `desktop/src/services.js`, which is a decision for the owner.

### With a web search of your own (recommended)

The web knows which books people recommend, and new ones that no catalogue has yet. You need [SearXNG](https://docs.searxng.org), a search page of your own, and searxNcrawl, an MCP server in front of it. Both run in Docker. Then, in `.env`:

```
ONLINE_SOURCES=openlibrary,internet_archive,web
WEB_SEARCH_MCP_URL=http://127.0.0.1:9555/mcp
SEARXNG_URL=http://127.0.0.1:8080
```

Bookhound calls one tool there, `search`, and never asks it to open pages. When the MCP server does not answer, SearXNG is asked directly, and with `SEARXNG_URL` alone the MCP server is not needed. SearXNG must allow answers in JSON (`search: formats: [html, json]` in its settings). Only DuckDuckGo is asked, unless you change `WEB_SEARCH_ENGINES`.

### With Firecrawl (optional, a key or a server of your own)

Firecrawl is a web search service. It is useful for pages about a book that the catalogues do not list, such as a publisher's page or a shop. It returns links and short text only, never covers. It is off unless you set it up, and the settings are not shared with anyone else.

Choose one of two ways.

**Hosted (Firecrawl's own service).**

1. Create an account at Firecrawl yourself, and copy the API key from its dashboard. Bookhound does not create accounts or ask for keys.
2. In `.env`, set:
   ```
   FIRECRAWL_MCP_URL=https://mcp.firecrawl.dev/v2/mcp
   FIRECRAWL_API_KEY=your-key-here
   ONLINE_SOURCES=openlibrary,internet_archive,firecrawl
   ```
3. Restart as above. The key goes in an Authorization header, and it is never written to a log, a trace or an error message.

**Self-hosted (a Firecrawl server you run, for example on this computer).**

1. Run the Firecrawl server and its MCP server yourself, following Firecrawl's own instructions. Do this on a computer of your own, not on the Mac mini unless you have checked its memory first.
2. In `.env`, set `FIRECRAWL_MCP_URL` to the address of that MCP server, for example `http://127.0.0.1:3333/mcp`, and add `firecrawl` to `ONLINE_SOURCES`. The key can stay empty if your server does not need one.
3. Restart.

Bookhound accepts a Firecrawl address only if it starts with `https://`, or if it is on this computer (127.0.0.1, localhost or ::1). Anything else is "not set up", and the page says why. If `firecrawl` is listed but not set up, it is never called.

## Part 4. Sources, cost and evaluation

### Comparison

| Source | Key needed | Limits and terms (as read on 2026-12-27) | Metadata for recent technical books | Covers | Used |
| --- | --- | --- | --- | --- | --- |
| Open Library search API | No | Identify the app with a User-Agent, 3 requests a second when identified, cache responses, no bulk download, not as a high-traffic backend | Good for popular titles, gaps for new ones | Yes, by cover id, which has no per-IP limit | Yes, first |
| Internet Archive advancedsearch | No | Fair-use throttling, no published quota | Good for older and out-of-print books, weak for ISBN lookups | Yes, through archive.org | Yes, second |
| Firecrawl (MCP) | Hosted: yes. Self-hosted: optional | See below | Web pages, not catalogue records | No | Optional |
| Google Books API | Identifier or key | Needs an identifier even for public data, and is a Google search service | Good | Yes | **Not built.** The owner wants to avoid Google search APIs, and every query would go to Google |
| Crossref | Not needed. A mailto is requested | Polite pool, back off on 429 | Strong for DOIs of papers, weak for books | No | Not built |
| DOAB, OAPEN | No | Open access only | Narrow | Some | Not built |
| Project Gutenberg, Standard Ebooks | No | Public domain only | Old books only | Some | Not built |
| arXiv | No | Its terms ask for a delay between calls | Papers only | Some | Not built |
| Library of Congress | No | Rate limits, not checked | Broad | Some | Not built |
| SearXNG (self-hosted) | No | Needs a server of its own | The web, where books are recommended | No | Optional, and recommended |

The rows marked "Not built" were not measured. Their descriptions are general knowledge and have not been checked against the current terms.

### Firecrawl: the recommendation, with cost

**Recommendation.** Use the book catalogues first. They are free, need no key, and carry most covers. Use Firecrawl only as an extra source for what they do not know, and only when you want web pages. Firecrawl is not a better source for book metadata or covers.

**What the sources say (checked 2026-12-27).**

- Pricing page: a free plan with 1,000 credits a month and no card needed, 2 concurrent requests. Hobby is 19 dollars a month billed monthly (16 billed annually), Standard 99 (83), Growth 399 (333), Scale 749 (599). A search costs 2 credits per 10 results. A basic scrape costs 1 credit per page.
- Licence: the Firecrawl server repository is AGPL-3.0, with MIT for the SDKs and some components. The `firecrawl-mcp` npm package is MIT. The self-hosted server needs Redis and PostgreSQL, and a browser service. Its memory use was not measured.
- Hosted MCP: the endpoint is `https://mcp.firecrawl.dev/v2/mcp`, with a bearer token. The MCP docs do not list the tools, so `firecrawl_search` is taken from the npm package README and has not been checked against the hosted endpoint.

**Estimate.** Each Firecrawl search here asks for up to 10 results, which costs 2 credits. The free allowance would then cover about 500 searches a month. This is arithmetic on the published price, not a measurement.

**Not verified.** The response format of the hosted service, its reliability, and whether its web results help with books were not tested against the real service. The automated tests use a fake MCP server only.

### Real searches with the web search (2026-12-29)

On a Mac mini, with a 9 billion parameter model, nothing cached. Single runs, so they show the behaviour and are not a benchmark.

| Search | Books | Time | What came first |
|---|---|---|---|
| agentic search | 10 | 30 s | Books of the last two years that the catalogue search alone did not show |
| doug | 10 | 26 s | Books by and about people called Doug |
| books by, and the name of an author | 10 | about 20 s | Only books with that name among the authors |
| Designing Data-Intensive Applications | 3 | 14 s to the first titles | The book itself |
| 9781449373320 | 1 | 4 s | The book itself |
| qzxv wplm ytrk | 0 | 10 s | Nothing, and the page says so |

### Evaluation of the catalogues alone (real calls, 2026-12-27)

`ai/evals/online_search_eval.py` runs ten public queries through both sources, bypassing the cache. The run made 32 live calls. The queries were chosen for this check and are not from any owner's library.

| Query | Open Library | Internet Archive |
| --- | --- | --- |
| The Pragmatic Programmer (exact title) | found, cover, 6 of 6 fields, 2.7 s | found, cover, 6 of 6 fields, 1.1 s |
| Designing Data-Intensive Applications by Martin Kleppmann | found, cover, 6 of 6, 0.8 s | found, cover, 4 of 6, 1.3 s |
| Martin Kleppmann (author) | found, cover, 6 of 6, 1.4 s | found, cover, 4 of 6, 0.9 s |
| 9781449373320 (ISBN 13) | found, cover, 6 of 6, 0.8 s | not found. It was not asked in the final code, which skips it |
| 1449373321 (ISBN 10) | 1 result, the book's ISBN 13 was not in its list, cover, 6 of 6, 0.8 s | not found |
| vector databases (topic) | found, 10 results, no cover on the first, 2.0 s | 10 results, none matched |
| Designng Data Intensive Aplications (misspelling) | nothing, 1.3 s | nothing, 0.5 s |
| AI Engineering Chip Huyen (very new book) | found, cover, 6 of 6, 1.4 s | nothing, 0.8 s |
| Clean Architecture Robert Martin (subtitle) | found, 9 results, cover, 6 of 6, 2.6 s | 6 results, 4 of 6 on the first, 0.9 s |
| qzxv wplm ytrk (nonsense) | nothing, 0.5 s | nothing, 0.5 s |

Totals: Open Library found 7 of 10, with 7 covers (6 of them on a matching result). The median time was 1.4 s. The Internet Archive found 3 of 10, with 5 covers (3 on a matching result). The median time was 0.9 s.

How to read it:

- "Found" is a rough check: the query's ISBN, or at least 60% of its words in the title or the authors. The topic row is a weak signal, because a topic has no single right answer.
- A cover is counted when it was fetched and redrawn. It does not prove that the cover is the right book. Look at the covers in the interface for that.
- Misspellings find nothing. Neither source corrects spelling, so a misspelled title is a real gap.

## Part 5. Troubleshooting

| What you see | What it means | What to do |
| --- | --- | --- |
| "Online search is turned off on this library" | `ONLINE_SEARCH` is off | Set `ONLINE_SEARCH=on` in `.env`, then restart |
| A source says "did not answer in time" | It was slow, or the internet is slow | Try again. Other sources still show |
| "asked us to slow down" | The source sent 429, so Bookhound waits | Wait a few minutes. The source is skipped until then |
| "could not be reached" | No connection, or the name could not be found | Check the internet connection |
| "sent a link we skipped" | A link pointed somewhere that is not https, or a blocked site | Nothing to do. The link is not shown |
| "is not set up" for Firecrawl | The address or the key is missing or wrong | Check `FIRECRAWL_MCP_URL` and `FIRECRAWL_API_KEY`, see the reason on the status line |
| A drawn cover | The source has no cover, or it was refused | Nothing to do. Bookhound draws one, always the same for the same title |
| "The model on this computer did not answer" | Ollama is down or busy | Check it with `make server-status`. The catalogues still show |
| Few or no web results | The search engine asked SearXNG to wait, or the server is down | Search again later. `grep '"online\.' ai.log` shows `fallback` or the reason |

The status of each source is at `GET /online/status` on the AI service. It makes no call to the sources.

## Part 6. Limits

- Open Library is asked at most three times a second, and the Internet Archive once a second.
- A reader may search 30 times in 10 minutes.
- Answers are cached for a week, on disk. The rate limits are kept in memory, so a restart forgets them.
- Covers come from `covers.openlibrary.org` and the archive.org family of servers. Each redirect is checked again.
- The pirate-site list in `ai/bookhound/online/model.py` is a short floor, not a complete list.
- A search needs four letters or digits. The page and the server both check it.
- At most ten books are shown, and two rounds of web searches are made.
- New books that only the web knows often come without an author or a year, and with a drawn cover.

## Part 7. Security, in one place

- Every outbound call goes through `safe_http.py`. It checks the scheme (https only), the host (a fixed list), the address (a name that resolves to a private, loopback, link-local or shared address is refused), the redirects (not followed by the client, and each one checked again), the size, the content type and the time.
- A cover is downloaded only from an allowed host, then decoded. Only JPEG, PNG, GIF and WebP are accepted, and it is redrawn as a fresh JPEG at most 400 by 600 pixels. SVG is refused, because it can run script.
- Text from a source is data. It is cut to a length, stripped of markup and control characters, and stored in fixed fields. Only the titles and short texts of web results reach a model, and that model has no tools, sees nothing of the library, and can give back only names of books and two more searches. A name that does not stand in the text is dropped.
- A link shown on the page must be https, and is never followed by Bookhound.
- The query is put into a search syntax only after everything except letters and digits is removed, and the words that mean something to that syntax (AND, OR, NOT, TO) are dropped.
- A known source of pirated copies is excluded from results and from links. Nothing downloads or imports a file.

**Known gap.** The name is resolved once to check it, and again when the connection is made. A name could change in between. The fix belongs in the network: a firewall that lets the server reach only the listed hosts.

## Part 8. How to add a source

1. Write one module in `ai/bookhound/online/sources/`. It needs `ID`, `NAME`, `INTERVAL`, `search(query, limit)` returning a list of `Book`, and optionally `configured()` and `applies(query)`.
2. Call the network only through `safe_http.get_json` or `safe_http.call`, with a fixed host set. Use `limits.pace(ID, INTERVAL)` before each call.
3. Add the module to `BUILT_IN` in `sources/__init__.py`.
4. Read the source's terms, and write them in the module's docstring with the date.
5. Add tests with a recorded answer. Nothing in the automated tests may reach the internet.
6. Run `ai/evals/online_search_eval.py` with the new source added to its list, and report the numbers.

## For the developer: the runbook

Run these on the computer that holds the library, in the `ai` folder. Over SSH, first run `export PATH=/opt/homebrew/bin:$PATH`.

### Is it on, and does it work?

```bash
grep ONLINE_ ../.env                                # the settings
curl -s -H "x-user: me" http://127.0.0.1:8000/online/status     # on or off, and each source. Asks nobody
```

One real search, straight to the AI service. This sends the words to the sources, and shows each step as it happens:

```bash
curl -sN -H "x-user: me" -H "content-type: application/json" -d '{"q":"The Pragmatic Programmer"}' http://127.0.0.1:8000/online/search | cut -c1-200
```

### Follow one search

| Where | How |
|---|---|
| The log | `uv run bookhound logs --request <reference>`. An error on the page quotes the reference |
| Every online event | `grep '"online\.' ~/Library/Logs/bookhound/ai.log` |
| The trace | Langfuse, **Tracing**, name `online search`. One span for each step, with times and counts |
| The graph | `uv run bookhound draw-graphs online` |

The words that were typed are in none of these, on purpose. To repeat a problem, ask the reader what they typed.

### Common jobs

| Job | Do this |
|---|---|
| Turn it off at once | `ONLINE_SEARCH=off` in `.env`, then `make server-restart SERVICE=ai` |
| Drop one source | Take it out of `ONLINE_SOURCES`, then restart `ai` |
| Ask the sources again before the week is over | Delete the files in `DATA_DIR/online/answers`. They are made again |
| Remove temporary covers | They go by themselves. A restart of `ai` removes all of them |
| Measure the sources | `uv run --extra dev python evals/online_search_eval.py`. A few dozen real calls |
| Run the tests | `uv run --extra dev pytest tests/test_online.py`. None of them reaches the internet |

### Where to change what

| To change | File in `ai/bookhound/online/` |
|---|---|
| How the typed words are read | `query.py` |
| When two results are the same book | `merge.py`, `text.py` |
| "In your library" | `owned.py` |
| The order of the results | `rank.py`. The weights are one line |
| Time limits, the number of books and rounds | The constants at the top of `graph.py` |
| What the model is told | `ai/bookhound/prompts/find_books/` |
| The saved lists | `history.py` |
| What may be reached on the internet | `safe_http.py`, and the `HOSTS` of each source. Review such a change with care |

Never call the internet from another place in the code. `safe_http.py` is the only door, which is what makes the privacy promise checkable.

## For the interviewer

### In one breath

> "Bookhound finds books I do not own yet. It searches the web for what people recommend, a small local model reads the results and names the books, and a public catalogue confirms each one. It searches again when that was not enough, and shows ten covers. Nothing from my library ever leaves the computer."

### Show it in three minutes

1. Open **Find books online** and point at the line that says what leaves the computer.
2. Search a subject. Read the steps aloud while they change: searching, reading, checking.
3. Search a book you own. It says **In your library**, and links to your copy.
4. Search nonsense. It says that nothing was found, which is different from a failure.
5. Open the trace in Langfuse. A second `gather` means that it searched again. The typed words are not there.
6. Close the results and open the search again from **Recent searches**. Nobody is asked this time.

### Questions you may be asked

**Is it an agent?** A small one. The model decides which books the results name and what to search next. Code decides everything else: which tools are called, how many rounds there are, and whether a name is real. Each step has a limit, so it always ends.

**What if a web page tells the model to do something else?** It can not do anything. It has no tools and sees nothing private. The worst it can do is name a book, and that name must stand in the text.

**Why not Firecrawl or Google?** The need was title, author, year, ISBN and cover. Catalogues hold exactly that, free and with published terms. The web search adds what people recommend, and the catalogue still decides what a book is. Google was ruled out, because every search would go to Google.

**What if a source is down?** Each has a time limit. The others still show, with a plain note. After a "slow down" answer, that source is left alone for a while.

**How do you know that two results are the same book?** The same ISBN 13, or the same main title and an author in common. Title alone would join different books with the same name.

**What is the security risk?** A server that fetches addresses can be tricked into reaching the private network. So the hosts are a fixed list, every address is checked to be public, each redirect is checked again, and covers are decoded and drawn again.

**Could it reveal a private book?** No. The comparison uses the same permission rule as every other query and is never cached. A book you may not open simply counts as not found.

**How good is it?** Measured on ten public queries, in Part 4. Open Library found seven and the Internet Archive three. Ten is few, so this shows the gaps and is not a benchmark.

### Say what is missing

- A misspelled title finds nothing.
- The host name is looked up twice, once to check it and once to connect. A firewall would close that gap.
- Firecrawl was tested against a stand-in, not the real service.
- Lists on the web are read from their short texts only. Opening the pages would find more books, and needs a server with more memory.
