"""Rotation and reading of the log files that launchd writes to ~/Library/Logs/bookhound.

launchd keeps each file open, so renaming a log would leave the service writing to the old name. Instead the file is
copied to `.1` and cut back to zero. launchd opens its files in append mode, so the next line starts at the new zero
(checked on macOS). A line written during the copy is kept by copying the tail as well. Lines written in the instant
between that copy and the cut are the one known gap, and they are small in number.
"""
import json
import shutil
from collections.abc import Iterable, Iterator
from pathlib import Path

LOG_DIR = Path.home() / "Library" / "Logs" / "bookhound"
MAX_BYTES = 10 * 2**20
KEEP = 5
LEVELS = ["debug", "info", "warning", "error"]


def rotate(folder: Path, max_bytes: int = MAX_BYTES, keep: int = KEEP) -> list[str]:
    """Cuts back every log in the folder that is over the limit. Returns the names that were rotated."""
    done = []
    for f in sorted(folder.glob("*.log")):
        size = f.stat().st_size
        if size <= max_bytes:
            continue
        oldest = f.with_name(f"{f.name}.{keep}")
        oldest.unlink(missing_ok=True)
        for n in range(keep - 1, 0, -1):  # .1 becomes .2, and so on
            older = f.with_name(f"{f.name}.{n}")
            if older.exists():
                older.replace(f.with_name(f"{f.name}.{n + 1}"))
        kept = f.with_name(f"{f.name}.1")
        with f.open("rb") as src, kept.open("wb") as dst:
            _copy(src, dst, size)
            _copy(src, dst, None)  # lines written while the first copy ran
        with f.open("r+b") as fh:
            fh.truncate(0)
        done.append(f.name)
    return done


def _copy(src, dst, upto: int | None) -> None:
    """Copies up to a size, or to the end when none is given."""
    left = upto
    while left is None or left > 0:
        chunk = src.read(1 << 20 if left is None else min(left, 1 << 20))
        if not chunk:
            return
        dst.write(chunk)
        if left is not None:
            left -= len(chunk)


def records(paths: Iterable[Path]) -> Iterator[dict]:
    """Every JSON line in the files. Lines that are not JSON, such as Ollama's own, are skipped."""
    for p in paths:
        with p.open(errors="replace") as fh:
            for line in fh:
                start = line.find("{")
                if start < 0:
                    continue
                try:
                    yield json.loads(line[start:])
                except json.JSONDecodeError:
                    continue


def matching(items: Iterable[dict], request: str | None = None, document: int | None = None, run: str | None = None,
             level: str | None = None) -> list[dict]:
    """Keeps the lines for one request, one document or one agent run, at or above a level, in time order."""
    rank = LEVELS.index(level) if level in LEVELS else 0
    keep = []
    for r in items:
        if request and r.get("request_id") != request:
            continue
        if document is not None and r.get("document_id") != document:
            continue
        if run and r.get("run_id") != run:
            continue
        if r.get("level") in LEVELS and LEVELS.index(r["level"]) < rank:
            continue
        keep.append(r)
    return sorted(keep, key=lambda r: r.get("ts", ""))


def render(r: dict) -> str:
    """One line for a person: time, level, event, the fields, then the error and its code locations."""
    skip = {"ts", "level", "event", "service", "version", "err"}
    fields = " ".join(f"{k}={v}" for k, v in r.items() if k not in skip)
    head = f"{r.get('ts', '')[11:23]} {r.get('level', '?').upper():<7} {r.get('service', '?'):<6} {r.get('event', '')}"
    err = r.get("err") or {}
    tail = f"\n    {err.get('type')}: {err.get('message')}" if err else ""
    if err.get("stack"):
        tail += "\n" + "\n".join("    " + line for line in err["stack"].splitlines()[-12:])
    return f"{head} {fields}{tail}".rstrip()
