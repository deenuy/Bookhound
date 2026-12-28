"""How far the library has got, what is being worked on, and when it will be done. It only reads.

The time left is worked out from three speeds measured on this computer: scanned pages, picture pages in ordinary books, and batches of
passages. Scans decide it, because a vision model takes many seconds a page, so the files that wait are opened to count them.
"""
import time
from pathlib import Path

import pypdfium2 as pdfium

from .. import db
from ..errors import AppError
from .extract import _page_text, _scans
from .folders import get_state
from .ingest import EMBED_BATCH
from .passages import READ_VERSION

SAMPLE = 12              # pages looked at in each file, spread over the whole book
STUCK = 20 * 60          # seconds without a sign of work
# Used until there is something to measure: seconds for a scanned page, a picture page and a batch, and passages per page
DEFAULT = {"scan": 16.0, "picture": 1.0, "batch": 3.5, "read": 0.5}
PER_PAGE = {".epub": 2.0, ".pdf": 1.5}


def _pictures(path: str) -> tuple[bool, int]:
    """(is it mostly a scan, how many pages are pictures), from a sample."""
    try:
        pdf = pdfium.PdfDocument(path)
        try:
            n = len(pdf)
            at = sorted({int(n * (i + 0.5) / SAMPLE) for i in range(SAMPLE)})
            found = len(_scans(pdf, {i: _page_text(pdf, i) for i in at}))
        finally:
            pdf.close()
    except (pdfium.PdfiumError, OSError):
        return False, 0
    return found > len(at) / 2, round(n * found / len(at))


def _speeds() -> dict:
    r = db.one("""SELECT avg(latency_ms) FILTER (WHERE purpose='ocr') / 1000.0 AS scan, avg(latency_ms) FILTER (WHERE purpose='embed' AND input_tokens > 4000) / 1000.0 AS batch
                  FROM (SELECT * FROM model_calls WHERE ok AND purpose IN ('ocr','embed') ORDER BY id DESC LIMIT 5000) m""")
    # The classical engine reads each scanned page as well
    return DEFAULT | ({"scan": float(r["scan"]) + DEFAULT["picture"]} if r["scan"] else {}) | ({"batch": float(r["batch"])} if r["batch"] else {})


