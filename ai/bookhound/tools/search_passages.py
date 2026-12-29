"""Passages by words and meaning. The default tool."""
from dataclasses import asdict, replace

from ..config import DOC_TYPES
from ..retrieval import search
from ..retrieval.search import Scope
from .base import Call, Tool


def run(c: Call, s: Scope):
    s = replace(s, document_id=s.document_id or c.document_id, doc_type=c.doc_type if c.doc_type in DOC_TYPES else s.doc_type)
    # A few chosen books may fill the list. Elsewhere one long book must not.
    hits = search.search_passages(c.query, s, k=6, per_document=max(3, 6 // len(s.documents)) if s.documents else 3)
    return [asdict(p) for p in hits], f"{len(hits)} passages"


TOOL = Tool("search_passages", "find passages by words and meaning. The default. Use several calls for several aspects", run)
