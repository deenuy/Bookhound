"""Command line. Verbs follow add, process, status, reprocess, remove."""
import json
import os
import sys
import uuid
from pathlib import Path

import typer

from . import db, evals, lifecycle, log, logfiles, prompts, story, tracing
from .agent import personal
from .config import settings
from .ingestion import folders, ingest

# Crashes are logged as one line by lifecycle, not drawn as a box for a person to read in a terminal.
app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)
eval_app = typer.Typer(no_args_is_help=True)
app.add_typer(eval_app, name="eval", help="Measure retrieval, answers, identification and recommendations")


@app.callback()
def start(ctx: typer.Context):
    ctx.call_on_close(lambda: (tracing.flush(), db.pool().close()))
    log.setup("worker" if ctx.invoked_subcommand == "process-documents" else "cli")
    lifecycle.install_crash_logging()


def ready():
    db.migrate()
    db.check_embedding_profile()


@app.command()
def add_documents(folder: Path = typer.Argument(None)):
    """Find new and changed files. Top-level folders become collections."""
    ready()
    root = folder or (Path(settings().library_dir) if settings().library_dir else None)
    if not root:
        raise typer.BadParameter("Give a folder, or set LIBRARY_DIR")
    typer.echo(ingest.add_documents(root.expanduser().resolve()))


@app.command()
def add_folder(folder: Path):
    """Add a folder that the background worker watches."""
    ready()
    typer.echo(folders.add_folder(str(folder.expanduser().resolve())))


@app.command()
def process_documents(limit: int = None, watch: bool = False):
    """Identify, extract and embed whatever is waiting. With --watch it keeps running and looks for new files."""
    ready()
    if watch:
        lifecycle.install(give_back=ingest.give_back)  # SIGTERM finishes the batch in hand and gives its document back
        log.get().info("service.started", pid=os.getpid())
        folders.watch(stop=lifecycle.stopping)
        log.get().info("service.stopped")
        return
    typer.echo(f"{ingest.process_documents(limit)} steps done")


@app.command()
def logs(files: list[Path] = typer.Argument(None, help="Log files. Default: the Bookhound log folder"),
         request: str = typer.Option(None, help="One request, by the reference a reader quotes"),
         document: int = typer.Option(None, help="One document, by its number"),
         run: str = typer.Option(None, help="One question or search, by its run id"),
         level: str = typer.Option("info", help="debug, info, warning or error")):
    """Shows the log lines for one request, document or run in time order. Reads stdin when no file is given."""
    if files:
        items = logfiles.records(files)
    elif not sys.stdin.isatty():
        items = _lines(sys.stdin)
    else:
        items = logfiles.records(sorted(logfiles.LOG_DIR.glob("*.log*")))
    for r in logfiles.matching(items, request, document, run, level):
        typer.echo(logfiles.render(r))


def _lines(stream):
    for line in stream:
        if "{" in line:
            try:
                yield json.loads(line[line.find("{"):])
            except json.JSONDecodeError:
                continue


@app.command()
def rotate_logs(folder: Path = typer.Option(logfiles.LOG_DIR, help="The folder with the service logs")):
    """Cuts back the service logs that are over 10 MB, keeping five older copies. Run hourly by launchd."""
    log.setup("rotate")
    for name in logfiles.rotate(folder):
        log.get().info("logs.rotated", detail=name)


@app.command()
def ship_logs(once: bool = typer.Option(False, "--once", help="One pass, printed as JSON, then exit"),
              folder: Path = typer.Option(logfiles.LOG_DIR, help="The folder with the service logs")):
    """Sends the service logs to OpenSearch for the Logs page, and deletes the days older than LOG_SEARCH_DAYS. Runs as a service when LOG_SEARCH=on."""
    from datetime import UTC, datetime

    from .logsearch import shipper, store

    log.setup("ship")
    if not settings().log_search:
        raise typer.BadParameter("LOG_SEARCH is off. Set LOG_SEARCH=on in .env first.")
    if settings().log_search_days < 1:
        raise typer.BadParameter("LOG_SEARCH_DAYS must be at least 1.")
    ship = shipper.Shipper(folder, settings().data_dir / "logsearch" / "shipper.json", store.Store(settings().opensearch_url), settings().log_search_days)
    if once:
        typer.echo(json.dumps(ship.cycle(datetime.now(UTC)), indent=1))
        return
    lifecycle.install()
    log.get().info("service.started", pid=os.getpid())
    shipper.watch(ship, interval=5, stop=lifecycle.stopping)
    log.get().info("service.stopped")


