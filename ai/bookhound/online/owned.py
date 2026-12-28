"""Is a book already in this reader's library? The comparison runs under the reader's own permissions, in the same SQL rule
as every other query. A book the reader may not see is never a match, so nothing about it is shown: not its title,
not a count, not that it exists.

Three answers: owned (same ISBN, or same title and author and the same or no year), older_edition (the library has an
earlier edition, which is worth saying), and other_edition (a different printing). Nothing is hidden, and nothing is cached,
because the answer depends on who asks.
"""
from .. import db
from ..retrieval.search import Scope
from .isbn import forms
from .model import Book
from .text import main_title, norm, same_title, surnames

RANK = {"owned": 3, "older_edition": 2, "other_edition": 1}
ROW_LIMIT = 2000


def mark(books: list[Book], user: str) -> list[dict]:
    """One entry per book, in order: the state and the matching document, or nothing."""
    wanted = [b for b in books if b.kind == "book"]
    if not wanted:
        return [_none() for _ in books]
    where, params = Scope(user).where()
    isbns = sorted({f for b in wanted for i in b.isbns for f in forms(i)}) or ["-"]
    words = sorted({max(norm(main_title(b.title)).split() or [""], key=len) for b in wanted} - {""}) or ["-no-word-"]
    rows = db.rows(f"""SELECT d.id, d.title, d.authors, d.year, regexp_replace(coalesce(d.identifiers->>'isbn', ''), '[^0-9Xx]', '', 'g') AS isbn
                       FROM documents d WHERE {where} AND (regexp_replace(coalesce(d.identifiers->>'isbn', ''), '[^0-9Xx]', '', 'g') = ANY(%(isbns)s::text[])
                       OR lower(d.title) LIKE ANY(%(pats)s::text[])) LIMIT {ROW_LIMIT}""",
                   params | {"isbns": isbns, "pats": [f"%{w}%" for w in words]})
    out = []
    for b in books:
        best = None
        for r in (rows if b.kind == "book" else []):
            state = _state(b, r)
            if state and (best is None or RANK[state] > RANK[best[0]]):
                best = (state, r)
        out.append({"state": best[0], "document": {"id": best[1]["id"], "title": best[1]["title"], "year": best[1]["year"]}} if best else _none())
    return out


def _none() -> dict:
    return {"state": "", "document": None}


def _state(b: Book, r: dict) -> str:
    b_isbns = {f for i in b.isbns for f in forms(i)}
    r_isbns = forms(r["isbn"]) if r["isbn"] else set()
    if b_isbns & r_isbns:
        return "owned"
    if not same_title(b.title, r["title"]):
        return ""
    if b.authors and r["authors"] and not (surnames(b.authors) & surnames(r["authors"])):
        return ""
    if r["year"] and b.year and r["year"] < b.year:
        return "older_edition"
    if (b_isbns and r_isbns) or (r["year"] and b.year and r["year"] > b.year):
        return "other_edition"
    return "owned"
