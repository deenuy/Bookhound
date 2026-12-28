"""Files under DATA_DIR/online: what sources answered (kept a week) and the covers the server fetched.

Answers are the same for every reader, so they are cached by the source and the normalised words. The owner's
library is compared on every search and is never cached, so a cache can never reveal what a reader may not see.
Both folders have a size limit. The oldest files go first.
"""
import hashlib
import json
import os
import re
import time
from pathlib import Path

from ..config import settings
from .text import norm

ANSWER_TTL = 7 * 86400
MAX_ANSWER_FILES = 2000
MAX_COVER_BYTES = 200 * 1024 * 1024
KEY = re.compile(r"[0-9a-f]{32}")


def root() -> Path:
    path = settings().data_dir.expanduser() / "online"
    for sub in ("answers", "covers"):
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


def cover_path(key: str) -> Path | None:
    """Only a key made of hex digits is a file name. Nothing from a request is ever a path."""
    if not KEY.fullmatch(key or ""):
        return None
    return root() / "covers" / (key + ".jpg")


def put_cover(key: str, data: bytes) -> None:
    path = cover_path(key)
    if path is None:
        return
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    _trim(path.parent, max_bytes=MAX_COVER_BYTES)


def _trim(folder: Path, max_files: int | None = None, max_bytes: int | None = None) -> None:
    files = sorted((f for f in folder.iterdir() if f.is_file()), key=lambda f: f.stat().st_mtime)
    total = sum(f.stat().st_size for f in files) if max_bytes else 0
    while files and ((max_files and len(files) > max_files) or (max_bytes and total > max_bytes)):
        old = files.pop(0)
        total -= old.stat().st_size if max_bytes else 0
        old.unlink(missing_ok=True)
