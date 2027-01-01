"""The folders a library is built from, and what the worker is doing with them. The Add page is a view of this file."""
import time
from pathlib import Path

from psycopg.types.json import Jsonb

from .. import db, errors, evaluate, lifecycle, log, outbox, record
from ..config import settings
from ..llm import models
from . import ingest

RESCAN_MINUTES = 10
_log = log.get()


class FolderError(ValueError):
    """A message meant for the person adding the folder."""


def get_state(key: str, default=None):
    r = db.one("SELECT value FROM app_state WHERE key=%s", (key,))
    return r["value"] if r else default


def set_state(key: str, value) -> None:
    db.rows("INSERT INTO app_state VALUES (%s,%s) ON CONFLICT (key) DO UPDATE SET value=excluded.value", (key, Jsonb(value)))


def add_folder(path: str, label: str | None = None) -> dict:
    p = Path(path).expanduser()
    if not p.is_absolute():
        raise FolderError("Use the full path of the folder")
    p = p.resolve()
    if not p.is_dir():
        raise FolderError("There is no folder at that path")
    if p in (Path("/"), Path.home(), *Path.home().parents) or (settings().data_dir.expanduser().resolve() in (p, *p.parents) and label is None):
        raise FolderError("Choose the folder that holds your documents, not your whole computer")
    try:
        next(p.iterdir(), None)
    except PermissionError as e:
        raise FolderError("Your computer does not allow Bookhound to read that folder. Allow it in the privacy settings, then add it again") from e
    db.rows("INSERT INTO folders (path, label) VALUES (%s,%s) ON CONFLICT (path) DO UPDATE SET status='waiting', scanned_at=NULL",
            (str(p), p.name if label is None else label))
    return db.one("SELECT * FROM folders WHERE path=%s", (str(p),))


def remove_folder(path: str) -> int:
    """Forgets a folder and its documents, with their notes. Files on disk are not touched."""
    db.rows("DELETE FROM folders WHERE path=%s", (path,))
    db.rows("DELETE FROM app_state WHERE key=%s", (f"skipped:{path}",))
    rest = [r["path"].rstrip("/") + "/" for r in db.rows("SELECT path FROM folders")]
    gone = db.rows("""DELETE FROM documents WHERE starts_with(path, %s)
                      AND NOT EXISTS (SELECT 1 FROM unnest(%s::text[]) f WHERE starts_with(path, f)) RETURNING id""", (path.rstrip("/") + "/", rest))
    return len(gone)


def seed_from_settings() -> None:
    """LIBRARY_DIR is added once. If someone removes it in the app, it stays removed."""
    lib = settings().library_dir
    if lib and get_state("seeded") != lib and Path(lib).expanduser().is_dir():
        add_folder(lib, label="")
        set_state("seeded", lib)


def browse(path: str = "") -> dict:
    """Subfolders of one folder, for choosing a folder on the server from a browser. Limited to home and attached drives."""
    home = Path.home().resolve()
    p = Path(path).expanduser().resolve() if path else home
    if not any(p == r or r in p.parents for r in (home, Path("/Volumes"), Path("/media"), Path("/mnt"))):
        p = home
    try:
        found = sorted((c.name for c in p.iterdir() if c.is_dir() and not c.name.startswith(".") and c.suffix not in ingest.SKIP_SUFFIXES), key=str.lower)
    except OSError as e:
        raise FolderError("That folder can not be opened") from e
    return {"path": str(p), "parent": str(p.parent) if p != home else None, "folders": found[:500]}


def scan_due_folder() -> bool:
    """Scans one folder that is new or has not been looked at for a while. Returns whether there was one."""
    f = db.one("SELECT * FROM folders WHERE scanned_at IS NULL OR scanned_at < now() - make_interval(mins => %s) ORDER BY scanned_at NULLS FIRST LIMIT 1", (RESCAN_MINUTES,))
    if not f:
        return False
    root = Path(f["path"])
    if not root.is_dir():  # an unplugged drive is not a deleted library
        db.rows("UPDATE folders SET status='missing', scanned_at=now() WHERE path=%s", (f["path"],))
        return True
    db.rows("UPDATE folders SET status='scanning', files=0 WHERE path=%s", (f["path"],))
    def seen(n): db.rows("UPDATE folders SET files=%s WHERE path=%s", (n, f["path"]))
    found = ingest.add_documents(root, f["label"], seen)
    set_state(f"skipped:{f['path']}", found["skipped"] | ({"unreadable": found["unreadable"]} if found["unreadable"] else {}))
    db.rows("UPDATE folders SET status='watching', scanned_at=now() WHERE path=%s", (f["path"],))
    return True


ESTIMATE_EVERY = 600  # seconds