@app.command()
def prune_logs():
    """Deletes the daily log indices older than LOG_SEARCH_DAYS. ship-logs does this every hour, so this is for a check by hand."""
    from datetime import UTC, datetime

    from .logsearch import store

    log.setup("ship")
    if not settings().log_search:
        raise typer.BadParameter("LOG_SEARCH is off. Set LOG_SEARCH=on in .env first.")
    gone = store.Store(settings().opensearch_url).prune(datetime.now(UTC).date(), settings().log_search_days)
    typer.echo(f"{len(gone)} daily indices deleted")


@app.command()
def conversation_story(id: str = typer.Argument(help="A conversation, or the turn or trace id that another app sent to the connector"), user: str = typer.Option(help="The login of the reader whose it is")):
    """Everything that the record holds of one conversation. It can hold text of private books."""
    try:
        told = story.conversation(str(uuid.UUID(id)), user)
    except ValueError:
        told = None
    told = told or story.calls(id, user)
    if not told:
        raise typer.BadParameter("This reader has no recorded conversation or call with that id. RECORD_CONVERSATIONS must be on while it happens.")
    typer.echo(told)


@app.command()
def weekly_report(user: str = typer.Option(help="The login of the reader"), days: int = typer.Option(7, min=1)):
    """The books searched most, the questions without a good answer, the answers that the books back least, and the slowest searches."""
    typer.echo(story.report(user, days))


@app.command()
def status():
    """Counts per stage, and the most common errors."""
    for r in db.rows("SELECT stage, count(*) AS n, sum(page_count) AS pages FROM documents GROUP BY 1 ORDER BY 1"):
        typer.echo(f"{r['stage']:<11} {r['n']:>7} documents {r['pages'] or 0:>9} pages")
    for r in db.rows("SELECT left(error,100) AS e, count(*) AS n FROM documents WHERE stage='failed' GROUP BY 1 ORDER BY 2 DESC LIMIT 5"):
        typer.echo(f"  {r['n']} failed: {r['e']}")


@app.command()
def progress(as_json: bool = typer.Option(False, "--json", help="For scripts and agents"),
             ask: str = typer.Option("", help="A question about the progress, answered by the chat model named in .env")):
    """How far the library has got, what is being worked on, what failed and about how long the rest takes. Changes nothing."""
    from .ingestion import forecast
    from .llm import models
    report = forecast.forecast()
    if not ask:
        typer.echo(json.dumps(report, indent=2) if as_json else forecast.as_text(report))
        return
    if models.is_offline():
        raise typer.BadParameter("The offline baseline has no chat model. Leave --ask out to see the report.")
    for part in models.stream_text("progress", prompts.get("progress"), f"Report:\n{json.dumps(report)}\n\nQuestion: {ask}"):
        typer.echo(part, nl=False)
    typer.echo()


@app.command()
def reprocess_document(document_id: int):
    ingest.reprocess_document(document_id)


@app.command()
def read_outdated_again():
    """Read the books again that an older version read. Titles, scanned pages and notes stay, and no book is stored twice."""
    typer.echo(f"{ingest.read_outdated_again()} queued again")


@app.command()
def retry_failed():
    typer.echo(f"{ingest.retry_failed()} queued again")


@app.command()
def remove_document(document_id: int):
    """Removes a document from Bookhound. The file on disk is not touched."""
    db.rows("DELETE FROM documents WHERE id=%s", (document_id,))


@app.command()
def reset_password(user: str):
    """Remove a forgotten sign-in password. USER is the login shown on the Account page."""
    ready()
    db.rows("DELETE FROM sessions WHERE user_id=%s", (user,))
    done = db.rows("UPDATE accounts SET password=NULL WHERE user_id=%s RETURNING user_id", (user,))
    typer.echo("Removed. A new one can be set on the Account page" if done else "No such account")


