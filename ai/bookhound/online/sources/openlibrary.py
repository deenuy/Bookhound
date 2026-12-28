"""Open Library. No key. The main source for books and covers.

Its terms ask for an identifying User-Agent, for caching, and for no bulk download, so calls are spaced and answers are
cached. Descriptions come from one work record each, for the first few results only, to keep the number of calls low.
"""
import re
from urllib.parse import urlencode

from .. import safe_http
from ..errors import BadResponse
from ..isbn import isbn13
from ..limits import pace
from ..model import Book
from ..query import Query

ID = "openlibrary"
NAME = "Open Library"
INTERVAL = 0.5  # seconds between calls. The identified limit is three a second
HOSTS = {"openlibrary.org"}
FIELDS = "key,title,subtitle,author_name,first_publish_year,isbn,publisher,number_of_pages_median,cover_i,language"
DESCRIBE = 3
WORK = re.compile(r"/works/OL\d+W")
TIMEOUT = 8.0


def configured() -> tuple[bool, str]:
    return True, ""


def search(query: Query, limit: int) -> list[Book]:
    params: dict = {"limit": limit, "fields": FIELDS}
    if query.isbn:
        params["isbn"] = query.isbn
    elif query.title:
        params["title"] = query.title
        if query.author:
            params["author"] = query.author
    else:
        params["q"] = query.text
    pace(ID, INTERVAL)
    data = safe_http.get_json("https://openlibrary.org/search.json?" + urlencode(params), hosts=HOSTS, timeout=TIMEOUT)
    docs = data.get("docs") if isinstance(data, dict) else None
    if not isinstance(docs, list):
        raise BadResponse()
    books = [_book(d) for d in docs[:limit] if isinstance(d, dict) and d.get("title")]
    for b in books[:DESCRIBE]:
        if not b.description and b.link:
            b.description = _description(b.link.removeprefix("https://openlibrary.org"))
    return books


def _book(d: dict) -> Book:
    title = str(d.get("title") or "")
    if d.get("subtitle"):
        title = f"{title}: {d['subtitle']}"
    key = str(d.get("key") or "")
    cover = d.get("cover_i")
    return Book(
        title=title,
        authors=[str(a) for a in _list(d.get("author_name"))],
        year=_int(d.get("first_publish_year")),
        publisher=str((_list(d.get("publisher")) or [""])[0]),
        isbns=sorted({i for raw in _list(d.get("isbn"))[:40] for i in [isbn13(str(raw))] if i}),
        pages=_int(d.get("number_of_pages_median")),
        language=str((_list(d.get("language")) or [""])[0])[:8],
        link=f"https://openlibrary.org{key}" if WORK.fullmatch(key) else "",
        # ?default=false makes a missing cover a 404, not a blank picture
        cover_url=f"https://covers.openlibrary.org/b/id/{int(cover)}-M.jpg?default=false" if isinstance(cover, int) else "",
        source=ID,
        source_name=NAME,
    )


def _description(work_path: str) -> str:
    if not WORK.fullmatch(work_path):
        return ""
    pace(ID, INTERVAL)
    try:
        data = safe_http.get_json(f"https://openlibrary.org{work_path}.json", hosts=HOSTS, timeout=TIMEOUT)
    except Exception:  # a missing description is never a reason to drop the book
        return ""
    text = data.get("description") if isinstance(data, dict) else ""
    return str(text.get("value", "") if isinstance(text, dict) else text or "")


def _list(x) -> list:
    return x if isinstance(x, list) else []


def _int(x) -> int | None:
    return int(x) if isinstance(x, int) and x > 0 else None