def forecast() -> dict:
    """The whole report. Books are named by their number, never by title, so it can be shown to a model or pasted anywhere."""
    stages = {r["stage"]: r for r in db.rows("SELECT stage, count(*)::int AS n, coalesce(sum(page_count),0)::int AS pages FROM documents GROUP BY 1")}
    def books(*names): return sum(stages[s]["n"] for s in names if s in stages)
    def pages(*names): return sum(stages[s]["pages"] for s in names if s in stages)
    total, failed = books(*stages), books("failed")
    now = db.one("""SELECT d.id, d.stage, d.page_count AS pages, d.extractor, (SELECT count(*)::int FROM pages p WHERE p.document_id=d.id) AS saved,
                           (SELECT count(*)::int FROM chunks c WHERE c.document_id=d.id) AS passages, (SELECT count(c.embedding)::int FROM chunks c WHERE c.document_id=d.id) AS vectors
                    FROM documents d WHERE d.lease_until > now() AND d.error IS NULL AND d.stage NOT IN ('ready','failed') ORDER BY d.lease_until DESC LIMIT 1""")
    # A long scan keeps its lease 30 minutes ahead after every page, which is the only sign of work for hours
    quiet = db.one("""SELECT extract(epoch FROM now() - greatest((SELECT max(updated_at) FROM documents), (SELECT max(created_at) FROM model_calls WHERE purpose IN ('ocr','embed','identify')),
                             (SELECT max(lease_until) - interval '30 minutes' FROM documents WHERE lease_until > now())))::float AS s""")["s"]
    speed, waiting = _speeds(), db.rows("SELECT id, path, file_ext, page_count FROM documents WHERE stage='identified'")
    scans, scan_pages, picture_pages = [], 0, 0
    for d in waiting:
        if d["file_ext"] == ".pdf":
            mostly, n = _pictures(d["path"])
            if mostly:
                scans.append(d["id"])
                scan_pages += max(d["page_count"] - (now["saved"] if now and now["id"] == d["id"] else 0), 0)
            else:
                picture_pages += n
    known = {r["file_ext"]: r["per_page"] for r in db.rows("""SELECT d.file_ext, sum(c.n)::float / greatest(sum(d.page_count), 1) AS per_page FROM documents d
                JOIN (SELECT document_id, count(*) AS n FROM chunks GROUP BY 1) c ON c.document_id=d.id GROUP BY 1 HAVING count(*) >= 5""")}
    todo = db.one("SELECT count(*)::int AS n FROM chunks c JOIN documents d ON d.id=c.document_id JOIN collections k ON k.name=d.collection WHERE c.embedding IS NULL AND k.ai_enabled")["n"]
    todo += sum(d["page_count"] * known.get(d["file_ext"], PER_PAGE.get(d["file_ext"], 1.5)) for d in waiting)
    hours = {"scanned pages": scan_pages * speed["scan"] / 3600, "other pages": (picture_pages * speed["picture"] + len(waiting) * speed["read"]) / 3600, "vectors": todo / EMBED_BATCH * speed["batch"] / 3600}
    worker, paused = get_state("worker", {"at": 0, "doing": "stopped"}), bool(get_state("paused", False))
    left = books("added", "identified", "extracted")
    # Trying again helps after a time-out. A file without any text, or one that ends the reader, fails the same way every time
    again = db.one("SELECT count(*)::int AS n FROM documents WHERE stage='failed' AND error <> ALL(%s)", ([str(AppError(c)) for c in ("NO_TEXT", "READER_STOPPED")],))["n"]
    verdict, then = _verdict(left, failed, again, paused, worker, quiet, now is not None)
    return {
        "verdict": verdict, "next": then,
        "books": {"total": total, "identified": total - failed - books("added"), "read": books("extracted", "ready"), "ready": books("ready"), "waiting": left, "failed": failed},
        "percent of pages": {"read": _percent(pages("extracted", "ready"), pages(*stages)), "ready": _percent(pages("ready"), pages(*stages))},
        "working on": now and {"book": now["id"], "step": {"added": "identify", "identified": "read", "extracted": "make vectors"}[now["stage"]], "scan": now["id"] in scans,
                               "done": f"{now['vectors']} of {now['passages']} passages" if now["stage"] == "extracted" else f"{min(now['saved'], now['pages'])} of {now['pages']} pages"},
        "worker": "paused" if paused else worker["doing"], "minutes since the last sign of work": round((quiet or 0) / 60),
        "still to do": {"books that are scans": len(scans), "scanned pages": scan_pages, "passages without a vector, about": int(round(todo, -2)) if todo >= 100 else round(todo)},
        "hours left, about": {k: round(v, 1) for k, v in hours.items()} | {"in all": round(sum(hours.values()), 1)},
        "stored passages": _quality(),
        "failed": db.rows("SELECT id AS book, failed_stage AS step, left(error, 120) AS reason FROM documents WHERE stage='failed' ORDER BY id LIMIT 20"),
        "ready but incomplete": db.rows("SELECT id AS book, faults FROM documents WHERE stage='ready' AND faults <> '{}' ORDER BY id LIMIT 20"),
        "read by an older version": db.one("SELECT count(*)::int AS n FROM documents WHERE stage IN ('extracted','ready') AND read_version IS DISTINCT FROM %s", (READ_VERSION,))["n"],
        "files not read": _skipped(),
    }


def _skipped() -> dict:
    """How many files of each kind were passed over in the watched folders. Only the kind is known here, never a name."""
    return {r["kind"]: r["n"] for r in db.rows("""SELECT s.key AS kind, sum(s.value::int)::int AS n FROM app_state a CROSS JOIN LATERAL jsonb_each_text(a.value) s
        WHERE a.key IN (SELECT 'skipped:' || path FROM folders) GROUP BY 1 ORDER BY s.key = 'other', 2 DESC""")}


