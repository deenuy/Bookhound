"""Covers. The server fetches each one from an allowed host, checks it is a real raster image, and stores a copy it has
redrawn. The browser only ever asks for a key, so it never names an address and never loads a cover from the internet.

SVG is refused: it is a document that can run script. Re-encoding also drops any data hidden after the picture.
"""
import hashlib
import io
from collections.abc import Iterable

from PIL import Image

from .. import log
from . import safe_http, store
from .errors import BadResponse, OnlineError

_log = log.get()

# Open Library redirects its covers to archive.org, which redirects to one of its own servers, so the family is listed
HOSTS = {"covers.openlibrary.org", "archive.org", ".archive.org"}
TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
FORMATS = {"JPEG", "PNG", "GIF", "WEBP"}
MAX_BYTES = 2_000_000
MAX_PIXELS = 25_000_000
TIMEOUT = 5.0


def key_for(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:32]


def _redraw(data: bytes) -> bytes:
    """Decodes, checks the format and the size, and encodes a JPEG no larger than 400 by 600 pixels."""
    with Image.open(io.BytesIO(data)) as img:
        if img.format not in FORMATS or img.width * img.height > MAX_PIXELS:
            raise ValueError("format or size")
        img.draft("RGB", (400, 600))
        img = img.convert("RGB")
        img.thumbnail((400, 600))
        out = io.BytesIO()
        img.save(out, "JPEG", quality=85, optimize=True)
        return out.getvalue()


def fetch(url: str, source: str) -> str:
    """The key of the stored cover, or an empty string when it was refused. Never raises."""
    if not url:
        return ""
    key = key_for(url)
    if store.cover_path(key) and store.cover_path(key).exists():
        return key
    try:
        _, _, data = safe_http.call("GET", url, hosts=HOSTS, accept=TYPES, max_bytes=MAX_BYTES, timeout=TIMEOUT)
        store.put_cover(key, _redraw(data))
        return key
    except BadResponse:
        _log.info("online.cover", source=source, outcome="bad_type", count=0)
    except OnlineError as e:
        _log.info("online.cover", source=source, outcome=e.code, count=0)
    except (OSError, ValueError, Image.DecompressionBombError):
        _log.info("online.cover", source=source, outcome="bad_type", count=0)
    return ""


def fetch_many(urls: Iterable[tuple[str, str]], pool, budget: float) -> dict[str, str]:
    """Fetches several covers at once. Covers that are not ready within the budget are left out."""
    import concurrent.futures as cf
    futures = {pool.submit(fetch, url, source): url for url, source in urls}
    done, _ = cf.wait(futures, timeout=budget)
    return {futures[f]: f.result() for f in done if f.exception() is None and f.result()}
