"""The pipeline: add, identify, extract, embed. Postgres is the queue.

Each document carries its own stage, so a crash, a restart or a second worker never loses or repeats work.
Identify runs across the whole library first, which makes the catalogue browsable long before every page is embedded.

    phase 1, the catalogue    added -> identified               the first ten pages: what it is, who wrote it, its cover
    phase 2, the full text    identified -> extracted -> ready  every page, then passages, then vectors

One LangGraph graph does the work of every stage. The queue decides which document and where the graph starts:

    identify   read_first_pages -> identify_document -> embed_summary -> save_catalogue -> set_aside_copy
    extract    read_text_layer -> read_scanned_pages, only when some pages are pictures -> split_passages
    embed      embed_passages, again and again until none is left -> check_book
"""
import filecmp
import hashlib
import os
import re
import time
from collections import Counter
from collections.abc import Callable
from contextlib import nullcontext
from functools import wraps
from pathlib import Path
from typing import TypedDict

import numpy as np
from langgraph.graph import END, START, StateGraph
from psycopg.types.json import Jsonb

from .. import db, errors, lifecycle, log, tracing
from ..config import settings
from ..llm import models
from . import covers, duplicates, epub, passages
from .check import check
from .extract import SUPPORTED, Front, read_front, read_scans, read_text
from .identify import identify

_log = log.get()
MAX_ATTEMPTS = 3
EMBED_BATCH = 32
SILENT = 25 * 60  # seconds without a finished page, batch or step before the worker gives up on a file. Under the 30 minutes of a lease, and over three tries of a model
QUIET = "3 minutes"  # how long phase 2 stays out of the way after a question
# In the order the worker looks for work: the whole catalogue, then one book at a time from start to finish, so each can be asked about at once
NEXT = {"identify": ("added", "identified"), "embed": ("extracted", "ready"), "extract": ("identified", "extracted")}


# Folders that look like files on a Mac, and folders that never hold a library
SKIP_SUFFIXES = {".app", ".photoslibrary", ".musiclibrary", ".tvlibrary", ".bundle"}
SKIP_NAMES = {"node_modules", "__pycache__", "venv"}
# Documents that a reader may expect to find, and that Bookhound can not read. They are counted by kind, and every other file as "other".
UNREAD = {".ppt", ".pptx", ".key", ".doc", ".docx", ".rtf", ".odt", ".pages", ".xls", ".xlsx", ".xlsm", ".csv", ".mobi", ".azw", ".azw3", ".djvu", ".ps", ".zip", ".rar", ".7z"}


class Yielded(tracing.Expected):
    """Long work stopped early to make room. What was done is stored, so it is not a failure."""


def _sha(p: Path) -> str:
    if not p.is_dir():
        with p.open("rb") as fh:
            return hashlib.file_digest(fh, "sha256").hexdigest()
    whole = hashlib.sha256()  # an unpacked book is known by the names and contents of its files
    for f in epub.files_in(p):
        with f.open("rb") as fh:
            whole.update(f"{f.relative_to(p).as_posix()}\0{hashlib.file_digest(fh, 'sha256').hexdigest()}\n".encode())
    return whole.hexdigest()