def _quality() -> dict:
    """Signs of trouble in what was stored. Each one is counted from the passages, so there is no second copy of the truth to go stale."""
    q = db.one("""SELECT count(*)::int AS n, count(embedding)::int AS vectors, count(*) FILTER (WHERE section='')::int AS bare, count(*) FILTER (WHERE position(chr(65533) IN text) > 0)::int AS broken,
                         coalesce(percentile_cont(0.5) WITHIN GROUP (ORDER BY tokens), 0)::int AS middle, coalesce(max(tokens), 0)::int AS longest FROM chunks""")
    pages = db.one("""SELECT count(*)::int AS n FROM pages p JOIN documents d ON d.id=p.document_id WHERE d.stage IN ('extracted','ready') AND length(p.text) > 200
                      AND NOT EXISTS (SELECT 1 FROM chunks c WHERE c.document_id=p.document_id AND c.page_no=p.page_no)""")["n"]
    missing = db.one("""SELECT count(*)::int AS n FROM documents d JOIN collections k ON k.name=d.collection WHERE d.stage='ready' AND k.ai_enabled
                        AND EXISTS (SELECT 1 FROM chunks c WHERE c.document_id=d.id AND c.embedding IS NULL)""")["n"]
    indexes = {r["indexname"] for r in db.rows("SELECT indexname FROM pg_indexes WHERE schemaname=current_schema() AND indexname IN ('chunks_fts','chunks_embedding')")}
    return {"passages": q["n"], "with a vector": q["vectors"], "tokens in a typical one, about": q["middle"], "tokens in the longest, about": q["longest"], "without a chapter name": q["bare"],
            "with unreadable characters": q["broken"], "full pages left out, normally a contents page": pages, "ready books with a missing vector": missing,
            "word index": "chunks_fts" in indexes, "vector index": "chunks_embedding" in indexes}


def _percent(part: int, whole: int) -> float:
    return round(100 * part / whole, 1) if whole else 0.0


def _verdict(left: int, failed: int, again: int, paused: bool, worker: dict, quiet: float | None, active: bool) -> tuple[str, list[str]]:
    retry = ["cd ai && uv run bookhound retry-failed"] if again else []
    if paused:
        return "Paused in the app. Press Continue on the Add documents page.", retry
    if not left:
        return "Done. Every book that could be read is ready." + (f" {failed} failed." if failed else ""), retry
    if time.time() - worker["at"] > 120 and not active:
        return "The worker is not running.", ["make server-start SERVICE=worker"]
    if worker["doing"] == "waiting for models":
        return "Waiting for a model. Check that Ollama runs and that the models in .env are downloaded.", ["make server-status", "make models"]
    if quiet is not None and quiet > STUCK:
        return f"Stuck. There was no sign of work for {round(quiet / 60)} minutes.", ["make server-restart SERVICE=worker"]
    return "Working normally. Nothing to do.", retry


def as_text(r: dict) -> str:
    b, w, left, hours = r["books"], r["working on"], r["still to do"], r["hours left, about"]
    share = r["percent of pages"]
    lines = [r["verdict"], "",
             f"Found        {b['total']:>7,} books", f"Identified   {b['identified']:>7,}   can be found by title, author and summary",
             f"Read         {b['read']:>7,}   can be found by their words ({share['read']}% of all pages)", f"Ready        {b['ready']:>7,}   can also be found by meaning, and questions use them ({share['ready']}% of all pages)",
             f"Failed       {b['failed']:>7,}", ""]
    if w:
        lines.append(f"Now          book {w['book']}, {w['step']}: {w['done']}" + (", a scan, so it is slow" if w["scan"] else ""))
    lines.append(f"Last sign    {r['minutes since the last sign of work']} min ago, worker: {r['worker']}")
    if b["waiting"]:
        lines += [f"Still to do  {left['scanned pages']:,} scanned pages in {left['books that are scans']} books, about {left['passages without a vector, about']:,} passages without a vector",
                  f"Time left    about {hours['in all']} hours of work: {hours['scanned pages']} scans, {hours['other pages']} other pages, {hours['vectors']} vectors. It waits while you ask questions"]
    q = r["stored passages"]
    lines.append(f"Passages     {q['passages']:,} stored, {q['with a vector']:,} with a vector, typically {q['tokens in a typical one, about']} tokens. Vector index: {'yes' if q['vector index'] else 'not yet'}")
    lines += [f"  look at    {q[k]:,} {k}" for k in ("with unreadable characters", "ready books with a missing vector") if q[k]]
    lines += [f"  book {f['book']} failed to {f['step']}: {f['reason']}" for f in r["failed"]]
    lines += [f"  book {f['book']} is ready but not complete: {', '.join(f['faults'])}" for f in r["ready but incomplete"]]
    if n := r["read by an older version"]:
        lines.append(f"  {n:,} {'book was' if n == 1 else 'books were'} read by an older version. To read them again: cd ai && uv run bookhound read-outdated-again")
    if r["files not read"]:
        lines.append("Not read     " + ", ".join(f"{n:,} {kind}" for kind, n in r["files not read"].items()) + ". Bookhound does not read these kinds of file")
    return "\n".join(lines + ([""] + [f"Next: {n}" for n in r["next"]] if r["next"] else []))