@app.command()
def set_collection(name: str, ai: bool = None, members: str = typer.Option(None, help="Comma separated logins. Empty string means everyone")):
    """Set who can see a collection and whether AI may process it."""
    if members is not None:
        db.rows("UPDATE collections SET members=%s WHERE name=%s", ([m.strip() for m in members.split(",") if m.strip()], name))
    if ai is not None:
        ingest.set_ai(name, ai)
    typer.echo(db.one("SELECT * FROM collections WHERE name=%s", (name,)) or "No such collection")


@app.command()
def check_setup(folder: Path):
    """Read the sample library in, search it and ask it something. For a new installation: make verify runs this with a database of its own."""
    from . import checkup
    if settings().model_provider != "offline":
        raise typer.BadParameter("This is for the sample library. Run: make verify")
    if not checkup.run(checkup.of_setup(folder), typer.echo):
        raise typer.Exit(1)


@app.command()
def check_models():
    """Ask the embedding model and the chat model named in .env for one short thing each. Needs Ollama."""
    ready()
    from . import checkup
    if not checkup.run(checkup.of_models(), typer.echo):
        raise typer.Exit(1)


@app.command()
def redraw_covers():
    """Make every cover again, after their design has changed. Documents are not processed again."""
    ready()
    typer.echo(f"{ingest.redraw_covers()} covers")


@app.command()
def build_search_index():
    """Build the vector indexes. Run once after the first bulk load."""
    ready()
    ingest.build_search_index()


@app.command()
def regenerate_embeddings():
    """Drop every vector and queue the library again under the configured model."""
    db.migrate()
    ingest.regenerate_embeddings()


@app.command()
def draw_graphs(name: str = typer.Argument(None, help="answers, coach, executive, interview, ingestion, identification, search, recommendations or online")):
    """Print the LangGraph graphs as Mermaid diagrams, drawn from the code."""
    from .agent import graph
    from .ingestion import identify
    from .online import graph as online
    from .retrieval import recommend, search
    graphs = {"answers": graph.GRAPH, "coach": graph.COACH, "executive": graph.EXECUTIVE, "interview": graph.INTERVIEW, "ingestion": ingest.GRAPH, "identification": identify.GRAPH, "search": search.GRAPH, "recommendations": recommend.GRAPH, "online": online.GRAPH}
    if name and name not in graphs:
        raise typer.BadParameter("Choose one of " + ", ".join(graphs))
    for n in [name] if name else graphs:
        typer.echo(f"%% {n}\n{graphs[n].get_graph().draw_mermaid()}")


@eval_app.command()
def retrieval(k: int = 10, unreviewed: bool = False, gate: bool = False):
    """Keyword, meaning and hybrid on the same questions. With --gate it fails if hybrid got worse."""
    ready()
    before = db.one("SELECT metrics FROM eval_runs WHERE suite='retrieval' ORDER BY id DESC LIMIT 1")
    r = evals.retrieval(k, unreviewed)
    for mode, m in r["metrics"].items():
        typer.echo(f"{mode:<8} " + "  ".join(f"{a} {b}" for a, b in m.items()))
    typer.echo(f"hybrid against keyword: {r['config']['helped']} better, {len(r['config']['hurt'])} worse")
    for h in r["config"]["hurt"]:
        typer.echo(f"worse: {h['question']} | {h['keyword rank']} to {h['hybrid rank']}")
    for f in r["failures"]:
        typer.echo(f"missed: {f['question']} | expected {f['expected']}")
    if gate and (drops := evals.check_gate(r, before)):
        typer.echo("\n".join(drops))
        raise typer.Exit(1)


@eval_app.command()
def answers(unreviewed: bool = False, times: int = typer.Option(1, help="Ask each question this often. 3 or more to compare two versions"), prompt: list[str] = typer.Option([], help="Try another version, such as write=v2. Repeat for more"),
            profile: Path | None = typer.Option(None, help="Answer for this reader: a JSON file with about, how_to_answer, length or depth. Compare it with a run without")):
    """The whole agent on the reviewed questions, with the first component that broke for each failure."""
    choices = dict(p.partition("=")[::2] for p in prompt)
    if choices and settings().model_provider == "offline":
        raise typer.BadParameter("The offline baseline uses no prompts, so every version would score the same. Set up a model first.")
    ready()
    try:
        with prompts.trying(choices):
            r = evals.answers(unreviewed, times, personal.compile(personal.Profile.model_validate_json(profile.read_text())) if profile else personal.Notes())
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    if r["config"]["prompts"]:
        typer.echo("prompts: " + ", ".join(f"{n} {v}" for n, v in r["config"]["prompts"].items()))
    for a, b in r["metrics"].items():
        typer.echo(f"{a}: {b}")
    for f in r["failures"]:
        typer.echo(f"{f['cause']}: {f['question']}")


