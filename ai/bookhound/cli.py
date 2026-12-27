"""Command line. Verbs follow add, process, status, reprocess, remove."""
import logging
from pathlib import Path

import typer

from . import db, evals, prompts, tracing
from .config import settings
from .ingestion import folders, ingest

app = typer.Typer(no_args_is_help=True, add_completion=False)
eval_app = typer.Typer(no_args_is_help=True)
app.add_typer(eval_app, name="eval", help="Measure retrieval, answers, identification and recommendations")


@app.callback()
def start(ctx: typer.Context):
    ctx.call_on_close(lambda: (tracing.flush(), db.pool().close()))
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")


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
        folders.watch()
    typer.echo(f"{ingest.process_documents(limit)} steps done")


@app.command()
def status():
    """Counts per stage, and the most common errors."""
    for r in db.rows("SELECT stage, count(*) AS n, sum(page_count) AS pages FROM documents GROUP BY 1 ORDER BY 1"):
        typer.echo(f"{r['stage']:<11} {r['n']:>7} documents {r['pages'] or 0:>9} pages")
    for r in db.rows("SELECT left(error,100) AS e, count(*) AS n FROM documents WHERE stage='failed' GROUP BY 1 ORDER BY 2 DESC LIMIT 5"):
        typer.echo(f"  {r['n']} failed: {r['e']}")


@app.command()
def reprocess_document(document_id: int):
    ingest.reprocess_document(document_id)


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
def draw_graphs(name: str = typer.Argument(None, help="answers, ingestion, identification, search or recommendations")):
    """Print the LangGraph graphs as Mermaid diagrams, drawn from the code."""
    from .agent import graph
    from .ingestion import identify
    from .retrieval import recommend, search
    graphs = {"answers": graph.GRAPH, "ingestion": ingest.GRAPH, "identification": identify.GRAPH, "search": search.GRAPH, "recommendations": recommend.GRAPH}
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
def answers(unreviewed: bool = False, prompt: list[str] = typer.Option([], help="Try another version, such as write=v2. Repeat for more")):
    """The whole agent on the reviewed questions, with the first component that broke for each failure."""
    choices = dict(p.partition("=")[::2] for p in prompt)
    if choices and settings().model_provider == "offline":
        raise typer.BadParameter("The offline baseline uses no prompts, so every version would score the same. Set up a model first.")
    ready()
    try:
        with prompts.trying(choices):
            r = evals.answers(unreviewed)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    if r["config"]["prompts"]:
        typer.echo("prompts: " + ", ".join(f"{n} {v}" for n, v in r["config"]["prompts"].items()))
    for a, b in r["metrics"].items():
        typer.echo(f"{a}: {b}")
    for f in r["failures"]:
        typer.echo(f"{f['cause']}: {f['question']}")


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
def identification():
    typer.echo(evals.identification())


@eval_app.command()
def recommendations(user: str):
    typer.echo(evals.recommendations(user))


@eval_app.command()
def draft(n: int = 50):
    """Draft golden questions from random passages, for a person to review."""
    typer.echo(f"{evals.draft_golden(n)} to review in {evals.own_file('golden.jsonl')}")


if __name__ == "__main__":
    app()
