"""Covers. The server fetches each one from an allowed host, checks it is a real raster image, and redraws it. A book without
one gets a drawn cover. Both lie in a temporary folder that belongs to one open list of results, and go when it is closed.
The browser asks for a folder and a number, so it never names an address and never loads a cover from the internet.

SVG is refused: it is a document that can run script. Re-encoding also drops any data hidden after the picture.
"""
import concurrent.futures as cf
import io
import zlib

from PIL import Image

from .. import log
from ..ingestion import covers as drawn
from . import safe_http, store
from .errors import BadResponse, OnlineError
from .model import Book

_log = log.get()

# Open Library redirects its covers to archive.org, which redirects to one of its own servers, so the family is listed
HOSTS = {"covers.openlibrary.org", "archive.org", ".archive.org"}
TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
FORMATS = {"JPEG", "PNG", "GIF", "WEBP"}
MAX_BYTES = 2_000_000
MAX_PIXELS = 25_000_000
TIMEOUT = 5.0


def _redraw(data: bytes) -> bytes:
    """Decodes, checks the format and the size, and encodes a JPEG no larger than 400 by 600 pixels."""
    with Image.open(io.BytesIO(data)) as img:
        if img.format not in FORMATS or img.width * img.height > MAX_PIXELS:
            raise ValueError("format or size")
        if img.width > img.height * 1.1:
            raise ValueError("wider than a book")  # a logo, which the Internet Archive sends for a book without a cover
        img.draft("RGB", (400, 600))
        img = img.convert("RGB")
        img.thumbnail((400, 600))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=85, optimize=True)
        return out.getvalue()


def fetch(url: str, source: str) -> bytes | None:
    """The cover, redrawn, or nothing when it was refused. Never raises."""
    if not url:
        return None
    try:
        _, _, data = safe_http.call("GET", url, hosts=HOSTS, accept=TYPES, max_bytes=MAX_BYTES, timeout=TIMEOUT)
        return _redraw(data)
    except BadResponse:
        _log.info("online.cover", source=source, outcome="bad_type", count=0)
    except OnlineError as e:
        _log.info("online.cover", source=source, outcome=e.code, count=0)
    except (OSError, ValueError, Image.DecompressionBombError):
        _log.info("online.cover", source=source, outcome="bad_type", count=0)
    return None


def draw(title: str, authors: list[str], year: int | None) -> bytes | None:
    """The same drawing as for a paper in the library. The title chooses the colour, so a book looks the same each time.
    Nothing when the letters are not in the font: the page then writes the title on a plain card."""
    if not drawn._can_write(title):
        return None
    colours = [name for name in drawn.FAMILIES if name != "grey"]
    return drawn.draw(title, "book", authors, year, [], colours[zlib.crc32(title.lower().encode()) % len(colours)])


def show(books: list[Book], pool, budget: float) -> tuple[str, list[bool]]:
    """Puts one cover for each book in a new temporary folder: the real one, or a drawn one when there is none in time.
    Returns the folder's name and, for each book, whether it has one."""
    found = {i: pool.submit(fetch, b.cover_url, b.source) for i, b in enumerate(books) if b.cover_url}
    cf.wait(found.values(), timeout=budget)
    folder, there = store.open_covers(), []
    for i, b in enumerate(books):
        own = found[i].result() if i in found and found[i].done() and not found[i].exception() else None
        data = own or draw(b.title, b.authors, b.year)
        if data:
            store.put_cover(folder, i, data, own is not None)
        there.append(data is not None)
    return folder, there
