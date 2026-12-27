"""Whole documents by title, author or subject. It returns notes, not evidence."""
from ..retrieval import search
from ..retrieval.search import Scope
from .base import Call, Tool


def run(c: Call, s: Scope):
    docs = search.search_library(c.query, s, k=6)
    return [], "\n".join(f"document {d['id']}: {d['title']} ({d['doc_type']}, {d['page_count']} pages). {d['summary'] or ''}"[:300] for d in docs) or "No documents"


TOOL = Tool("search_library", "find documents by title, author or subject. Use when a specific work is named, or to pick which documents to search", run)