def estimate() -> None:
    """Keeps the hours that are left for the Add page. It looks into the files that wait, which is too slow for a page that asks every few seconds."""
    from . import forecast
    if time.time() - get_state("hours_left", {"at": 0})["at"] < ESTIMATE_EVERY:
        return
    set_state("hours_left", {"at": time.time(), "hours": forecast.forecast()["hours left, about"]["in all"]})


def watch(stop=lambda: False) -> None:
    """The background worker. It looks for new files between documents, so a folder added during a long run shows up at once.
    A database that is restarting is waited for, with a pause that grows to a minute, rather than ending the process."""
    seed_from_settings()
    record.start()
    last, failures = None, 0
    def report(doing):
        nonlocal last
        set_state("worker", {"at": time.time(), "doing": doing})
        last = doing
    while not stop():
        try:
            outbox.send()
            record.tend()
            if scan_due_folder():
                continue
            if get_state("paused", False):
                report("paused")
                lifecycle.pause(2)
            elif db.one("SELECT 1 AS x FROM documents WHERE stage IN ('added','identified','extracted') LIMIT 1"):
                state = models.status()
                if not state["ready"]:  # waiting costs nothing, failing would use up every document's attempts
                    report("waiting for models")
                    lifecycle.pause(4)
                    continue
                report("processing")
                estimate()
                if not ingest.process_documents(limit=1, background=True):
                    lifecycle.pause(3)
            else:
                if last != "idle":
                    ingest.build_index_if_needed()
                report("idle")
                if not evaluate.next_one():  # finished answers are read when no book waits
                    lifecycle.pause(3)
            if failures:
                _log.info("worker.recovered", attempt=failures)
                failures = 0
        except Exception as e:  # one bad pass must not stop the worker: the next one tries again
            failures += 1
            delay = min(60, 2 ** failures)
            (_log.error if failures == 1 else _log.warning)("worker.loop_failed", exc=e, code=errors.classify(e).code, attempt=failures, delay=delay)
            lifecycle.pause(delay)


def progress(user: str) -> dict:
    """Everything the Add page shows. Counts cover the whole library, names only what this person may see."""
    counts = {r["stage"]: r["n"] for r in db.rows("SELECT stage, count(*)::int AS n FROM documents GROUP BY 1")}
    seen = "(SELECT name FROM collections WHERE members='{}' OR %(u)s = ANY(members))"
    # Shown only when every length is known. Scanned pages come last and take far longer, so the speed of the last few books says little.
    known = get_state("hours_left", {"at": 0, "hours": 0})
    eta = known["hours"] * 3600 if not counts.get("added") and time.time() - known["at"] < 6 * ESTIMATE_EVERY else None
    worker = get_state("worker", {"at": 0, "doing": "stopped"})
    active = db.rows(f"SELECT id, title, stage, page_count FROM documents WHERE lease_until > now() AND error IS NULL AND collection IN {seen} LIMIT 3", {"u": user})
    scanning = db.one("SELECT 1 AS x FROM folders WHERE status='scanning'")
    return {
        "counts": counts, "total": sum(counts.values()), "waiting": sum(counts.get(s, 0) for s in ("added", "identified", "extracted")),
        "eta_seconds": round(eta) if eta else None, "active": active, "paused": get_state("paused", False), "making_room": ingest.make_room(),
        "worker": worker["doing"] if active or scanning or time.time() - worker["at"] < 30 else "stopped",
        "folders": db.rows("""SELECT path, label, status, files, scanned_at, coalesce((SELECT value FROM app_state WHERE key = 'skipped:' || path), '{}') AS skipped
                              FROM folders ORDER BY created_at"""),
        "recent": db.rows(f"SELECT id, title, doc_type, page_count FROM documents WHERE stage='ready' AND collection IN {seen} ORDER BY updated_at DESC LIMIT 5", {"u": user}),
        "problems": db.rows(f"SELECT error, count(*)::int AS n, (array_agg(title))[1:3] AS titles FROM documents WHERE stage='failed' AND collection IN {seen} GROUP BY 1 ORDER BY 2 DESC LIMIT 10", {"u": user}),
        # Ready, and the check at the end found something missing
        "incomplete": db.rows(f"SELECT id, title, faults FROM documents WHERE stage='ready' AND faults <> '{{}}' AND collection IN {seen} ORDER BY updated_at DESC LIMIT 20", {"u": user}),
    }


def upload_folder() -> Path:
    """Files dropped into a browser are copied here. They have no path that the server could watch."""
    return settings().data_dir.expanduser().resolve() / "added"


def uploads_arrived() -> None:
    upload_folder().mkdir(parents=True, exist_ok=True)
    add_folder(str(upload_folder()), label="Added files")

