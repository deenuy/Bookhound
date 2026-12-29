"""Does a new installation work? Reads the sample library in and uses it, one check after the other. `make verify` runs it.

Every line proves something by doing it: a page is found because it was read, cut, given a vector and searched. A line that fails says what to do.
"""
import time
from collections.abc import Callable
from pathlib import Path

from . import db
from .config import EMBED_DIMS, settings
from .ingestion import ingest
from .llm import models
from .retrieval.search import Scope, search_passages

BOOK, WORDS, IDEA = "Practical Retrieval Systems", "vocabulary mismatch", "Why does reciprocal rank fusion use ranks instead of scores?"
READER = Scope("local")


class Wrong(Exception):
    """What is not right, and what to do about it."""


def database() -> str:
    db.migrate()
    db.check_embedding_profile()
    r = db.one("SELECT current_setting('server_version') AS v, (SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE') AS n")
    return f"PostgreSQL {r['v'].split()[0]}, {r['n']} tables"


def vectors() -> str:
    r = db.one("SELECT extversion AS v, '[1,2,3]'::vector <-> '[1,2,5]'::vector AS d FROM pg_extension WHERE extname='vector'")
    if not r or r["d"] != 2:
        raise Wrong("pgvector does not work in this database. Run: make db")
    return f"pgvector {r['v']}, distances are right"


def ingestion(folder: Path) -> str:
    ingest.add_documents(folder.resolve())
    ingest.process_documents()
    r = db.one("SELECT count(*) AS n, count(*) FILTER (WHERE stage='ready') AS ready, count(*) FILTER (WHERE stage='failed') AS failed, (SELECT count(*) FROM pages) AS pages FROM documents")
    if not r["ready"]:
        raise Wrong(f"No document of {r['n']} was read. The reason is in .dev/logs/setup.log")
    # A scan can not be read without text recognition. That is worth a word and does not make the rest wrong.
    rest = "" if r["ready"] == r["n"] else f", {r['n'] - r['ready']} not read: " + "; ".join(f"{d['title']}: {(d['error'] or 'waiting').splitlines()[0][:90]}" for d in db.rows("SELECT title, error FROM documents WHERE stage<>'ready' ORDER BY id LIMIT 3"))
    return f"{r['ready']} of {r['n']} sample documents read, {r['pages']} pages{rest}"


def index() -> str:
    ingest.build_search_index()
    r = db.one("""SELECT count(*) AS n, count(c.embedding) AS v FROM chunks c JOIN documents d ON d.id=c.document_id JOIN collections k ON k.name=d.collection WHERE d.stage='ready' AND k.ai_enabled""")
    built = db.one("SELECT count(*) AS n FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid WHERE c.relname IN ('chunks_embedding','documents_embedding') AND i.indisvalid")["n"]
    if not r["n"] or r["v"] != r["n"]:
        raise Wrong(f"{r['v']} of {r['n']} passages have a vector. Run make verify again, and look in .dev/logs/setup.log")
    if built < 2:
        raise Wrong("The vector index was not built. Run: cd ai && uv run bookhound build-search-index")
    return f"{r['n']} passages, each with a vector of {EMBED_DIMS} numbers, and the index over them"


def found(question: str, mode: str) -> str:
    hits = search_passages(question, READER, mode=mode)
    hit = next((p for p in hits if p.title == BOOK), None)
    if not hit:
        raise Wrong(f"“{question}” did not find {BOOK}, which is in the sample library")
    return f"“{question}” finds {hit.title}, page {hit.page}"


def answer() -> str:
    from .agent import ask
    r = ask("What is vocabulary mismatch in search?", Scope("local"))
    cited = [s for s in r["sources"] if s["cited"]]
    if not r["checks"]["answered"] or not cited:
        raise Wrong("The question was not answered with a source. Look in .dev/logs/setup.log")
    return f"a question is answered with its source, {cited[0]['title']}, page {cited[0]['page']}"


def of_setup(folder: Path) -> list[tuple[str, Callable[[], str]]]:
    return [("Database", database), ("Vector store", vectors), ("Ingestion", lambda: ingestion(folder)), ("Vector index", index),
            ("Search by words", lambda: found(WORDS, "keyword")), ("Search by meaning", lambda: found(IDEA, "meaning")), ("Ask", answer)]


def _answers(name: str, ask: Callable[[], object]) -> object:
    try:
        return ask()
    except Exception as e:  # noqa: BLE001
        raise Wrong(f"{name} did not answer: {str(e).splitlines()[0][:120] if str(e) else type(e).__name__}. Run: make models") from e


def embedding() -> str:
    _answers(settings().embed_model, lambda: models.embed(["A delta is the land that a river builds."]))
    return f"{settings().embed_model} makes vectors of {EMBED_DIMS} numbers"


def chat() -> str:
    said = _answers(settings().chat_model, lambda: "".join(models.stream_text("progress", "Answer in one short sentence.", "Say that you are ready.")).strip())
    if not said:
        raise Wrong(f"{settings().chat_model} said nothing. Try: ollama run {settings().chat_model}")
    return f"{settings().chat_model} answers"


def of_models() -> list[tuple[str, Callable[[], str]]]:
    return [("Embedding model", embedding), ("Chat model", chat)]


def run(checks: list[tuple[str, Callable[[], str]]], say: Callable[[str], None]) -> bool:
    """Stops at the first one that fails, because the later ones build on it."""
    for name, check in checks:
        start = time.monotonic()
        try:
            text, ok = check(), True
        except Exception as e:  # noqa: BLE001  whatever it is, the reader gets a line and not a stack
            text, ok = str(e).splitlines()[0] if str(e) else type(e).__name__, False
        say(f"  {'ok  ' if ok else 'FAIL'}  {name:<18} {text}  ({time.monotonic() - start:.1f} s)")
        if not ok:
            return False
    return True