def add_documents(root: Path, label: str = "", seen: Callable[[int], None] = lambda n: None) -> dict:
    """Finds new and changed files. Unchanged files cost one stat call. `seen` reports how many were found so far."""
    known = {r["path"]: r for r in db.rows("SELECT path, file_size, mtime FROM documents")}
    counts = {"added": 0, "unchanged": 0, "moved_or_duplicate": 0, "set_aside": 0, "unreadable": 0, "skipped": {}}
    files_seen, aside, skipped = 0, duplicates.folder(), Counter()
    for folder, dirs, files in os.walk(root):
        books = [d for d in dirs if not d.startswith(".") and epub.is_unpacked(Path(folder, d))]
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_NAMES and Path(d).suffix not in SKIP_SUFFIXES and d not in books
                   and Path(folder, d) != aside]
        for name in files + books:
            p = Path(folder, name)
            if name.startswith("."):
                continue
            if (kind := p.suffix.lower()) not in SUPPORTED:
                skipped[kind.lstrip(".") if kind in UNREAD else "other"] += 1
                continue
            files_seen += 1
            if files_seen % 25 == 0:
                seen(files_seen)
            try:
                size, mtime = epub.measure(p)
                k = known.get(str(p))
                if k and k["file_size"] == size and k["mtime"] == mtime:
                    counts["unchanged"] += 1
                    continue
                sha = _sha(p)
            except OSError as e:
                _log.warning("file.unreadable", exc=e, code="FILE_UNREADABLE", file_type=p.suffix.lower())
                counts["unreadable"] += 1
                continue
            rel = p.relative_to(root)
            # Subfolders become collections. The folder's own name goes in front, so two folders can both hold "Papers".
            sub = rel.parts[0] if len(rel.parts) > 1 else ""
            collection = " / ".join(x for x in (label, sub) if x) or "General"
            db.rows("INSERT INTO collections (name) VALUES (%s) ON CONFLICT DO NOTHING", (collection,))
            # A file edited in place gets a new hash, so the row for its old content is dropped.
            if k:
                db.rows("DELETE FROM documents WHERE path=%s AND sha256<>%s", (str(p), sha))
            old = db.one("SELECT id, path FROM documents WHERE sha256=%s", (sha,))
            if old:
                db.rows("SELECT upload_duplicate(%s, %s)", (sha, old["id"]))  # an upload that is already in the library is answered at once
                if not Path(old["path"]).exists():
                    db.rows("UPDATE documents SET path=%s, collection=%s, mtime=%s WHERE id=%s", (str(p), collection, mtime, old["id"]))
                elif old["path"] != str(p) and duplicates.set_aside(p, old["path"]):
                    counts["set_aside"] += 1
                counts["moved_or_duplicate"] += 1
                continue
            db.rows("INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (sha, str(p), collection, p.suffix.lower(), size, mtime, p.stem))
            counts["added"] += 1
    seen(files_seen)
    counts["skipped"] = dict(skipped.most_common())
    _log.info("library.scanned", n=files_seen, skipped=skipped.total(), added=counts["added"], unchanged=counts["unchanged"], unreadable=counts["unreadable"], set_aside=counts["set_aside"])
    return counts


def claim(stage: str) -> dict | None:
    """Takes one document under a lease. SKIP LOCKED lets several workers share the queue without a broker."""
    return db.one("""
        UPDATE documents SET lease_until = now() + interval '30 minutes', attempts = attempts + 1 WHERE id = (
          SELECT id FROM documents WHERE stage = %s AND (lease_until IS NULL OR lease_until < now())
          -- A scan waits for the rest: a vision model takes many seconds a page. Its first pages are not stored until it is read.
          ORDER BY priority DESC, stage = 'identified' AND (SELECT count(*) FROM pages p WHERE p.document_id = documents.id) < least(page_count, 10) / 2.0, id LIMIT 1 FOR UPDATE SKIP LOCKED)
        RETURNING *, (SELECT ai_enabled FROM collections WHERE name = collection) AS ai_enabled""", (NEXT[stage][0],))


def leave_out_stoppers() -> int:
    """Fails each document that was tried often enough and never came back with a result: reading it ended the process.
    Without this it would be taken again after every restart, because an error that nobody catches is never counted as the last."""
    lost = db.rows("""UPDATE documents SET stage='failed', failed_stage = CASE stage WHEN 'added' THEN 'identify' WHEN 'identified' THEN 'extract' ELSE 'embed' END,
                      error=%s, lease_until=NULL, updated_at=now()
                      WHERE stage IN ('added','identified','extracted') AND attempts >= %s AND (lease_until IS NULL OR lease_until < now()) RETURNING id, failed_stage""",
                   (str(errors.AppError("READER_STOPPED")), MAX_ATTEMPTS))
    for d in lost:
        _log.error("document.failed", document_id=d["id"], stage=d["failed_stage"], code="READER_STOPPED", attempt=MAX_ATTEMPTS)
        _cover_anyway(d["id"])
    return len(lost)


def make_room() -> bool:
    """Whether background work should wait: the reader paused it, or a question is using the models."""
    return bool(db.one("""SELECT 1 AS x WHERE EXISTS (SELECT 1 FROM app_state WHERE key='paused' AND value='true'::jsonb)
        OR EXISTS (SELECT 1 FROM model_calls WHERE purpose IN ('plan','reflect','write','write_blocks','pick_books','verify','coach_write','coach_shorten','exercise','intent','mark','exec_write','exec_board','exec_mark','exec_credit') AND created_at > now() - %s::interval)""", (QUIET,)))


def _between(doc: dict) -> None:
    """Called between batches of long work. Shows that the work goes on. Keeps the lease, so that a long scan is not taken for a crash, or stops to make room."""
    db.rows("UPDATE documents SET lease_until = now() + interval '30 minutes' WHERE id=%s", (doc["id"],))
    lifecycle.alive()
    if lifecycle.stopping() or (doc.get("background") and make_room()):
        raise Yielded


_in_hand: int | None = None  # the document being worked on, for a stop that can not wait for it


def give_back() -> None:
    """Releases the document in hand, so that the next worker can take it at once. The try is not counted."""
    if (id := _in_hand) is not None:
        db.rows("UPDATE documents SET lease_until=NULL, attempts=greatest(attempts - 1, 0) WHERE id=%s AND lease_until IS NOT NULL", (id,))


def run_stage(stage: str, doc: dict) -> None:
    global _in_hand
    _in_hand = doc["id"]
    try:
        # Only the worker is started again by itself, so only the worker may be ended
        with lifecycle.guarded(SILENT) if doc.get("background") else nullcontext():
            _run_stage(stage, doc)
    finally:
        _in_hand = None


def _run_stage(stage: str, doc: dict) -> None:
    start = time.monotonic()
    with log.context(document_id=doc["id"], stage=stage):
        try:
            ai = doc["ai_enabled"]
            with tracing.trace(f"ingest: {stage}", session=f"document {doc['id']}", input={"document": doc["id"], "title": doc["title"] if ai else None}):
                # One round for each batch of passages, so a long book needs many
                GRAPH.invoke({"doc": doc, "stage": stage, "ai": ai, "path": Path(doc["path"])}, config={"recursion_limit": 100_000})
            db.rows("UPDATE documents SET stage=%s, lease_until=NULL, attempts=0, error=NULL, failed_stage=NULL, updated_at=now() WHERE id=%s",
                    (NEXT[stage][1], doc["id"]))
            _log.info("document.stage_done", ms=int((time.monotonic() - start) * 1000), outcome=NEXT[stage][1])
        except Yielded:
            db.rows("UPDATE documents SET lease_until=NULL, attempts=greatest(attempts - 1, 0) WHERE id=%s", (doc["id"],))
        except Exception as e:  # one bad file must never stop the library
            _failed(doc, stage, e)


def _failed(doc: dict, stage: str, e: Exception) -> None:
    """Records a failure in the document's row and in the log. The reader sees only the message for the code."""
    err = errors.classify(e)
    if err.code in errors.RETRY_LATER:  # the model or database is down, which is not the document's fault
        _log.warning("document.retry_later", exc=e, code=err.code, attempt=doc["attempts"])
        db.rows("UPDATE documents SET lease_until = now() + interval '60 seconds', attempts = greatest(attempts - 1, 0) WHERE id=%s", (doc["id"],))
        return
    final = doc["attempts"] >= MAX_ATTEMPTS
    cause = err.__cause__ or e
    if final:
        (_log.error if err.code == "INTERNAL" else _log.warning)("document.failed", exc=cause, code=err.code, attempt=doc["attempts"])
    else:
        _log.warning("document.attempt_failed", exc=cause, code=err.code, attempt=doc["attempts"])
    db.rows("""UPDATE documents SET error=%s, failed_stage=%s, lease_until = CASE WHEN %s THEN NULL ELSE now() + interval '20 seconds' END,
               stage = CASE WHEN %s THEN 'failed' ELSE stage END, updated_at = CASE WHEN %s THEN now() ELSE updated_at END WHERE id=%s""", (str(err)[:1000], stage, final, final, final, doc["id"]))
    if final:
        _cover_anyway(doc["id"])


def process_documents(limit: int | None = None, background: bool = False) -> int:
    """Works in the order of NEXT: everything is identified before any book is read in full. In the background, all of it gives way to questions,
    because cataloguing can use the same model as the answer."""
    done = 0
    leave_out_stoppers()
    while limit is None or done < limit:
        for stage in NEXT:
            if lifecycle.stopping() or (background and make_room()):
                return done
            if doc := claim(stage):
                run_stage(stage, doc | {"background": background})
                done += 1
                break
        else:
            return done
    return done


def build_index_if_needed(threshold: int = 5000) -> None:
    """Below a few thousand passages an exact scan is fast and always right, so the index waits until it helps."""
    if db.one("SELECT count(*) AS n FROM pg_indexes WHERE indexname IN ('chunks_embedding','documents_embedding')")["n"] < 2 and \
            db.one("SELECT count(*) AS n FROM (SELECT 1 FROM chunks WHERE embedding IS NOT NULL LIMIT %s) x", (threshold,))["n"] >= threshold:
        build_search_index()


def retry_failed() -> int:
    return len(db.rows("""UPDATE documents SET stage = CASE failed_stage WHEN 'extract' THEN 'identified' WHEN 'embed' THEN 'extracted' ELSE 'added' END,
                          attempts=0, error=NULL, failed_stage=NULL WHERE stage='failed' RETURNING id"""))


def read_outdated_again() -> int:
    """Queues the books that an older READ_VERSION read. Their identity, their scanned pages and, until the new ones are ready, their passages stay.
    A book in work is left alone: it would be marked as done by the step that is running."""
    return len(db.rows("""UPDATE documents SET stage='identified', attempts=0, error=NULL, lease_until=NULL
                          WHERE stage IN ('extracted','ready') AND read_version IS DISTINCT FROM %s AND (lease_until IS NULL OR lease_until < now()) RETURNING id""", (passages.READ_VERSION,)))


def cover_path(doc_id: int) -> Path:
    return settings().data_dir.expanduser() / "covers" / f"{doc_id}.jpg"


def write_cover(doc_id: int) -> None:
    """Made from what the catalogue says now, so a corrected title or kind shows on the cover too."""
    d = db.one("SELECT title, doc_type, file_ext, authors, year, topics, (SELECT text FROM pages WHERE document_id=d.id AND page_no=1) AS text FROM documents d WHERE id=%s", (doc_id,))
    front = settings().data_dir.expanduser() / "front" / f"{doc_id}-1.jpg"
    cover = cover_path(doc_id)
    part = cover.with_suffix(".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    picture, kind = covers.make(d, front.read_bytes() if front.exists() else None, d["text"] or "")
    part.write_bytes(picture)
    with db.pool().connection() as c:  # a cover that can not be put in place leaves its old kind as well
        c.execute("UPDATE documents SET cover_kind=%s WHERE id=%s", (kind, doc_id))
        part.replace(cover)  # a reader never sees half a picture


def _cover_anyway(doc_id: int) -> None:
    """A document that failed is still on the shelf, so it gets a drawn cover. Without one it stays as it is."""
    try:
        if not cover_path(doc_id).exists():
            write_cover(doc_id)
    except Exception as e:
        _log.warning("cover.failed", exc=e, document_id=doc_id)


def redraw_covers() -> int:
    ids = [r["id"] for r in db.rows("SELECT id FROM documents WHERE stage <> 'added' ORDER BY id")]
    for i in ids:
        write_cover(i)
    return len(ids)


def fill_in_records() -> int:
    """Fills cover_kind, embed_model and catalogue_model for books from before these columns, as far as it is recorded somewhere. Runs at each start of
    the service, looks only at books that miss one, and reads no book and calls no model. What the worker writes meanwhile always wins.
    It is Python and not SQL because the kind of a cover is known only by its file: it is the picture of the first page, or it is another one."""
    folder, kinds = settings().data_dir.expanduser(), {}
    for r in db.rows("SELECT id FROM documents WHERE cover_kind IS NULL AND stage <> 'added'"):
        made, front = cover_path(r["id"]), folder / "front" / f"{r['id']}-1.jpg"
        try:
            if made.exists():
                kinds[r["id"]] = "own" if front.exists() and filecmp.cmp(made, front, shallow=False) else "drawn"
        except OSError:  # it can not be read now, so nothing is known
            continue
    filled = db.rows("""UPDATE documents d SET cover_kind=k.kind FROM unnest(%s::bigint[], %s::text[]) k(id, kind) WHERE d.id=k.id AND d.cover_kind IS NULL RETURNING d.id""",
                     (list(kinds), list(kinds.values())))
    # One model made every vector in a library: check_embedding_profile refuses to start with another. The passages decide, because
    # `regenerate-embeddings` empties those first, while the vector of a whole book stays until the book is read again.
    filled += db.rows("""UPDATE documents d SET embed_model=p.model FROM embedding_profile p WHERE d.embed_model IS NULL
                         AND EXISTS (SELECT 1 FROM chunks c WHERE c.document_id=d.id AND c.embedding IS NOT NULL) RETURNING d.id""")
    # An entry says when rules alone made it. When a model helped, its name was not kept, and it is not guessed.
    filled += db.rows("""UPDATE documents SET catalogue_model='' WHERE catalogue_model IS NULL AND type_source='rules' AND type_evidence->'filled' = '[]' RETURNING id""")
    return len({r["id"] for r in filled})


SAVE_PAGE = """INSERT INTO pages (document_id, page_no, text) VALUES (%s,%s,%s)
               ON CONFLICT (document_id, page_no) DO UPDATE SET text=excluded.text"""


class Work(TypedDict, total=False):
    doc: dict
    stage: str
    path: Path
    ai: bool              # false when the collection opted out: no step that calls a model can be reached
    front: Front
    found: dict
    vector: np.ndarray
    copy: bool
    pages: list[str]
    scans: list[int]      # pages, from 0, that are pictures and have no text of their own
    extractor: str
    batch: int            # passages embedded in the last round
    faults: list[str]


def read_first_pages(s: Work) -> dict:
    return {"front": read_front(s["path"], ai=s["ai"])}


def identify_document(s: Work) -> dict:
    """The graph in identify.py: rules, then a decision model, then vision, each only when the one before is not sure."""
    found = identify(s["front"], s["path"], s["ai"])
    tracing.score("identification confidence", found["confidence"])
    return {"found": found}


def embed_summary(s: Work) -> dict:
    f, d = s["front"], s["found"]
    chapters = ", ".join(o["title"] for o in f.outline[:30])
    return {"vector": models.embed([f"{d['title']}\n{d['summary']}\nTopics: {', '.join(d['topics'])}\n{chapters}\n{' '.join(f.texts)[:2000]}"])[0]}


def save_catalogue(s: Work) -> dict:
    doc, f, d = s["doc"], s["front"], s["found"]
    folder = settings().data_dir.expanduser()
    (folder / "covers").mkdir(parents=True, exist_ok=True)
    (folder / "front").mkdir(parents=True, exist_ok=True)
    for i, img in enumerate(f.images, 1):
        (folder / "front" / f"{doc['id']}-{i}.jpg").write_bytes(img)
    evidence = Jsonb({"reasons": d["evidence"], "rules": d["rules"], "predicted": d["doc_type"], "filled": d["filled"]})
    # The first pages are kept. Pages that could not be read are left out, so that phase 2 tries them again.
    with db.pool().connection() as c, c.cursor() as cur:
        cur.executemany(SAVE_PAGE, [(doc["id"], n, t) for n, t in enumerate(f.texts, 1) if n - 1 not in f.unread])
        if f.reader:
            cur.execute("UPDATE documents SET extractor=%s WHERE id=%s", (f.reader, doc["id"]))
    # A reader's correction always wins over a later prediction.
    db.rows("""UPDATE documents SET
          doc_type = CASE WHEN type_source='user' THEN doc_type ELSE %(t)s END,
          title = CASE WHEN type_source='user' THEN title ELSE %(title)s END,
          type_source = CASE WHEN type_source='user' THEN type_source ELSE %(src)s END,
          type_confidence=%(c)s, type_evidence=%(e)s, authors=%(a)s, year=%(y)s, publisher=%(p)s, identifiers=%(i)s,
          summary=%(s)s, topics=%(topics)s, outline=%(o)s, page_count=%(n)s, front_embedding=%(v)s::halfvec,
          catalogue_model=%(m)s, embed_model=CASE WHEN %(v)s::halfvec IS NULL THEN embed_model ELSE %(em)s END WHERE id=%(id)s""",
            {"t": d["doc_type"], "title": d["title"][:500], "src": d["type_source"], "c": d["confidence"], "e": evidence, "a": d["authors"],
             "y": d["year"], "p": d["publisher"], "i": Jsonb(d["identifiers"]), "s": d["summary"], "topics": d["topics"],
             "o": Jsonb(f.outline), "n": f.page_count, "v": s.get("vector"), "id": doc["id"],
             "m": ", ".join(d["models"]), "em": settings().embed_name})
    write_cover(doc["id"])
    return {}


def set_aside_copy(s: Work) -> dict:
    """Moves this file away when the library already has the same edition. Does nothing unless DUPLICATES_DIR is set."""
    return {"copy": duplicates.check(s["doc"]["id"], s["front"].texts)}


def read_text_layer(s: Work) -> dict:
    """The text that the file holds. It costs next to nothing, so it is always tried before a model."""
    pages, scans, extractor = read_text(s["path"], s["doc"]["extractor"] or "")
    return {"pages": pages, "scans": scans, "extractor": extractor}


def read_scanned_pages(s: Work) -> dict:
    """Only the pages that are pictures. What a vision model reads counts only when classical text recognition agrees with it."""
    doc = s["doc"]
    kept = {r["page_no"] - 1: r["text"] for r in db.rows("SELECT page_no, text FROM pages WHERE document_id=%s AND btrim(text) <> ''", (doc["id"],))}  # a blank one may be a page that nothing could read
    def save(i, text, by):
        db.rows(SAVE_PAGE, (doc["id"], i + 1, text))
        db.rows("UPDATE documents SET extractor=%s WHERE id=%s", (by, doc["id"]))
        _between(doc)
    pages, extractor = read_scans(s["path"], s["pages"], s["scans"], s["ai"], kept, doc["extractor"] or "", save)
    return {"pages": pages, "extractor": extractor}


def split_passages(s: Work) -> dict:
    doc, pages = s["doc"], s["pages"]
    outline = doc["outline"] or passages.headings(pages)
    chunks = [(n, title, passages.without_heading(c, title)) for n, t in enumerate(pages, 1) for title in [passages.section_at(outline, n)] for c in passages.split_page(t)]
    with db.pool().connection() as c, c.cursor() as cur:  # one transaction, so a retry starts clean
        cur.execute("DELETE FROM pages WHERE document_id=%s", (doc["id"],))
        cur.execute("DELETE FROM chunks WHERE document_id=%s", (doc["id"],))
        cur.executemany("INSERT INTO pages (document_id, page_no, text) VALUES (%s,%s,%s)", [(doc["id"], n, t) for n, t in enumerate(pages, 1)])
        cur.executemany("INSERT INTO chunks (document_id,page_no,seq,section,text,tokens) VALUES (%s,%s,%s,%s,%s,%s)",
                        [(doc["id"], n, i, title, t, int(len(t.split()) * 1.35)) for i, (n, title, t) in enumerate(chunks)])
        cur.execute("UPDATE documents SET extractor=%s, read_version=%s WHERE id=%s", (s["extractor"], passages.READ_VERSION, doc["id"]))
    return {}


def embed_passages(s: Work) -> dict:
    """One batch of passages that have no vector yet, so an interrupted book resumes where it stopped."""
    doc = s["doc"]
    # The rule is read again for every batch, because a collection can opt out while a long book is being embedded.
    todo = db.rows("""SELECT id, section, text FROM chunks WHERE document_id=%s AND embedding IS NULL
                      AND (SELECT k.ai_enabled FROM documents d JOIN collections k ON k.name=d.collection WHERE d.id=document_id)
                      ORDER BY seq LIMIT %s""", (doc["id"], EMBED_BATCH))
    if todo:
        # The title and chapter travel with the text. A passage that says "this method" is useless without them.
        vecs = models.embed([f"{doc['title']}\n{t['section']}\n\n{t['text']}" for t in todo])
        with db.pool().connection() as c, c.cursor() as cur:
            cur.executemany("UPDATE chunks SET embedding=%s::halfvec WHERE id=%s", [(v, t["id"]) for v, t in zip(vecs, todo)])
            cur.execute("UPDATE documents SET embed_model=%s WHERE id=%s", (settings().embed_name, doc["id"]))
        _between(doc)
    return {"batch": len(todo)}


def check_book(s: Work) -> dict:
    """Did the whole book arrive? What is missing is kept with the book, and shown on the Add page and in `make progress`. The book can be
    searched all the same, because most of it is better than none of it. The shares are scores on this trace."""
    found = check(s["doc"]["id"], s["ai"])
    db.rows("UPDATE documents SET faults=%s WHERE id=%s", (found["faults"], s["doc"]["id"]))
    for name, share in found["shares"].items():
        tracing.score(f"book: {name}", share)
    tracing.score("book: complete", not found["faults"])
    (_log.warning if found["faults"] else _log.info)("document.checked", n=found["passages"], outcome=", ".join(found["faults"]) or "complete")
    return {"faults": found["faults"]}


def first_step(s: Work) -> str:
    """Where the queue lets a document in again. Each phase ends at the queue, so a restart repeats one phase at most."""
    return {"identify": "read_first_pages", "extract": "read_text_layer", "embed": "embed_passages" if s["ai"] else "check_book"}[s["stage"]]


def after_identity(s: Work) -> str:
    return "embed_summary" if s["ai"] else "save_catalogue"


def after_text(s: Work) -> str:
    return "read_scanned_pages" if s["scans"] else "split_passages"


def after_batch(s: Work) -> str:
    """A full batch means that there may be more. The loop ends in the graph and not in a node, so each round has a trace and can be stopped."""
    return "embed_passages" if s["batch"] == EMBED_BATCH else "check_book"


def _alive(node: Callable) -> Callable:
    @wraps(node)
    def run(s: Work) -> dict:
        lifecycle.alive()
        # The Ingestion page lights this step up. It is a hint for people, and nothing decides by it
        db.rows("INSERT INTO app_state VALUES ('step', %s) ON CONFLICT (key) DO UPDATE SET value=excluded.value", (Jsonb({"document": s["doc"]["id"], "name": node.__name__}),))
        return node(s)
    return run


def build():
    g = StateGraph(Work)
    for node in (read_first_pages, identify_document, embed_summary, save_catalogue, set_aside_copy, read_text_layer, read_scanned_pages, split_passages, embed_passages, check_book):
        g.add_node(node.__name__, tracing.step(_alive(node)))
    g.add_conditional_edges(START, first_step, ["read_first_pages", "read_text_layer", "embed_passages", "check_book"])
    g.add_edge("read_first_pages", "identify_document")
    g.add_conditional_edges("identify_document", after_identity, ["embed_summary", "save_catalogue"])
    g.add_edge("embed_summary", "save_catalogue")
    g.add_edge("save_catalogue", "set_aside_copy")
    g.add_edge("set_aside_copy", END)
    g.add_conditional_edges("read_text_layer", after_text, ["read_scanned_pages", "split_passages"])
    g.add_edge("read_scanned_pages", "split_passages")
    g.add_edge("split_passages", END)
    g.add_conditional_edges("embed_passages", after_batch, ["embed_passages", "check_book"])
    g.add_edge("check_book", END)
    return g.compile(name="ingestion")


GRAPH = build()


def reprocess_document(doc_id: int) -> None:
    """Starts again from the file. The stored pages go too, so a scan is read again with whatever reads scans now."""
    db.rows("DELETE FROM pages WHERE document_id=%s", (doc_id,))
    db.rows("UPDATE documents SET stage='added', extractor=NULL, attempts=0, error=NULL, lease_until=NULL WHERE id=%s", (doc_id,))


def set_ai(collection: str, enabled: bool) -> None:
    """Turning AI off removes what AI produced. It is a deletion, not a hidden flag."""
    db.rows("UPDATE collections SET ai_enabled=%s WHERE name=%s", (enabled, collection))
    if enabled:
        db.rows("UPDATE documents SET stage='added', attempts=0 WHERE collection=%s", (collection,))
    else:
        db.rows("UPDATE chunks SET embedding=NULL WHERE document_id IN (SELECT id FROM documents WHERE collection=%s)", (collection,))
        db.rows("UPDATE documents SET front_embedding=NULL, embed_model=NULL WHERE collection=%s", (collection,))
        # Whatever a vision model wrote is made again without one: the text of scans, and catalogue entries it filled in.
        db.rows("""DELETE FROM chunks WHERE document_id IN (SELECT id FROM documents WHERE collection=%s AND starts_with(extractor, 'vision:'))""", (collection,))
        db.rows("""DELETE FROM pages WHERE document_id IN (SELECT id FROM documents WHERE collection=%s AND starts_with(extractor, 'vision:'))""", (collection,))
        db.rows("""UPDATE documents SET stage='added', attempts=0, summary=NULL, catalogue_model=NULL,
                     extractor=CASE WHEN starts_with(extractor, 'vision:') THEN NULL ELSE extractor END
                   WHERE collection=%s AND (type_source='vision' OR starts_with(extractor, 'vision:') OR jsonb_array_length(coalesce(type_evidence->'filled', '[]')) > 0)""", (collection,))


def regenerate_embeddings() -> None:
    db.rows("DROP INDEX IF EXISTS chunks_embedding")
    db.rows("DROP INDEX IF EXISTS documents_embedding")
    db.rows("UPDATE chunks SET embedding=NULL")
    db.check_embedding_profile(replace=True)
    db.rows("UPDATE documents SET embed_model=NULL")
    db.rows("UPDATE documents SET stage='added', attempts=0 WHERE stage<>'failed'")


def build_search_index() -> None:
    """Built once after the bulk load. Inserting into an existing HNSW graph is far slower than building it."""
    with db.pool().connection() as c:
        c.execute("SET maintenance_work_mem='2GB'")
        c.execute("CREATE INDEX IF NOT EXISTS chunks_embedding ON chunks USING hnsw (embedding halfvec_cosine_ops) WITH (m=16, ef_construction=64)")
        c.execute("CREATE INDEX IF NOT EXISTS documents_embedding ON documents USING hnsw (front_embedding halfvec_cosine_ops)")
        c.execute("RESET maintenance_work_mem")
    db.rows("ANALYZE chunks")
    db.rows("ANALYZE documents")
