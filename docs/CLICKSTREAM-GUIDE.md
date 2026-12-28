# Clicks and reviews: how they work and how to run them

Bookhound records what a reader presses, turns it into usage, trends and suggestions, and shows it live. It also lets the reader mark its answers as good or not. This guide has three parts:

- [Part 1](#part-1-how-it-works) explains the design. Read it first.
- [Part 2](#part-2-for-the-developer) is the runbook: check, query, extend, fix.
- [Part 3](#part-3-for-the-interviewer) is a five-minute walkthrough, with the questions it tends to raise.

## Words

| Word | Meaning |
|---|---|
| Clickstream | The ordered record of what someone pressed |
| Event | One entry in it. Here, one click |
| Surface | The list or page the click was in, such as `search` or `shelf.new` |
| Position | The place in that list, counted from 1 |
| Session | One browser tab, until it is quiet for 30 minutes |
| Idempotent | Doing it twice has the same result as doing it once |
| At least once | A message may arrive again, but is not dropped on the way |
| Broker | A server that keeps events in a log and hands them to other programs. Kafka is one, NATS JetStream is another |
| Server-sent events | A web page keeps one connection open, and the server writes to it when something happens |
| Position bias | People press the first item because it is first, not because it is best |

## Part 1. How it works

```mermaid
flowchart LR
  B["Browser (React)<br>web/clicks.ts"] -->|"small batches"| A["API (Node, Fastify)<br>api/src/activity.ts"]
  A -->|default| P[("Postgres<br>clicks")]
  A -.->|"optional, NATS_URL"| N[("NATS JetStream<br>7 day log")] -.-> P
  P --> L["Activity page<br>live"]
  P --> T["trending() in SQL"] --> R["by_clicks step in the<br>recommendations graph"]
  P --> Q["Quality page<br>search click rank"]
```

### The life of one click

1. **Noticed.** One listener on the page sees every press of a link or button. No component has to report anything.
2. **Described.** It becomes ids and codes: what kind of click, in which list, at which position, on which document, after which search. A title, a passage or a typed query is never read.
3. **Sent.** Clicks wait up to a second and a half, or until there are 20, and go in one request in the background. When the page is hidden, a beacon sends what is left.
4. **Checked.** The API accepts only the listed fields and patterns. It adds the reader from the sign-in, never from the message, and uses its own clock.
5. **Stored.** One SQL statement writes the click. It leaves out documents the reader may not open, and notes the first result pressed after a search.
6. **Shown.** The stored row wakes the live view, which runs the page's own query again and sends the new lines to the browser.
7. **Used.** `trending()` scores what the reader returns to, and the recommendations graph uses it as one of five sources. **Recently opened** on the home page is a list of the last ten books.

### What is stored

| Column in `clicks` | Holds |
|---|---|
| `user_id`, `id` | The reader, and an id made in the browser. Together they are the key |
| `n` | Order of arrival. The live view uses it as a bookmark |
| `session_id`, `seq` | The session, and the order inside it |
| `name` | `document.click`, `page.click`, `link.click` or `button.click` |
| `surface`, `position` | Where it was pressed |
| `document_id`, `page_no`, `search_id` | What it was about |
| `target` | A route such as `/notebooks/:id`, or the code of a button |
| `clicked_at`, `received_at` | When it was pressed, and when the server got it |

The older `events` table holds what a click led to: a document opened, a page read, a passage highlighted.

### How trends are counted

| On one day | Counts |
|---|---|
| Clicked a document, once or many times | 1 |
| Read in it | 2 |
| Highlighted in it | 3 |

Each day's value halves every 7 days. Days are counted, not clicks, so one long evening does not decide the list. Clicks in **Read next** and in **What you come back to** are stored but not counted. Otherwise a document would rise because Bookhound suggested it.

### How Recently opened is made

The home page shows the last ten books on a line of dates, newest first. It reads `document.click` and `page.click`, keeps the latest click for each book, and stores nothing of its own.

Under a book are the words of the search that led to it. Opening a result carries the search, but pressing **Read** on the book's page does not. So the query looks for the last search that led to that book in the same session. A search taken out of **Recent** takes its words with it, and the book stays.

When recording is off, no new books are added, and the page says so. A book opened by typing its address is not a click and is not listed.

### How reviews work

**Quality**, then **Review answers**, shows one of the reader's own answers at a time, in a fixed random order, with its passages and steps. The reader says good or not good and, if not, which step went wrong first: `library`, `plan`, `act`, `reflect`, `write` or `verify`. The page then counts the kinds of mistake and where they began. Verdicts are in the table `reviews`, one for each answer. The method is in [EVALS-GUIDE.md](EVALS-GUIDE.md).

### How the thumbs work

Under each answer are a thumb up and a thumb down. A press is saved at once, in two places with two jobs:

- **As a click**, like every other button: `feedback.good`, `feedback.bad`, `feedback.reason`, `feedback.send` or `feedback.close`, on the surface `feedback`. It says that something was pressed and when.
- **As a verdict**, in the table `answer_feedback`, through `POST /api/runs/:id/feedback`. It says which answer was good or bad.

A thumb down opens a small panel with five reasons and a comment. Both are optional, and closing the panel keeps the thumb. Pressing the chosen thumb again takes it back.

| Column in `answer_feedback` | Holds |
|---|---|
| `run_id`, `user_id` | The answer and the reader. Together they are the key, so a changed mind replaces the row |
| `page` | `ask`, or `reader` for the panel beside an open book |
| `workflow` | The LangGraph workflow that wrote the answer: `ask` |
| `good` | True or false |
| `reasons` | Any of `out_of_date`, `inaccurate`, `wrong_sources`, `too_long`, `too_short` |
| `comment` | The reader's own words, up to 1,000 characters |

`agent_runs.feedback` holds the same verdict as 1 or -1, written in the same statement. An answer with a thumb down is not used again as a source for later questions.

A verdict belongs to the answer and not to the activity. So it is saved when recording is off, it stays when the activity is deleted, and it goes when the conversation is removed.

A click, a thumb and a review answer different questions. A click says that something looked worth opening. A thumb is a quick opinion while reading. A review is a careful verdict that also names the step that failed.

## Part 2. For the developer

### Try it

1. Start Bookhound (`make start`, or `make demo` for a sample library) and open **Activity**.
2. In a second window, press a book, run a search and open a result.
3. Each press appears under **As it happens** within about two seconds, without a reload.

### See it in the database

Run these on the computer that holds the library. They only read. Use the database name from `DATABASE_URL`.

```bash
psql bookhound        # or the name you use, such as bookhound_prd
```

```sql
-- The newest clicks
SELECT n, clicked_at, name, surface, position, document_id, page_no
FROM clicks ORDER BY n DESC LIMIT 20;

-- Clicks for each place, and the typical position pressed
SELECT surface, count(*), percentile_cont(0.5) WITHIN GROUP (ORDER BY position) AS typical_position
FROM clicks GROUP BY surface ORDER BY count(*) DESC;

-- One reader's trend, as the page and the suggestions see it
SELECT t.*, d.title
FROM trending((SELECT user_id FROM clicks ORDER BY n DESC LIMIT 1)) t
JOIN documents d ON d.id = t.document_id ORDER BY score DESC LIMIT 10;

-- Searches and which result was pressed first
SELECT created_at, results, clicked_rank FROM searches ORDER BY created_at DESC LIMIT 10;

-- What went wrong first, in reviewed answers
SELECT step, mode, count(*) FROM reviews WHERE NOT good GROUP BY 1, 2 ORDER BY 3 DESC;

-- Thumbs for each page and workflow
SELECT page, workflow, count(*) FILTER (WHERE good) AS good, count(*) FILTER (WHERE NOT good) AS bad FROM answer_feedback GROUP BY 1, 2;

-- Why answers were not good
SELECT reason, count(*) FROM answer_feedback, unnest(reasons) AS reason GROUP BY 1 ORDER BY 2 DESC;
```

### The routes

| Route | Does |
|---|---|
| `POST /api/clicks` | Takes a batch of up to 50 clicks. Answers 202 |
| `GET /api/activity` | Totals, trends and the latest clicks for the signed-in reader |
| `GET /api/activity/opened` | The ten books opened last, each once, with the time and the search that led to it |
| `GET /api/activity/live` | New clicks as server-sent events |
| `PUT /api/activity/recording` | Turns recording on or off |
| `GET /api/activity/export` | Everything recorded, as JSON |
| `DELETE /api/activity` | Deletes it. With `?reading=1`, reading progress too |
| `GET /api/reviews` | The next answer to review, and the counts |
| `PUT /api/reviews/:id` | Saves one verdict |
| `POST /api/runs/:id/feedback` | Saves a thumb: `{ "good": false, "page": "ask", "reasons": ["too_long"], "comment": "" }`. `"good": null` takes it back |

### Add to it

| To | Do this |
|---|---|
| Follow a new list | Put `data-surface="name"` on it, and give the name a label in `PLACES` in `web/app/activity/page.tsx` |
| Give an item a position that the order of links does not show | Put `data-rank` on it |
| Tell buttons apart | Put `data-click="code"` on the button. Without it the page says "Pressed a button" |
| Tie clicks to a search | Put `data-search` with the search id on the list |
| Change how trends are scored | Change `trending()` in `db/schema.sql`. The page and the suggestions both follow |
| Change how much clicks count in suggestions | Change `WEIGHTS["trending"]` in `ai/bookhound/retrieval/recommend.py` |

Codes are lower case, start with a letter, and have at most 40 characters. The API refuses the whole batch otherwise.

### Test it

`make test` runs everything. The tests for this are `api/test/activity.test.ts`, `api/test/feedback.test.ts` and `ai/tests/test_trending.py`. They cover a click that arrives twice, a broker that is away, a typed query that tries to get in, one reader looking for another's clicks, a document whose permission is withdrawn, recording turned off, and deletion. The test with a real broker is skipped when `nats-server` is not installed.

### Follow it in Langfuse

Open the newest `recommend` trace. The step `by_clicks` is the click signal, next to `by_content`, `by_session`, `by_answers` and `by_novelty`. [TRACING-GUIDE.md](TRACING-GUIDE.md) explains how to get there. Clicks themselves are not traced, because no model is involved.

### Turn on the event stream (optional)

Clicks go straight to Postgres by default, and nothing below is needed for that.

1. Install `nats-server` from its [official releases](https://github.com/nats-io/nats-server/releases), check the published checksum, and put it on the `PATH`.
2. In `.env`, set `NATS_URL=nats://127.0.0.1:4222` and `NATS_TOKEN` to a long random value that starts with a letter. `DATA_DIR` must be set.
3. Run `infra/services.sh`. It adds the service `com.bookhound.stream` and restarts the other Bookhound services, so choose a quiet moment.
4. Activity now says "through the event stream".

To turn it off, empty `NATS_URL`, run `launchctl bootout gui/$(id -u)/com.bookhound.stream`, remove `~/Library/LaunchAgents/com.bookhound.stream.plist` and restart the API.

### When something is wrong

| What you see | Look at |
|---|---|
| No new clicks | Is **Record what I press** on? A tab that was open during an update may need a reload |
| Still none | In the browser's network panel, `POST /api/clicks` should answer 202. A 400 means that a code does not fit the pattern |
| `relation "clicks" does not exist` | The Python service creates the tables when it starts. Restart it, then the API |
| Activity keeps saying "Connecting" | The live connection does not get through. See `api.log`, and check that the proxy does not buffer `/api/activity/live` |
| A click is stored but a book is not in **What you come back to** | It was pressed in **Read next**, or it scores below the first eight |
| Clicks on one book are missing | The reader may not open that document |
| "straight from the database" with `NATS_URL` set | The broker is not reachable, or the token differs. See `api.log` and `stream.log`. Nothing is lost |
| Nothing to review | Ask a question first. Only your own answers appear |

With `infra/services.sh`, the logs are in `~/Library/Logs/bookhound/`.

### Privacy

- Clicks stay on the computer that holds the library, and each reader sees only their own.
- Turning recording off is enforced by a trigger in the database, so no program can forget it. The place in each book is still kept.
- Deleting is permanent. A click that was still on its way when the reader deleted is refused.
- Clicks are removed after 400 days.
- A review note and the comment under a thumb are free text and stay in Postgres. They are not in the clicks, the logs or Langfuse, which get only the verdict and the codes.

## Part 3. For the interviewer

### In one paragraph

Bookhound is a private library with search, answers and suggestions, running on one small computer. React captures clicks, Node validates and stores them, Postgres holds them, a live page shows them, and a recommender written as a LangGraph graph uses them. The same design can run through an event log, and works without one.

### Five minutes

| Minute | Show | Say |
|---|---|---|
| 0 | **Activity** in one window, the library in another | "Clicks are the cheapest honest signal about what a reader wants" |
| 1 | Run a search, open the second result, watch the line appear | "It knows the list and the position. It does not hold the title or the query" |
| 2 | The diagram in Part 1 | "Delivery is at least once and the write is idempotent. The browser makes the id, so a retry is harmless" |
| 3 | **Read next**, then its trace in Langfuse, step `by_clicks` | "Clicks are one source of five, and every suggestion gives its reason" |
| 4 | **Review answers** | "Clicks say what was tempting. Only a person can say what was right" |
| 5 | The limits below | "This is what I would do next, and what I have not proved" |

### The choices, and what they cost

| Choice | Why | Cost |
|---|---|---|
| One listener, not a call in each component | A new page is covered without work | Every list needs a name in the markup |
| Ids and codes only | Private reading stays private, and a leak of the table says little | Text analysis of clicks is impossible |
| Postgres first, broker optional | One reader makes a few clicks a minute. In the same query, Postgres can check permissions | Replay and independent consumers need the broker |
| At least once, with a unique key | Simpler than exactly once, with the same table at the end | Every consumer must be idempotent |
| Server-sent events, not WebSocket | Data flows one way, and the browser reconnects by itself | One open connection for each Activity page |
| Trends in one SQL function | The page and the recommender cannot disagree | Less flexible than code |
| Suggestions do not count as interest | It stops the recommender from feeding itself | A good suggestion takes longer to show as a trend |

### Questions that come up

**Why not Kafka?** Memory and need. Kafka starts with a heap of 1 GB by default, on a computer that also runs the models. NATS JetStream gives the parts that matter here (a durable log, consumers that remember their place, replay, deduplication) in one small program. If a tool that speaks only Kafka's protocol had to read the clicks, Kafka would be the right choice.

| Kafka | JetStream | Here |
|---|---|---|
| Topic | Stream and subjects | `CLICKS`, `clicks.v1.<reader hash>.<name>` |
| Consumer group and offset | Durable consumer | `store` |
| Partition key | Part of the subject | The reader's hash |
| Idempotent producer | Message id | Reader's hash and click id |
| Retention | `max_age` | 7 days |

**Is it exactly once?** No. It is at least once with an idempotent write. The table ends up the same.

**What can be lost?** A click made just as the page closes, if the server is away. The page waits for nothing, and that is the price.

**What happens if the broker stops?** The API writes to Postgres itself and tries the broker again every few seconds.

**How would it grow?** Move the consumer out of the API, add broker replicas, and partition `clicks` by month. The function that stores a click stays the same.

**How do you know the suggestions got better?** I do not, yet. `bookhound eval recommendations USER` replays past openings. Running it with the click weight as it is and again with zero would show the difference, but it needs at least 20 opened documents. After that, mixing both lists and counting which side is opened needs fewer clicks than an A/B test.

**How do you handle position bias?** The position is stored, so it can be corrected. It is not corrected yet, because that needs positions for what was shown and not pressed.

### What is not done

- No evidence yet that clicks improve the suggestions.
- No correction for position bias.
- The stream has one consumer. If a second one is never needed, the stream should be removed.
- Reviews need a person. Until about twenty answers have been marked, the counts mean little.

The full reasoning is in [DECISIONS.md](DECISIONS.md), decisions 30 and 31.
