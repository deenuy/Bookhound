"""Postgres access. Plain SQL on purpose: the retrieval queries are the interesting part of this system."""
from functools import lru_cache
from pathlib import Path

from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import EMBED_DIMS, settings

HERE = Path(__file__).resolve()
SCHEMA = next(p for p in (HERE.with_name("schema.sql"), HERE.parents[2] / "db" / "schema.sql") if p.exists())  # installed, then repository


_read_only = False


@lru_cache
def pool() -> ConnectionPool:
    # Each connection is tested before use. A server that runs all day outlives restarts of the shared Postgres.
    kwargs = {"row_factory": dict_row}
    if _read_only:
        kwargs["options"] = "-c default_transaction_read_only=on"  # Postgres refuses every write on these connections
    return ConnectionPool(settings().database_url, min_size=1, max_size=8, open=True,
                          kwargs=kwargs, configure=register_vector, check=ConnectionPool.check_connection)


def read_only(on: bool = True) -> None:
    """Every connection opened from now on refuses writes at the database itself. The MCP connector turns this on,
    so that no query can change the library, whatever the code asks. The pool is replaced, so the change applies at once."""
    global _read_only
    if pool.cache_info().currsize:
        pool().close()
    pool.cache_clear()
    _read_only = on


def rows(sql: str, params=None) -> list[dict]:
    with pool().connection() as c:
        cur = c.execute(sql, params)
        return cur.fetchall() if cur.description else []


def one(sql: str, params=None) -> dict | None:
    r = rows(sql, params)
    return r[0] if r else None


def migrate() -> None:
    import psycopg
    with psycopg.connect(settings().database_url, connect_timeout=10) as c:  # a Postgres that is down fails the start, rather than hanging it
        c.execute("SELECT pg_advisory_xact_lock(7331)")  # the server and the worker start together
        c.execute(SCHEMA.read_text())


def check_embedding_profile(replace: bool = False) -> None:
    """Refuse to run when the configured embedding model differs from the one that built the index."""
    s = settings()
    if replace:
        rows("DELETE FROM embedding_profile")
    rows("INSERT INTO embedding_profile (model, dims) VALUES (%s, %s) ON CONFLICT DO NOTHING", (s.embed_name, EMBED_DIMS))
    p = one("SELECT model, dims FROM embedding_profile")
    if (p["model"], p["dims"]) != (s.embed_name, EMBED_DIMS):
        raise RuntimeError(
            f"The index was built with {p['model']} at {p['dims']} dimensions but the configuration says "
            f"{s.embed_name} at {EMBED_DIMS}. Run `bookhound regenerate-embeddings` or restore the old setting.")