@eval_app.command("coach")
def eval_coach():
    """The interview coach: can the answer be said in the time, is it backed, and does a question to practise follow? Needs a model."""
    if settings().model_provider == "offline" or settings().answer_mode != "blocks":
        raise typer.BadParameter("The coach needs a model and ANSWER_MODE=blocks.")
    ready()
    r = evals.coached()
    for a, b in r["metrics"].items():
        typer.echo(f"{a}: {b}")
    for f in r["failures"]:
        typer.echo(f"{f['cause']}: {f['question']}")


@eval_app.command("exec")
def eval_exec():
    """The executive advisor: does a briefing help to decide, does it use the reader's numbers, and is a reply to the CFO marked fairly? Needs a model."""
    if settings().model_provider == "offline" or settings().answer_mode != "blocks":
        raise typer.BadParameter("The executive advisor needs a model and ANSWER_MODE=blocks.")
    ready()
    r = evals.advised()
    for a, b in r["metrics"].items():
        typer.echo(f"{a}: {b}")
    for f in r["failures"]:
        typer.echo(f"{f['cause']}: {f['question']}")


@eval_app.command()
def compare(suite: str = "answers"):
    """The last two runs of the same questions, one by one. Exits with 1 when a question got worse, so that a person looks before a release."""
    c = evals.compare(suite)
    if not c:
        raise typer.BadParameter(f"There are no two runs of eval {suite} with the same questions yet.")
    typer.echo(f"{c['questions']} questions, {c['times']} times each. Passed before: {c['passed'][0]}, now: {c['passed'][1]}. Changed: {', '.join(c['changed']) or 'nothing'}")
    if not c["same_library"]:
        typer.echo("The library changed between the two runs, so a difference can come from the books.")
    if c["times"] < 3:
        typer.echo("Each question ran fewer than 3 times. A single run can go either way.")
    for name in ("worse", "better"):
        for q in c[name]:
            typer.echo(f"{name}: {q}")
    if c["worse"]:
        raise typer.Exit(1)


@eval_app.command()
def reports():
    """Replay the "can't find it" reports and close the ones that are fixed."""
    ready()
    typer.echo(evals.reports()["metrics"])


@eval_app.command()
def decisions(max_error: float = 0.05):
    """Calibration of the decision model, and the thresholds it has earned."""
    ready()
    for a, b in evals.decision_model(max_error)["metrics"].items():
        typer.echo(f"{a}: {b}")


@eval_app.command()
def checker():
    """Compare the check behind "statements supported" with a person's labels, and correct what it reports."""
    ready()
    r = evals.checker()
    for a, b in r["metrics"].items():
        typer.echo(f"{a}: {b}")
    for f in r["failures"]:
        typer.echo(f"a person said {f['supported']}, the checker said {f['checker']}: {f['claim']}")


@eval_app.command()
def draft_claims(n: int = 40):
    """Collect claims from real answers, for a person to label. They go to DATA_DIR/evals/decisions.jsonl."""
    typer.echo(f"{evals.draft_claims(n)} to label in {evals.own_file('decisions.jsonl')}")


@eval_app.command()
def lookups(n: int = 200):
    """Type names and titles from the catalogue, some with a slip, and see whether they are found. No language model is used."""
    ready()
    r = evals.lookups(n)
    for a, b in r["metrics"].items():
        typer.echo(f"{a}: {b}")
    for f in r["failures"]:
        typer.echo(f"not found ({f['cause']}): {f['typed']}")


@eval_app.command()
def identification():
    """Check every catalogue entry for the faults that code can see, and compare types with your corrections."""
    ready()
    r = evals.identification()
    for a, b in r["metrics"].items():
        typer.echo(f"{a}: {b}")
    for name, ids in r["config"]["documents"].items():
        typer.echo(f"{name}: documents {', '.join(map(str, ids))}")


