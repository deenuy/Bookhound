"""Open Library. No key. The main source for books and covers.

Its terms ask for an identifying User-Agent, for caching, and for no bulk download, so calls are spaced and answers are cached.
"""
import re
from urllib.parse import urlencode

from .. import safe_http
from ..errors import BadResponse
from ..isbn import isbn13
from ..limits import pace
from ..model import Book
from ..query import Query
from ..text import person

ID = "openlibrary"
NAME = "Open Library"
INTERVAL = 0.35  # seconds between calls. The identified limit is three a second
HOSTS = {"openlibrary.org"}
FIELDS = "key,title,subtitle,author_name,first_publish_year,isbn,publisher,number_of_pages_median,cover_i,language,readinglog_count"
WORK = re.compile(r"/works/OL\d+W")
TIMEOUT = 8.0


def configured() -> tuple[bool, str]:
    return True, ""


def search(query: Query, limit: int) -> list[Book]:
    params: dict = {"limit": limit, "fields": FIELDS}
    if query.isbn:
        params["isbn"] = query.isbn
    elif query.title or query.author:
        params |= {k: v for k, v in (("title", query.title), ("author", query.author)) if v}
        if not query.title:
            params["sort"] = "readinglog"  # the books of an author that most people read
    else:
        params["q"] = query.text
    pace(ID, INTERVAL)
    data = safe_http.get_json("https://openlibrary.org/search.json?" + urlencode(params), hosts=HOSTS, timeout=TIMEOUT)
    docs = data.get("docs") if isinstance(data, dict) else None
    if not isinstance(docs, list):
        raise BadResponse()
    return [_book(d) for d in docs[:limit] if isinstance(d, dict) and d.get("title")]


def _book(d: dict) -> Book:
    title = str(d.get("title") or "")
    if d.get("subtitle"):
        title = f"{title}: {d['subtitle']}"
    key = str(d.get("key") or "")
    cover = d.get("cover_i")
    return Book(
        title=title,
        authors=list(dict.fromkeys(person(str(a)) for a in _list(d.get("author_name")))),
        year=_int(d.get("first_publish_year")),
        publisher=str((_list(d.get("publisher")) or [""])[0]),
        isbns=sorted({i for raw in _list(d.get("isbn"))[:40] for i in [isbn13(str(raw))] if i}),
        pages=_int(d.get("number_of_pages_median")),
        readers=_int(d.get("readinglog_count")) or 0,
        language=str((_list(d.get("language")) or [""])[0])[:8],
        link=f"https://openlibrary.org{key}" if WORK.fullmatch(key) else "",
        # ?default=false makes a missing cover a 404, not a blank picture
        cover_url=f"https://covers.openlibrary.org/b/id/{int(cover)}-L.jpg?default=false" if isinstance(cover, int) else "",
        source=ID,
        source_name=NAME,
    )


def _list(x) -> list:
    return x if isinstance(x, list) else []


def _int(x) -> int | None:
    return int(x) if isinstance(x, int) and x > 0 else None
