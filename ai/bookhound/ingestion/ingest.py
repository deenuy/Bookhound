"""The pipeline: add, identify, extract, embed. Postgres is the queue.

Each document carries its own stage, so a crash, a restart or a second worker never loses or repeats work.
Identify runs across the whole library first, which makes the catalogue browsable long before every page is embedded.
"""
import hashlib
import logging
import os
import re
from collections.abc import Callable
from pathlib import Path

from psycopg.types.json import Jsonb

from .. import db
from ..config import settings
from ..llm import models
from . import covers
from .extract import SUPPORTED, read_front, read_pages
from .identify import identify

log = logging.getLogger("bookhound")
MAX_ATTEMPTS = 3
CHUNK_WORDS, OVERLAP_WORDS = 260, 40   # about 350 and 55 tokens
NEXT = {"identify": ("added", "identified"), "extract": ("identified", "extracted"), "embed": ("extracted", "ready")}


# Folders that look like files on a Mac, and folders that never hold a library
SKIP_SUFFIXES = {".app", ".photoslibrary", ".musiclibrary", ".tvlibrary", ".bundle"}
SKIP_NAMES = {"node_modules", "__pycache__", "venv"}


def add_documents(root: Path, label: str = "", seen: Callable[[int], None] = lambda n: None) -> dict:
    """Finds new and changed files. Unchanged files cost one stat call. `seen` reports how many were found so far."""
    known = {r["path"]: r for r in db.rows("SELECT path, file_size, mtime FROM documents")}
    counts = {"added": 0, "unchanged": 0, "moved_or_duplicate": 0, "unreadable": 0}
    files_seen = 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_NAMES and Path(d).suffix not in SKIP_SUFFIXES]
        for name in files:
            p = Path(folder, name)
            if p.suffix.lower() not in SUPPORTED or name.startswith("."):
                continue
            files_seen += 1
            if files_seen % 25 == 0:
                seen(files_seen)
            try:
                st = p.stat()
                k = known.get(str(p))
                if k and k["file_size"] == st.st_size and k["mtime"] == st.st_mtime:
                    counts["unchanged"] += 1
                    continue
                with p.open("rb") as fh:
                    sha = hashlib.file_digest(fh, "sha256").hexdigest()
            except OSError as e:
                log.warning("cannot read %s: %s", p, e)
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
                if not Path(old["path"]).exists():
                    db.rows("UPDATE documents SET path=%s, collection=%s, mtime=%s WHERE id=%s", (str(p), collection, st.st_mtime, old["id"]))
                counts["moved_or_duplicate"] += 1
                continue
            db.rows("INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (sha, str(p), collection, p.suffix.lower(), st.st_size, st.st_mtime, p.stem))
            counts["added"] += 1
    seen(files_seen)
    return counts


def claim(stage: str) -> dict | None:
    """Takes one document under a lease. SKIP LOCKED lets several workers share the queue without a broker."""
    return db.one("""
        UPDATE documents SET lease_until = now() + interval '30 minutes', attempts = attempts + 1 WHERE id = (
          SELECT id FROM documents WHERE stage = %s AND (lease_until IS NULL OR lease_until < now())
          ORDER BY priority DESC, id LIMIT 1 FOR UPDATE SKIP LOCKED)
        RETURNING *, (SELECT ai_enabled FROM collections WHERE name = collection) AS ai_enabled""", (NEXT[stage][0],))


def run_stage(stage: str, doc: dict) -> None:
    try:
        {"identify": _identify, "extract": _extract, "embed": _embed}[stage](doc)
        db.rows("UPDATE documents SET stage=%s, lease_until=NULL, attempts=0, error=NULL, failed_stage=NULL, updated_at=now() WHERE id=%s",
                (NEXT[stage][1], doc["id"]))
    except Exception as e:  # one bad file must never stop the library
        final = doc["attempts"] >= MAX_ATTEMPTS
        log.warning("%s failed for %s (attempt %s): %s", stage, doc["path"], doc["attempts"], e)
        db.rows("""UPDATE documents SET error=%s, failed_stage=%s, lease_until = CASE WHEN %s THEN NULL ELSE now() + interval '20 seconds' END,
                   stage = CASE WHEN %s THEN 'failed' ELSE stage END WHERE id=%s""", (str(e)[:1000], stage, final, final, doc["id"]))


def process_documents(limit: int | None = None) -> int:
    """Works in stage order: everything is identified before anything is embedded."""
    done = 0
    while limit is None or done < limit:
        for stage in NEXT:
            if doc := claim(stage):
                run_stage(stage, doc)
                done += 1
                break
        else:
            return done
    return done


def build_index_if_needed(threshold: int = 5000) -> None:
    """Below a few thousand passages an exact scan is fast and always right, so the index waits until it helps."""
    if not db.one("SELECT 1 AS x FROM pg_indexes WHERE indexname='chunks_embedding'") and \
            db.one("SELECT count(*) AS n FROM (SELECT 1 FROM chunks WHERE embedding IS NOT NULL LIMIT %s) x", (threshold,))["n"] >= threshold:
        build_search_index()


def retry_failed() -> int:
    return len(db.rows("""UPDATE documents SET stage = CASE failed_stage WHEN 'extract' THEN 'identified' WHEN 'embed' THEN 'extracted' ELSE 'added' END,
                          attempts=0, error=NULL, failed_stage=NULL WHERE stage='failed' RETURNING id"""))


def cover_path(doc_id: int) -> Path:
    return settings().data_dir.expanduser() / "covers" / f"{doc_id}.jpg"


def write_cover(doc_id: int) -> None:
    """Made from what the catalogue says now, so a corrected title or kind shows on the cover too."""
    d = db.one("SELECT title, doc_type, file_ext, authors, year, topics, (SELECT text FROM pages WHERE document_id=d.id AND page_no=1) AS text FROM documents d WHERE id=%s", (doc_id,))
    front = settings().data_dir.expanduser() / "front" / f"{doc_id}-1.jpg"
    cover = cover_path(doc_id)
    part = cover.with_suffix(".part")
    part.write_bytes(covers.make(d, front.read_bytes() if front.exists() else None, d["text"] or ""))
    part.replace(cover)  # a reader never sees half a picture


def redraw_covers() -> int:
    ids = [r["id"] for r in db.rows("SELECT id FROM documents WHERE stage NOT IN ('added','failed') ORDER BY id")]
    for i in ids:
        write_cover(i)
    return len(ids)


def _identify(doc: dict) -> None:
    path = Path(doc["path"])
    f = read_front(path)
    d = identify(f, path, doc["ai_enabled"])
    folder = settings().data_dir.expanduser()
    (folder / "covers").mkdir(parents=True, exist_ok=True)
    (folder / "front").mkdir(parents=True, exist_ok=True)
    for i, img in enumerate(f.images, 1):
        (folder / "front" / f"{doc['id']}-{i}.jpg").write_bytes(img)
    vec = None
    if doc["ai_enabled"]:
        chapters = ", ".join(o["title"] for o in f.outline[:30])
        vec = models.embed([f"{d['title']}\n{d['summary']}\nTopics: {', '.join(d['topics'])}\n{chapters}\n{' '.join(f.texts)[:2000]}"])[0]
    evidence = Jsonb({"reasons": d["evidence"], "rules": d["rules"], "predicted": d["doc_type"]})
    # A reader's correction always wins over a later prediction.
    db.rows("""UPDATE documents SET
          doc_type = CASE WHEN type_source='user' THEN doc_type ELSE %(t)s END,
          title = CASE WHEN type_source='user' THEN title ELSE %(title)s END,
          type_source = CASE WHEN type_source='user' THEN type_source ELSE %(src)s END,
          type_confidence=%(c)s, type_evidence=%(e)s, authors=%(a)s, year=%(y)s, publisher=%(p)s, identifiers=%(i)s,
          summary=%(s)s, topics=%(topics)s, outline=%(o)s, page_count=%(n)s, front_embedding=%(v)s::halfvec WHERE id=%(id)s""",
            {"t": d["doc_type"], "title": d["title"][:500], "src": d["type_source"], "c": d["confidence"], "e": evidence, "a": d["authors"],
             "y": d["year"], "p": d["publisher"], "i": Jsonb(d["identifiers"]), "s": d["summary"], "topics": d["topics"],
             "o": Jsonb(f.outline), "n": f.page_count, "v": vec, "id": doc["id"]})
    write_cover(doc["id"])


def chunk_page(text: str) -> list[str]:
    """Packs whole sentences up to the target size, with a small overlap between neighbours."""
    if re.search(r"(\.\s?){6,}\d+", text) and len(re.findall(r"(\.\s?){6,}\d+", text)) > 4:
        return []  # a contents page matches every query and answers none
    parts = [s for s in re.split(r"(?<=[.!?:])\s+|\n\s*\n", text) if s.strip()]
    chunks, cur = [], []
    for s in parts:
        words = s.split()
        while len(words) > CHUNK_WORDS:  # code listings and tables have no sentences
            chunks.append(" ".join(cur + words[:CHUNK_WORDS - len(cur)]))
            words, cur = words[CHUNK_WORDS - len(cur):], []
        if len(cur) + len(words) > CHUNK_WORDS:
            chunks.append(" ".join(cur))
            cur = cur[-OVERLAP_WORDS:]
        cur += words
    if cur and (len(cur) > 15 or not chunks):
        chunks.append(" ".join(cur))
    return [c for c in chunks if len(c) > 40]


def section_at(outline: list[dict], page: int) -> str:
    """The chapter and section that contain a page, for example `2 Ranking > 2.3 Fusion`."""
    trail: dict[int, str] = {}
    for o in outline:
        if o["page"] > page:
            break
        trail = {lv: t for lv, t in trail.items() if lv < o["level"]} | {o["level"]: o["title"]}
    return " > ".join(trail.values())


def _without_heading(text: str, section: str) -> str:
    """The heading is stored as the section, so it is not repeated at the start of the passage."""
    title = section.split(" > ")[-1]
    return text[len(title):].lstrip() if title and text.lower().startswith(title.lower()) and len(text) > len(title) + 40 else text


def _extract(doc: dict) -> None:
    pages, extractor = read_pages(Path(doc["path"]))
    chunks = [(n, s, _without_heading(c, s)) for n, t in enumerate(pages, 1) for s in [section_at(doc["outline"], n)] for c in chunk_page(t)]
    with db.pool().connection() as c, c.cursor() as cur:  # one transaction, so a retry starts clean
        cur.execute("DELETE FROM pages WHERE document_id=%s", (doc["id"],))
        cur.execute("DELETE FROM chunks WHERE document_id=%s", (doc["id"],))
        cur.executemany("INSERT INTO pages VALUES (%s,%s,%s)", [(doc["id"], n, t) for n, t in enumerate(pages, 1)])
        cur.executemany("INSERT INTO chunks (document_id,page_no,seq,section,text,tokens) VALUES (%s,%s,%s,%s,%s,%s)",
                        [(doc["id"], n, i, s, t, int(len(t.split()) * 1.35)) for i, (n, s, t) in enumerate(chunks)])
        cur.execute("UPDATE documents SET extractor=%s WHERE id=%s", (extractor, doc["id"]))


def _embed(doc: dict, batch: int = 32) -> None:
    """Embeds chunks that have no vector yet, so an interrupted book resumes where it stopped."""
    if not doc["ai_enabled"]:
        return
    while todo := db.rows("SELECT id, section, text FROM chunks WHERE document_id=%s AND embedding IS NULL ORDER BY seq LIMIT %s", (doc["id"], batch)):
        # The title and chapter travel with the text. A passage that says "this method" is useless without them.
        vecs = models.embed([f"{doc['title']}\n{t['section']}\n\n{t['text']}" for t in todo])
        with db.pool().connection() as c, c.cursor() as cur:
            cur.executemany("UPDATE chunks SET embedding=%s::halfvec WHERE id=%s", [(v, t["id"]) for v, t in zip(vecs, todo)])


def reprocess_document(doc_id: int) -> None:
    db.rows("UPDATE documents SET stage='added', attempts=0, error=NULL, lease_until=NULL WHERE id=%s", (doc_id,))


def set_ai(collection: str, enabled: bool) -> None:
    """Turning AI off removes what AI produced. It is a deletion, not a hidden flag."""
    db.rows("UPDATE collections SET ai_enabled=%s WHERE name=%s", (enabled, collection))
    if enabled:
        db.rows("UPDATE documents SET stage='added', attempts=0 WHERE collection=%s", (collection,))
    else:
        db.rows("UPDATE chunks SET embedding=NULL WHERE document_id IN (SELECT id FROM documents WHERE collection=%s)", (collection,))
        db.rows("UPDATE documents SET front_embedding=NULL, summary=CASE WHEN type_source='vision' THEN NULL ELSE summary END WHERE collection=%s", (collection,))


def regenerate_embeddings() -> None:
    db.rows("DROP INDEX IF EXISTS chunks_embedding")
    db.rows("DROP INDEX IF EXISTS documents_embedding")
    db.rows("UPDATE chunks SET embedding=NULL")
    db.check_embedding_profile(replace=True)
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
