"""Upload batches follow their files through the real pipeline: one ready, one already in the library, one that fails."""
import hashlib
import uuid

from bookhound import db
from bookhound.config import settings
from bookhound.ingestion import folders, ingest

TEXT = b"Bookhound keeps a notice for each upload. This sentence makes the file long enough to be read as one passage of text."
SECOND = b"A second upload, with its own words, so that no other test in this file has the same bytes and the same content hash."
BROKEN = b"%PDF-1.4 this is not a real document"


def arrive(user: str, batch: str, n: int, name: str, content: bytes) -> int:
    """What the Node api does when a file is saved: the file, the batch notice and the file row."""
    folder = settings().data_dir.expanduser() / "added"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(content)
    sha = hashlib.sha256(content).hexdigest()
    notice = db.one("INSERT INTO notices (user_id, kind, dedupe_key, sealed) VALUES (%s, 'upload', %s, false) "
                    "ON CONFLICT (user_id, dedupe_key) DO UPDATE SET updated_at = now() RETURNING id", (user, f"upload:{batch}"))
    db.rows("INSERT INTO upload_files (notice_id, n, name, sha256) VALUES (%s, %s, %s, %s)", (notice["id"], n, name, sha))
    db.rows("SELECT upload_duplicate(%s, d.id) FROM documents d WHERE d.sha256 = %s LIMIT 1", (sha, sha))
    return notice["id"]


def files_of(notice_id: int) -> dict[str, dict]:
    return {r["name"]: r for r in db.rows("SELECT name, state, reason, document_id FROM upload_files WHERE notice_id = %s", (notice_id,))}


def test_one_file_becomes_ready_and_the_batch_is_unread_again(library):
    nid = arrive("reader-one", str(uuid.uuid4()), 1, "one-file.txt", TEXT)
    db.rows("UPDATE notices SET read_at = now(), sealed = true WHERE id = %s", (nid,))  # seen, and the browser has sent its last file
    folders.uploads_arrived()
    while folders.scan_due_folder():  # the worker does this between documents
        pass
    ingest.process_documents()
    f = files_of(nid)["one-file.txt"]
    assert f["state"] == "ready" and f["document_id"] is not None
    assert db.one("SELECT read_at FROM notices WHERE id = %s", (nid,))["read_at"] is None  # finished, so it is news again


def test_batch_with_a_duplicate_and_a_broken_file(library):
    batch = str(uuid.uuid4())
    user = "reader-batch"
    first = arrive(user, batch, 1, "copy-a.txt", SECOND)
    arrive(user, batch, 2, "copy-b.txt", SECOND)  # the same bytes under another name
    arrive(user, batch, 3, "broken.pdf", BROKEN)
    db.rows("UPDATE notices SET sealed = true WHERE id = %s", (first,))
    folders.uploads_arrived()
    while folders.scan_due_folder():
        pass
    for _ in range(3):  # a failed stage waits 20 seconds before it may be tried again, which a test does not need to wait for
        db.rows("UPDATE documents SET lease_until = NULL WHERE stage <> 'ready'")
        ingest.process_documents()
    files = files_of(first)
    assert files["copy-a.txt"]["state"] == "ready"
    assert files["copy-b.txt"]["state"] == "already"
    assert files["broken.pdf"]["state"] == "failed" and files["broken.pdf"]["reason"] in {"identify", "extract", "other"}
    assert files["copy-a.txt"]["document_id"] == files["copy-b.txt"]["document_id"]


def test_a_book_the_pipeline_finishes_is_marked_once_for_its_readers(library):
    """The pipeline only marks a book for announcing. A later read of the same book does not mark it again."""
    third = b"A third upload, with words of its own, so that the mark is set on this book and on no other in this file."
    nid = arrive("reader-mark", str(uuid.uuid4()), 1, "marked.txt", third)
    folders.uploads_arrived()
    while folders.scan_due_folder():
        pass
    ingest.process_documents()
    doc_id = files_of(nid)["marked.txt"]["document_id"]
    assert db.one("SELECT stage, announced FROM documents WHERE id = %s", (doc_id,)) == {"stage": "ready", "announced": False}
    db.rows("UPDATE documents SET announced = true WHERE id = %s", (doc_id,))  # the scheduler has told the readers
    db.rows("UPDATE documents SET stage = 'identified' WHERE id = %s", (doc_id,))  # read again, as after an update to the reader
    db.rows("UPDATE documents SET stage = 'ready' WHERE id = %s", (doc_id,))
    assert db.one("SELECT announced FROM documents WHERE id = %s", (doc_id,))["announced"] is True
