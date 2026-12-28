"""What the connector may read. Every query uses Scope.where() with for_ai on, the same permission rule as the app and
the agent. A collection that opted out of AI is therefore invisible here, its details included, and so is a
collection that the connector's reader may not open.
"""
import json
import re

from .. import db
from ..config import EMBED_DIMS, settings
from ..retrieval.search import Scope

# The one query this module adds. Single-document details are not in search.py, which the owner keeps under review.
DETAIL_COLUMNS = "d.id, d.title, d.authors, d.year, d.doc_type, d.topics, d.page_count, d.summary, d.outline"
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def scope() -> Scope:
    """The reader the connector acts as. The owner sets MCP_USER, and nobody else can change who that is."""
    return Scope(settings().mcp_user, for_ai=True)


def document(document_id: int, s: Scope) -> dict | None:
    """One document the scope may see, or None. Missing and hidden look the same, so a number can not be probed."""
    where, params = s.where()
    row = db.one(f"SELECT {DETAIL_COLUMNS} FROM documents d WHERE d.id = %(doc)s AND {where}", params | {"doc": document_id})
    if row:
        row["outline"] = row["outline"] if isinstance(row["outline"], list) else json.loads(row["outline"] or "[]")
    return row


def check_index() -> None:
    """The index must exist and match the configured embedding model. Reads only, so it runs under read-only sessions,
    where the ordinary start-up check would try to write."""
    p = db.one("SELECT model, dims FROM embedding_profile")
    s = settings()
    if not p or (p["model"], p["dims"]) != (s.embed_name, EMBED_DIMS):
        raise RuntimeError("The library index is missing, or was built with another embedding model. "
                           "Start the main services once so that the index is ready, then start the connector again.")


def clean(text: object) -> str:
    """Text as the library holds it, without control characters that could hide or fake a line break."""
    return _CONTROL.sub("", str(text or "")).replace("\r\n", "\n").replace("\r", "\n")


def clip(text: object, limit: int) -> tuple[str, bool]:
    """The first `limit` characters, and whether anything was left out."""
    value = clean(text)
    return (value[:limit], True) if len(value) > limit else (value, False)
