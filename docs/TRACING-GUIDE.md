# See the AI work: LangGraph and Langfuse for a first-time user

This guide takes you from nothing to following one question through every step the AI took. It assumes you have used neither tool. Plan about twenty minutes. Menu names are those of Langfuse 4.106.

## The idea in one minute

- **LangGraph runs the work.** It is a Python library inside Bookhound's `ai` service. You describe steps and the arrows between them, and it runs them in order.
- **Langfuse shows the work.** It is a separate website on your own server. Bookhound sends it a record of every run, and you open it in a browser.

A comparison: LangGraph is the kitchen, and Langfuse is the camera above the counter. Dinner is still cooked if the camera is off.

```mermaid
flowchart LR
    You([You ask a question]) --> Web[Bookhound web page] --> AI[ai service]
    subgraph AI [ai service]
      G[LangGraph runs the steps]
    end
    G -- answer --> You
    G -. a record of each step .-> L[(Langfuse)]
    L --> See([You look at the trace])
```

## Words you will meet

**LangGraph**

| Word | Meaning | In Bookhound |
|---|---|---|
| Graph | A set of steps with arrows between them | There are five, see below |
| Node | One step. A plain Python function | `plan`, `write` |
| Edge | An arrow: what comes next | After `write` comes `verify` |
| Conditional edge | An arrow that depends on the result | `verify` goes back to `write` if a statement has no source |
| State | The notebook that is handed from step to step | The question, the passages found, the draft answer |
| Tool | Something the AI may use | Search passages, read pages |
| Agent | An AI that decides what to do next, within limits | The answers graph |
| Orchestration | Who does what, in which order, and when to stop | The graph itself |

**Langfuse**

| Word | Meaning | In Bookhound |
|---|---|---|
| Trace | The record of one complete run | One question, or one stage of one book |
| Observation | One step inside a trace. Also called a span | `plan`, `search_passages` |
| Root observation | The first step, which holds all the others | `ask_bookhound` |
| Generation | A step in which a language model wrote something. It has a model name and a number of tokens | `write` inside `write` |
| Token | A piece of a word. Models read and write in tokens | |
| Session | Traces that belong together | A conversation, or all stages of one book |
| Score | A measurement of quality on a trace | `statements supported` |
| Eval | A test of quality with known questions, or a check on each real answer | `eval: retrieval` |
| Latency | How long something took | |
| Organisation, project | Folders for traces | Both are called Bookhound |

## Part 1. Start it

**LangGraph has nothing to start.** It runs inside the `ai` service, so when Bookhound answers questions, LangGraph is running. There is no page to log in to.

**Langfuse runs in containers on the server.** It starts again by itself after a restart, once someone has logged in to the Mac. To check it, open a terminal on the server:

```bash
cd ~/langfuse
docker-compose ps          # six services, all "Up"
curl http://127.0.0.1:3100/api/public/health     # {"status":"OK", ...}
```

| To do this | Run this in `~/langfuse` |
|---|---|
| Start | `docker-compose up -d` |
| Stop, and keep all traces | `docker-compose stop` |
| See what is wrong | `docker-compose logs --tail 50 langfuse-web` |

Never run `docker-compose down -v`. The `-v` deletes every trace.

If Docker does not answer, the small virtual machine under it is off. Run `colima start` first.

## Part 2. Log in for the first time

1. On a computer in your tailnet, open `https://<machine>.<tailnet>.ts.net:8444`. It is Bookhound's own address with `:8444` at the end.
2. Choose **Sign up**. Enter a name, an email address and a new password. This account exists only on your server, and no email is sent.
3. You join the Bookhound project as its owner. If you see a list of organisations, open **Bookhound**, then the project **Bookhound**.
4. **Close the door behind you.** Until you do, anyone in your tailnet can sign up as an owner. On the server:

   ```bash
   cd ~/langfuse
   echo 'AUTH_DISABLE_SIGNUP=true' >> .env
   docker-compose up -d langfuse-web
   ```

Next time, use **Sign in** on the same page.

## Part 3. Your first trace

1. In Bookhound, open **Ask** and ask something your books can answer.
2. In Langfuse, open **Tracing** in the menu on the left, under Observability.
3. Look for the newest row named `ask_bookhound`. If the list is empty, set the time range at the top to the last hour and refresh. A trace can take a few seconds to arrive.
4. Click the row. You now see the steps as a tree. It looks like this real run, shortened:

   ```
   ask                          37.6 s   the whole question
     plan                        7.4 s   decide what to look for
     act                         0.1 s   use the tools
       search_passages
         search
           by_words                      exact words
           by_meaning                    similar meaning
           combine
           explain
     write                      22.8 s   write the answer from the passages
     verify                      7.3 s   check each statement against its source
   ```

5. Click any step. The panel shows its time, its model and tokens if it used one, and its details.
6. Find **Scores** on the trace. `statements supported` of 1 means every statement in the answer is backed by a source.
7. Switch from the tree to **Timeline** to see where the time went, or to **Graph** to see the steps as a drawing. In the graph, **Aggregated** shows the shape and **Expanded** shows each call as it happened.

The details of `write` say what kind of question it was (`intent`), which blocks the answer has, whether it fell back to running text (`format_fallback`) and how many sources were dropped (`invalid_citation_count`). These are words from lists in the code and never text from a book, so they are shown although other text is withheld.

**"[content withheld]" is not an error.** Bookhound sends the structure and leaves out questions, titles and passages. To see the text too, set `TRACE_CONTENT=true` in Bookhound's `.env` and restart the `ai` service and the worker. Only later traces have it. Collections that opted out of AI stay withheld.

## Part 4. How the AI team is organised

The answers graph is where several roles work together. Each has its own prompt and its own job:

| Role | Node | Job |
|---|---|---|
| Planner | `plan` | Turns the question into searches |
| Researcher | `act` | Runs the tools and collects passages |
| Critic | `reflect` | Asks whether something is missing, and may send the researcher out again |
| Writer | `write` | Answers from the passages only, with sources |
| Checker | `verify` | Tests each statement against its source, and may send the draft back once |

```mermaid
flowchart LR
    S([question]) --> plan --> act
    act -. enough found .-> write
    act -. something missing .-> reflect
    reflect -. search again .-> act
    reflect -. enough .-> write
    write --> verify
    verify -. a statement has no source .-> write
    verify -. all backed .-> E([answer, saved])
    E --> suggest
```

**What to call this.** It is one agent workflow with specialised roles. The path is fixed, the loops have limits, and the model decides only what happens inside a step. It is not a group of independent agents that talk to each other freely. That is a choice: cost stays bounded and each role can be tested alone. Saying it this way is accurate, and it is a stronger answer to an interviewer than "multi-agent" on its own.

The other four graphs are pipelines:

| Graph | What it does | Name in Langfuse | File |
|---|---|---|---|
| Ingestion | Reads a book, catalogues it, cuts it into passages, embeds them | `ingest: identify`, `ingest: extract`, `ingest: embed` | `ai/bookhound/ingestion/ingest.py` |
| Identification | Finds title, authors and kind: rules first, a model if needed | Inside `ingest: identify` | `ai/bookhound/ingestion/identify.py` |
| Search | Words and meaning side by side, then one list | `search page`, or inside `ask_bookhound` | `ai/bookhound/retrieval/search.py` |
| Recommendations | Five kinds of suggestion side by side, then one ranking | `recommend` | `ai/bookhound/retrieval/recommend.py` |

To draw all five from the code itself:

```bash
cd ai
uv run bookhound draw-graphs            # all five
uv run bookhound draw-graphs answers    # one
```

Paste the output into <https://mermaid.live> to see the picture. It contains only the names of the steps.

**LangGraph Studio is optional.** It is a visual debugger for graphs. Its page belongs to LangSmith and needs a LangSmith account, so Bookhound does not use it. The Graph view in Langfuse shows the same steps and stays on your server.

## Part 5. Find your way around Langfuse

| Menu | Use it to |
|---|---|
| **Home**, **Dashboards** | See totals, time and tokens over a period |
| **Tracing** | Find one run. Start here |
| **Sessions** | Follow a whole conversation, or one book through every stage |
| **Users** | See use by reader. Readers appear as a code, not a name |
| **Scores** | See quality over time, under **Analytics** |

You can ignore Prompts, Skills, Playground, Evaluators, Datasets, Experiments and AI Gateway. Bookhound keeps its prompts in the repository and runs its own evals, so those pages are empty.

At first, Tracing shows one row for each run, because the filter **Is Root Observation** is on. Remove it to see every single step.

Useful searches in Tracing:

| Question | Filter |
|---|---|
| Which answers were slow? | Name `ask_bookhound`, sort by latency |
| What did the model do? | Type `GENERATION` |
| What went wrong? | Level `ERROR` |
| How is one book doing? | Open **Sessions** and look for `document <number>` |

## Part 6. Evals: is it any good?

Two kinds of score arrive in Langfuse:

- **On every real run:** `answered`, `statements supported` and `identification confidence`, and for each finished book `book: complete` with the shares behind it.
- **From a test you start:** a trace named `eval: ...` with every metric as a score. Each graded answer also gets `eval: passed`, so you can open a failure and see which step broke. These are in the environment `eval`, so choose `default` to see only real use.
- **From you:** a verdict on the page **Review answers** puts `reader: good` and `reader: failed first` on the trace of that answer. Filter by them to go through your failures. Your note stays in Bookhound.
- **From a model that failed:** an answer that could not be used is marked `WARNING` and names the field that was wrong. Filter by level to find them. The version of a call to a model is the version of its prompt.

```bash
cd ai
uv run bookhound eval retrieval    # does search find the right page?
uv run bookhound eval answers      # does the whole agent answer correctly? Slow
```

The test questions in `ai/evals/golden.jsonl` are about the sample library. Against your own books the result means nothing until you add questions about them. [EVALS-GUIDE.md](EVALS-GUIDE.md) shows how. The page **Quality** in Bookhound shows the same results.

## Show it to someone in five minutes

1. Ask a question in Bookhound and point at the sources.
2. Open the newest `ask_bookhound` trace and walk down the tree: plan, search, write, verify.
3. Switch to **Graph** and explain the two loops and why they are limited.
4. Show the scores, and say that every answer is checked, not only the tests.
5. Open the session of one book, and show the same tools at work on ingestion.

## When something is not right

| You see | Do this |
|---|---|
| The page does not open | Check that this computer is on the tailnet. Then `docker-compose ps` on the server |
| No **Sign up** option | Sign-up is closed. Use **Sign in** |
| You are logged in but see no project | You signed up before the defaults were set. Ask the owner to invite you |
| No traces | Check that `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL` are set in Bookhound's `.env`, then restart the `ai` service and the worker |
| Bookhound works but Langfuse is down | Nothing is broken. Those runs are just not recorded |
| You forgot the password | No mail server is set up, so there is no reset email. Ask for help before changing anything in its database |

## Read more

To label traces and run the tests, follow [AI-EVAL-RUNBOOK.md](AI-EVAL-RUNBOOK.md).

- [ARCHITECTURE.md](ARCHITECTURE.md), section "Graphs and traces", and decisions 14 and 28 in [DECISIONS.md](DECISIONS.md)
- LangGraph: <https://docs.langchain.com/oss/python/langgraph/overview>
- Langfuse concepts: <https://langfuse.com/docs/observability/data-model>
