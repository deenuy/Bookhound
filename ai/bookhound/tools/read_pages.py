"""Full pages of one document."""
from ..retrieval import search
from ..retrieval.search import Scope
from .base import Call, Tool


def run(c: Call, s: Scope):
    start = c.start_page or 1
    pages = search.read_pages(c.document_id or s.document_id or 0, start, c.end_page or start, s)
    return [p | {"id": None, "section": "", "text": p["text"][:3500]} for p in pages], f"{len(pages)} pages"


TOOL = Tool("read_pages", "read up to five full pages of one document. Use when a passage is cut off or needs its surroundings", run)
