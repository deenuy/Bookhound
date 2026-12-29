"""The Internet Archive's search of book metadata. No key. Second source: strong on older and out-of-print titles.

Its fair-use rules ask for pauses between calls, so calls are spaced. Only items of the 'texts' media type are asked for.
"""
import re
from urllib.parse import urlencode

from .. import safe_http
from ..errors import BadResponse
from ..isbn import isbn13
from ..limits import pace
from ..model import Book
from ..query import Query, lucene_terms
from ..text import person

ID = "internet_archive"
NAME = "Internet Archive"
INTERVAL = 1.0
HOSTS = {"archive.org", "www.archive.org"}
IDENT = re.compile(r"[A-Za-z0-9._-]{1,120}")
FIELDS = ["identifier", "title", "creator", "year", "publisher", "isbn", "language"]
TIMEOUT = 8.0

# Scanned books of libraries. Without this, articles and leaflets that anyone uploaded come as books.
BOOKS = " AND mediatype:texts AND collection:(internetarchivebooks OR americana OR europeanlibraries OR toronto OR gutenberg)"


def configured() -> tuple[bool, str]:
    return True, ""


def _lucene(query: Query) -> str:
    if query.title or query.author:
        parts = [f"{field}:({lucene_terms(words)})" for field, words in (("title", query.title), ("creator", query.author)) if words]
        return " AND ".join(parts) + BOOKS
    return f"({lucene_terms(query.text)})" + BOOKS


def applies(query: Query) -> bool:
    """Measured: this search finds no book by ISBN, so ISBN lookups go to Open Library alone."""
    return not query.isbn


def search(query: Query, limit: int) -> list[Book]:
    params = [("q", _lucene(query)), ("rows", str(limit)), ("page", "1"), ("output", "json")] + [("fl[]", f) for f in FIELDS]
    pace(ID, INTERVAL)
    data = safe_http.get_json("https://archive.org/advancedsearch.php?" + urlencode(params), hosts=HOSTS, timeout=TIMEOUT)
    docs = (data.get("response") or {}).get("docs") if isinstance(data, dict) else None
    if not isinstance(docs, list):
        raise BadResponse()
    return [b for b in (_book(d) for d in docs[:limit] if isinstance(d, dict)) if b]


def _book(d: dict) -> Book | None:
    ident = str(d.get("identifier") or "")
    title = _one(d.get("title"))
    if not title or not IDENT.fullmatch(ident):
        return None
    return Book(
        title=title,
        authors=[person(str(a)) for a in _many(d.get("creator"))],
        year=_year(_one(d.get("year"))),
        publisher=_one(d.get("publisher")),
        isbns=sorted({i for raw in _many(d.get("isbn"))[:40] for i in [isbn13(str(raw))] if i}),
        language=_one(d.get("language"))[:8],
        link=f"https://archive.org/details/{ident}",
        cover_url=f"https://archive.org/services/img/{ident}",
        source=ID,
        source_name=NAME,
    )


def _many(x) -> list:
    return x if isinstance(x, list) else ([x] if x else [])


def _one(x) -> str:
    return str(_many(x)[0]) if _many(x) else ""


def _year(x: str) -> int | None:
    m = re.match(r"(1[5-9]|20)\d\d", x or "")
    return int(m.group(0)) if m else None
