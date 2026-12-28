"""The ingestion report: what it counts, when it calls the worker stuck, and that it names no book."""
import json
import time

import pytest

from bookhound import db, evals, prompts
from bookhound.ingestion import folders, forecast
from bookhound.ingestion.check import check


@pytest.fixture
def work(library):
    """One book back in the queue for the length of a test."""
    before = db.rows("SELECT id, stage, page_count, lease_until, updated_at, error, failed_stage FROM documents")
    folders.set_state("worker", {"at": time.time(), "doing": "processing"})
    yield db.one("SELECT id FROM documents WHERE title='Practical Retrieval Systems'")["id"]
    for d in before:
        db.rows("UPDATE documents SET stage=%(stage)s, page_count=%(page_count)s, lease_until=%(lease_until)s, updated_at=%(updated_at)s, error=%(error)s, failed_stage=%(failed_stage)s WHERE id=%(id)s", d)


def test_a_finished_library_says_so(library):
    r = forecast.forecast()
    assert r["books"]["waiting"] == 0 and r["books"]["ready"] + r["books"]["failed"] == r["books"]["total"] and r["verdict"].startswith("Done")
    assert r["hours left, about"]["in all"] == 0


def test_a_long_scan_is_work_and_not_a_fault(work):
    db.rows("UPDATE documents SET updated_at = now() - interval '5 hours'")
    db.rows("UPDATE model_calls SET created_at = now() - interval '5 hours'")
    db.rows("UPDATE documents SET stage='identified', lease_until = now() + interval '29 minutes' WHERE id=%s", (work,))
    r = forecast.forecast()
    assert r["verdict"].startswith("Working normally") and r["minutes since the last sign of work"] <= 1 and r["working on"]["book"] == work
    db.rows("UPDATE documents SET lease_until = NULL WHERE id=%s", (work,))
    r = forecast.forecast()
    assert r["verdict"].startswith("Stuck") and r["next"] == ["make server-restart SERVICE=worker"]


def test_a_stopped_worker_and_a_pause_are_told_apart(work):
    db.rows("UPDATE documents SET stage='identified' WHERE id=%s", (work,))
    folders.set_state("worker", {"at": time.time() - 600, "doing": "idle"})
    assert forecast.forecast()["next"] == ["make server-start SERVICE=worker"]
    folders.set_state("paused", True)
    assert forecast.forecast()["verdict"].startswith("Paused")
    folders.set_state("paused", False)


def test_a_scan_is_counted_before_it_is_read(work):
    db.rows("UPDATE documents SET stage='identified' WHERE path LIKE '%%scanned-copy.pdf' OR id=%s", (work,))
    r = forecast.forecast()
    assert r["still to do"]["books that are scans"] == 1 and r["still to do"]["scanned pages"] == 1 and r["books"]["waiting"] == 2


def test_the_report_finds_faults_in_what_was_stored(work):
    good = forecast.forecast()["stored passages"]
    assert good["passages"] and good["word index"]
    lost = db.one("UPDATE chunks SET embedding=NULL WHERE id=(SELECT min(id) FROM chunks WHERE document_id=%s) RETURNING id, (SELECT embedding FROM chunks c WHERE c.id=chunks.id) AS was", (work,))
    assert forecast.forecast()["stored passages"]["ready books with a missing vector"] == good["ready books with a missing vector"] + 1
    db.rows("UPDATE chunks SET embedding=%s WHERE id=%s", (lost["was"], lost["id"]))


def test_no_title_leaves_the_report(work):
    db.rows("UPDATE documents SET stage='failed', failed_stage='identify', error='No text found in this file' WHERE id=%s", (work,))
    db.rows("UPDATE documents SET error='No text found in this file' WHERE stage='failed'")
    r = forecast.forecast()
    assert work in [f["book"] for f in r["failed"]] and not r["next"]  # a file without text fails the same way again
    db.rows("UPDATE documents SET error='The model did not answer' WHERE id=%s", (work,))
    assert "retry-failed" in forecast.forecast()["next"][0]
    whole = json.dumps(r) + forecast.as_text(r) + prompts.get("progress")
    assert not [d["title"] for d in db.rows("SELECT title FROM documents WHERE length(title) > 5") if d["title"] in whole]


def test_a_book_that_lost_text_is_noticed(work):
    assert not check(work)["faults"]
    kept = db.rows("SELECT id, text FROM chunks WHERE document_id=%s", (work,))
    db.rows("UPDATE chunks SET text='gone' WHERE document_id=%s", (work,))
    assert "words kept" in check(work)["faults"]
    for c in kept:
        db.rows("UPDATE chunks SET text=%s WHERE id=%s", (c["text"], c["id"]))


def test_the_ingestion_eval_covers_every_finished_book(library):
    r = evals.ingestion(2)
    assert r["metrics"]["books"] == db.one("SELECT count(*)::int AS n FROM documents WHERE stage='ready'")["n"]
    assert r["metrics"]["average"]["words kept"] > 0.99 and "words kept" not in str(r["failures"])


def test_a_scan_waits_for_the_other_books(work):
    from bookhound.ingestion import ingest
    assert list(ingest.NEXT) == ["identify", "embed", "extract"]
    db.rows("UPDATE documents SET stage='identified', page_count=30, lease_until=NULL WHERE id IN (SELECT id FROM documents ORDER BY id LIMIT 2)")
    scan, other = [d["id"] for d in db.rows("SELECT id FROM documents WHERE stage='identified' ORDER BY id")][:2]
    pages = db.rows("DELETE FROM pages WHERE document_id=%s RETURNING page_no, text", (scan,))
    db.rows("INSERT INTO pages SELECT %s, n, 'text' FROM generate_series(1000, 1010) n", (other,))
    assert ingest.claim("extract")["id"] == other
    db.rows("DELETE FROM pages WHERE document_id=%s AND page_no >= 1000", (other,))
    for p in pages:
        db.rows("INSERT INTO pages VALUES (%s,%s,%s)", (scan, p["page_no"], p["text"]))
    db.rows("UPDATE documents SET attempts=0")
