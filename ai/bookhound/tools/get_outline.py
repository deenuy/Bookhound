"""The chapters of one document. It returns notes, not evidence."""
from dataclasses import replace

from .. import db
from ..retrieval.search import Scope
from .base import Call, Tool


def run(c: Call, s: Scope):
    where, params = replace(s, document_id=c.document_id or s.document_id).where()
    d = db.one(f"SELECT d.title, d.outline FROM documents d WHERE {where} LIMIT 1", params)
    return [], "\n".join(f"p{o['page']} {'  ' * o['level']}{o['title']}" for o in (d or {}).get("outline", [])[:80]) or "No outline"


TOOL = Tool("get_outline", "see the chapters of one document with page numbers", run)
