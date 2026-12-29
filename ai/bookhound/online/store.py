"""Files under DATA_DIR/online.

answers  what the sources said, kept a week
temp     the covers of the results that are on a screen now, one folder for each list. Removed when the list is closed,
         and after a few hours when a browser went away without a word
kept     the covers of books that a reader saved or opened, one file for each. Removed together with the book

Answers are the same for every reader, so they are cached by the source and the normalised words. The owner's
library is compared on every search and is never cached, so a cache can never reveal what a reader may not see.
The answers have a limit. The oldest files go first.
"""
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from ..config import settings
from .text import norm

ANSWER_TTL = 7 * 86400
MAX_ANSWER_FILES = 2000
COVERS_TTL = 6 * 3600  # a list that stays open longer than this shows titles, until it is opened again
KEY = re.compile(r"[0-9a-f]{32}")


def root() -> Path:
    path = settings().data_dir.expanduser() / "online"
    for sub in ("answers", "temp", "kept"):
        (path / sub).mkdir(parents=True, exist_ok=True)
    return path


def answer_key(source: str, words: str, limit: int) -> str:
    return hashlib.sha256(f"{source}|{norm(words)}|{limit}".encode()).hexdigest()


def get_answer(source: str, words: str, limit: int) -> list[dict] | None:
    f = root() / "answers" / (answer_key(source, words, limit) + ".json")
    try:
        if time.time() - f.stat().st_mtime > ANSWER_TTL:
            return None
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return None


def put_answer(source: str, words: str, limit: int, items: list[dict]) -> None:
    folder = root() / "answers"
    tmp = folder / (answer_key(source, words, limit) + ".tmp")
    tmp.write_text(json.dumps(items))
    os.replace(tmp, tmp.with_suffix(".json"))
    _trim(folder, MAX_ANSWER_FILES)


def open_covers() -> str:
    """A new folder for one list of results. Folders that a closed browser left behind go first."""
    sweep()
    folder = uuid.uuid4().hex
    (root() / "temp" / folder).mkdir()
    return folder


def cover_path(folder: str, n: int, own: bool = True) -> Path | None:
    """Only a name made of hex digits is a folder. Nothing from a request is ever a path."""
    return root() / "temp" / folder / f"{int(n)}{'' if own else '-drawn'}.jpg" if KEY.fullmatch(folder or "") else None


def get_cover(folder: str, n: int) -> bytes | None:
    return next((p.read_bytes() for p in (cover_path(folder, n), cover_path(folder, n, own=False)) if p and p.is_file()), None)


def put_cover(folder: str, n: int, data: bytes, own: bool) -> None:
    path = cover_path(folder, n, own)
    if path and path.parent.is_dir():  # closed in the meantime
        path.write_bytes(data)


def close_covers(folder: str) -> None:
    if KEY.fullmatch(folder or ""):
        shutil.rmtree(root() / "temp" / folder, ignore_errors=True)


def sweep(older_than: float = COVERS_TTL) -> None:
    """At the start of the service with 0, because no list survives it. `covers` is where versions before 0.9 kept every cover."""
    now = time.time()
    for f in (root() / "temp").iterdir():
        try:
            if now - f.stat().st_mtime >= older_than:
                shutil.rmtree(f, ignore_errors=True)
        except OSError:
            continue
    shutil.rmtree(root() / "covers", ignore_errors=True)


def kept_path(book: int) -> Path:
    return root() / "kept" / f"{int(book)}.jpg"


def keep_cover(book: int, folder: str, n: int) -> None:
    """Only a real one. A drawn cover can be drawn again at any time, so it stays temporary."""
    path = cover_path(folder, n)
    if path and path.is_file() and not kept_path(book).exists():
        shutil.copyfile(path, kept_path(book))


def _trim(folder: Path, max_files: int) -> None:
    files = sorted((f for f in folder.iterdir() if f.is_file()), key=lambda f: f.stat().st_mtime)
    for old in files[:max(len(files) - max_files, 0)]:
        old.unlink(missing_ok=True)