@eval_app.command()
def ingestion(per_book: int = 5):
    """Did every finished book arrive whole: its words, its code and tables, its vectors. Books with a fault are listed."""
    ready()
    r = evals.ingestion(per_book)
    for a, b in r["metrics"].items():
        typer.echo(f"{a}: {b if not isinstance(b, dict) else '  '.join(f'{k} {v}' for k, v in b.items())}")
    for f in r["failures"]:
        typer.echo(f"look at document {f['document']}: {', '.join(f['faults'])}")


@eval_app.command()
def recommendations(user: str):
    typer.echo(evals.recommendations(user))


@eval_app.command()
def progress():
    """Search quality over time: the same books and questions as every run, by keyword, by meaning and both. The first run makes the test set."""
    ready()
    from .llm import models
    from .progress import run as progress_run
    if models.is_offline():
        raise typer.BadParameter("The offline baseline has no real model for meaning, so a run would not measure search. Set up the embedding model first.")
    try:
        r = progress_run.run()
    except RuntimeError as e:
        raise typer.BadParameter(str(e)) from e
    c, m = r["config"], r["metrics"]
    typer.echo(f"Run {r['id']}, test set {c['set']['hash']}: {c['run']['books_present']} of {c['set']['books']} books, {c['run']['questions_run']} of {c['set']['questions']} questions.")
    if c["run"]["missing"]:
        typer.echo(f"{c['run']['missing']} books of the set are missing. This run is not compared with others.")
    for name, v in m["held_out"]["hybrid"].items():
        typer.echo(f"held out, both together, {name}: {v['mean']} (95% range {v['low']} to {v['high']})")
    for when, verdicts in m.get("paired", {}).items():
        if "held_out" not in verdicts:
            typer.echo(f"Not compared with the {when} run: {verdicts['note']}")
            continue
        for name, v in verdicts["held_out"]["hybrid"].items():
            typer.echo(f"against the {when} run, {name}: {v['difference']} (95% range {v['low']} to {v['high']}), {v['verdict']}")


@eval_app.command()
def draft(n: int = 50):
    """Draft golden questions from random passages, for a person to review."""
    typer.echo(f"{evals.draft_golden(n)} to review in {evals.own_file('golden.jsonl')}")


@app.command()
def mcp_serve(transport: str = typer.Option("stdio", help="stdio when a client starts this program, http for a client on this computer")):
    """Runs the read-only MCP connector. Off unless MCP_SERVER=on. Logs go to stderr, so stdout stays for the protocol."""
    from .connector import server as connector
    log.setup("mcp", stream=sys.stderr)
    if transport not in ("stdio", "http"):
        typer.echo("The transport is stdio or http.", err=True)
        raise typer.Exit(2)
    try:
        connector.start(transport)
    except connector.ConnectorError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from None
    except RuntimeError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1) from None


@app.command()
def mcp_token(name: str = typer.Option(..., help="A short label for the project, such as project-a. Lowercase letters, digits and dashes")):
    """Makes a credential for one project. Add its entry to MCP_CLIENTS in .env, then restart the connector. The token is shown once."""
    from .connector.auth import NAME, new_token
    if not NAME.fullmatch(name):
        typer.echo("Use 1 to 40 lowercase letters, digits or dashes, starting with a letter or digit.", err=True)
        raise typer.Exit(2)
    token, digest = new_token()
    typer.echo(f"Add to MCP_CLIENTS in .env (comma-separated with the others): {name}:{digest}")
    typer.echo(f"Token for {name}, shown once. Give it to that project as an environment variable, never in a file it commits: {token}")


@app.command()
def mcp_contract(check: bool = typer.Option(False, "--check", help="Fail when the file differs from the code, and write nothing")):
    """Writes docs/mcp-connector.schema.json from the tools the connector offers."""
    from .connector import contract
    text = contract.render()
    if check:
        if contract.SCHEMA_PATH.read_text() != text:
            typer.echo(f"{contract.SCHEMA_PATH} is out of date. Run `uv run bookhound mcp-contract` to write it.", err=True)
            raise typer.Exit(1)
        typer.echo("up to date")
        return
    contract.SCHEMA_PATH.write_text(text)
    typer.echo(f"written {contract.SCHEMA_PATH}")

if __name__ == "__main__":
    app()
