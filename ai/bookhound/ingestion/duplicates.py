"""Sets extra copies aside, when DUPLICATES_DIR says where. Files are moved, never deleted, and every move is written down.

Two files are the same book when their bytes are equal, or when title, format, page count and the opening pages all match.
A PDF and an EPUB of one book both stay, and so do two versions with different page counts.
"""
import csv
import shutil
from datetime import datetime
from pathlib import Path

from .. import db, log
from ..config import settings
from . import ocr

_log = log.get()
SAME_WORDS = 0.95   # a buyer's name on each page may differ
ENOUGH_WORDS = 300  # fewer words than this prove nothing


def folder() -> Path | None:
    d = settings().duplicates_dir
    return Path(d).expanduser().resolve() if d else None


def set_aside(copy: Path, kept: str) -> Path | None:
    """Moves a copy. Only files next to the duplicates folder are touched, so a folder added from elsewhere stays as it is."""
    to = folder()
    if not to or not copy.is_relative_to(to.parent) or copy.is_relative_to(to) or copy.is_symlink() or not Path(kept).exists() or copy.samefile(kept):
        return None
    target = first = to / copy.relative_to(to.parent)
    n = 1
    while target.exists():
        n += 1
        target = first.with_name(f"{first.stem} [{n}]{first.suffix}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(copy, target)
    new = not (to / "moved.csv").exists()
    with (to / "moved.csv").open("a", newline="") as f:
        out = csv.writer(f)
        if new:
            out.writerow(["when", "moved from", "moved to", "kept"])
        out.writerow([datetime.now().isoformat(timespec="seconds"), copy, target, kept])
    _log.info("duplicate.set_aside")  # which file is not logged: names can be private
    return target


def same_edition(doc_id: int, texts: list[str]) -> str | None:
    """The path of another file that holds the same edition in the same format, for the same readers."""
    text = " ".join(texts)
    if len(text.split()) < ENOUGH_WORDS:
        return None
    for o in db.rows("""SELECT o.path, (SELECT string_agg(p.text, ' ' ORDER BY p.page_no) FROM pages p WHERE p.document_id=o.id AND p.page_no <= %s) AS text
                        FROM documents d JOIN documents o ON o.id<>d.id AND lower(o.title)=lower(d.title) AND o.file_ext=d.file_ext AND o.page_count=d.page_count
                          JOIN collections a ON a.name=d.collection JOIN collections b ON b.name=o.collection AND b.members=a.members AND b.ai_enabled=a.ai_enabled
                        WHERE d.id=%s AND o.stage IN ('identified','extracted','ready') ORDER BY o.id""", (len(texts), doc_id)):
        if o["text"] and Path(o["path"]).exists() and ocr.agree(o["text"], text, SAME_WORDS):
            return o["path"]
    return None


def has_notes(doc_id: int) -> bool:
    """A book someone has worked with is never set aside."""
    return bool(db.one("""SELECT 1 AS x WHERE EXISTS (SELECT 1 FROM annotations WHERE document_id=%(d)s) OR EXISTS (SELECT 1 FROM notebook_documents WHERE document_id=%(d)s)
                          OR EXISTS (SELECT 1 FROM reading_marks WHERE document_id=%(d)s) OR EXISTS (SELECT 1 FROM tags WHERE document_id=%(d)s)
                          OR EXISTS (SELECT 1 FROM events WHERE document_id=%(d)s AND kind <> 'impression')""", {"d": doc_id}))


def check(doc_id: int, texts: list[str]) -> bool:
    """Sets a catalogued file aside when the library has the same edition already. Its row goes, because its file is no longer in the library."""
    if not folder() or has_notes(doc_id) or not (kept := same_edition(doc_id, texts)):
        return False
    if not set_aside(Path(db.one("SELECT path FROM documents WHERE id=%s", (doc_id,))["path"]), kept):
        return False
    kept_id = db.one("SELECT id FROM documents WHERE path=%s", (kept,))
    doc = db.one("SELECT sha256 FROM documents WHERE id=%s", (doc_id,))
    if kept_id:
        db.rows("SELECT upload_duplicate(%s, %s)", (doc["sha256"], kept_id["id"]))  # tells an upload it is already in the library
    db.rows("DELETE FROM documents WHERE id=%s", (doc_id,))
    data = settings().data_dir.expanduser()
    for made in [data / "covers" / f"{doc_id}.jpg", *(data / "front").glob(f"{doc_id}-*.jpg")]:
        made.unlink(missing_ok=True)
    return True


def check_catalogued() -> int:
    """The same check for files that were catalogued before DUPLICATES_DIR was set."""
    return sum(check(r["id"], r["texts"]) for r in db.rows("""SELECT d.id, array_agg(p.text ORDER BY p.page_no) AS texts FROM documents d JOIN pages p ON p.document_id=d.id AND p.page_no <= 10
                                                              WHERE d.stage='identified' AND d.lease_until IS NULL GROUP BY d.id ORDER BY d.id DESC"""))
