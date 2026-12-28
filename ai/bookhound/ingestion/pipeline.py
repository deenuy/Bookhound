"""What the Ingestion page shows: the graph as the code has it, the step that runs now, and what became of each book."""
import filecmp

from .. import db
from ..config import settings
from . import identify, ingest
from .folders import get_state

PAGE = 25
WORKING = "d.lease_until > now() AND d.error IS NULL"
STATES = {"working": WORKING, "waiting": f"d.stage IN ('added','identified','extracted') AND NOT coalesce({WORKING}, false)",
          "ready": "d.stage = 'ready'", "incomplete": "d.stage = 'ready' AND d.faults <> '{}'", "failed": "d.stage = 'failed'"}
# What a catalogue entry can hold. A paper has no publisher and an article no chapters, so a gap is a fact and not always a fault.
METADATA = {"authors": "d.authors <> '{}'", "year": "d.year IS NOT NULL", "publisher": "coalesce(d.publisher, '') <> ''", "identifier": "d.identifiers <> '{}'",
            "summary": "coalesce(d.summary, '') <> ''", "topics": "d.topics <> '{}'", "contents": "d.outline <> '[]'"}
SEEN = "d.collection IN (SELECT name FROM collections WHERE members='{}' OR %(u)s = ANY(members))"


def graphs() -> list[dict]:
    """Nodes and edges read from the compiled graphs, so the picture can not differ from what runs."""
    out = []
    for name, module in (("ingestion", ingest), ("identification", identify)):
        g = module.GRAPH.get_graph()
        out.append({"name": name, "file": "ai/" + module.__name__.replace(".", "/") + ".py", "nodes": list(g.nodes),
                    "edges": [{"from": e.source, "to": e.target, "conditional": e.conditional} for e in g.edges]})
    return out


def cover(doc_id: int) -> str:
    """own: the first page or the cover the file names. drawn: made by Bookhound. none: there is no picture yet."""
    made, front = ingest.cover_path(doc_id), settings().data_dir.expanduser() / "front" / f"{doc_id}-1.jpg"
    try:
        return "none" if not made.exists() else "own" if front.exists() and filecmp.cmp(made, front, shallow=False) else "drawn"
    except OSError:
        return "none"


def stats(user: str, storage: bool) -> dict:
    """The size of the library, for the documents this reader may open. Sizes on the disk are of the whole library, so only the owner gets them."""
    p = {"u": user}
    out = {
        "types": {r["t"]: r["n"] for r in db.rows(f"SELECT d.doc_type AS t, count(*)::int AS n FROM documents d WHERE {SEEN} GROUP BY 1", p)},
        "added": db.one(f"""SELECT {", ".join(f"(count(*) FILTER (WHERE d.ready_at > now() - interval '{n} days'))::int AS d{n}" for n in (7, 14, 30))},
            coalesce(sum(d.page_count), 0)::int AS pages FROM documents d WHERE d.stage = 'ready' AND {SEEN}""", p),
        "days": db.rows(f"""SELECT to_char(g.day, 'YYYY-MM-DD') AS day, count(d.id)::int AS n FROM generate_series(current_date - 29, current_date, interval '1 day') g(day)
            LEFT JOIN documents d ON d.stage = 'ready' AND d.ready_at >= g.day AND d.ready_at < g.day + interval '1 day' AND {SEEN} GROUP BY 1 ORDER BY 1""", p),
        **db.one(f"SELECT count(*)::int AS passages, count(c.embedding)::int AS vectors FROM chunks c JOIN documents d ON d.id = c.document_id WHERE {SEEN}", p),
    }
    if storage:
        folder = settings().data_dir.expanduser()
        out["storage"] = db.one("""SELECT coalesce(sum(file_size), 0)::float8 AS files, pg_database_size(current_database())::float8 AS database,
              (SELECT coalesce(sum(pg_column_size(embedding)), 0)::float8 FROM chunks)
              + (SELECT coalesce(sum(pg_relation_size(i.indexrelid)), 0)::float8 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_am a ON a.oid = c.relam WHERE a.amname = 'hnsw') AS vectors
            FROM documents""") | {"pictures": sum(f.stat().st_size for d in ("covers", "front") for f in (folder / d).glob("*.jpg"))}
    return out


def books(user: str, state: str = "", q: str = "", offset: int = 0) -> dict:
    """The books this reader may open, the ones in work first and then the last changed."""
    p = {"u": user, "q": "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", "offset": offset, "page": PAGE}
    where = f"{SEEN} AND d.title ILIKE %(q)s" + (f" AND {STATES[state]}" if state in STATES else "")
    found = db.rows(f"""SELECT d.id, d.title, d.doc_type, d.file_ext, d.collection, d.stage, d.failed_stage, d.error, d.page_count AS pages, d.extractor, d.faults, d.updated_at AS at, d.ready_at,
          coalesce({WORKING}, false) AS working, k.ai_enabled AS ai, d.front_embedding IS NOT NULL AS book_vector,
          (SELECT count(*) FROM chunks c WHERE c.document_id = d.id)::int AS passages,
          (SELECT count(*) FROM chunks c WHERE c.document_id = d.id AND c.embedding IS NOT NULL)::int AS vectors,
          array_remove(ARRAY[{", ".join(f"CASE WHEN NOT ({test}) THEN '{name}' END" for name, test in METADATA.items())}], NULL) AS missing
        FROM documents d JOIN collections k ON k.name = d.collection WHERE {where}
        ORDER BY coalesce({WORKING}, false) DESC, d.updated_at DESC, d.id DESC LIMIT %(page)s OFFSET %(offset)s""", p)
    for b in found:
        b["cover"] = cover(b["id"])
    counts = db.one(f"SELECT count(*)::int AS all, {', '.join(f'(count(*) FILTER (WHERE {test}))::int AS {name}' for name, test in STATES.items())} FROM documents d WHERE {SEEN} AND d.title ILIKE %(q)s", p)
    step = get_state("step", {})
    return {"books": found, "counts": counts, "page": PAGE, "metadata": list(METADATA), "step": step if any(b["working"] and b["id"] == step.get("document") for b in found) else None}
