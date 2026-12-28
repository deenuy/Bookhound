"""One bad file must not stop the library, and nothing may look finished, current or complete when it is not."""
import os
import subprocess
import sys
import time

import pytest

from bookhound import db
from bookhound.ingestion import folders, forecast, ingest, passages

TEXT = "# The Harbour Handbook\n\n" + "The keeper wrote down the weather, the tide and the boats that came in. " * 30


@pytest.fixture
def shelf(library, tmp_path):
    """Three small documents waiting to be read."""
    for name in ("one", "two", "three"):
        (tmp_path / f"{name}.md").write_text(TEXT.replace("Harbour", name))
    ingest.add_documents(tmp_path)
    yield tmp_path
    db.rows("DELETE FROM documents WHERE starts_with(path, %s)", (str(tmp_path),))


def _row(shelf, name="one"):
    return db.one("SELECT * FROM documents WHERE path=%s", (str(shelf / f"{name}.md"),))


def _count(table, id):
    return db.one(f"SELECT count(*)::int AS n FROM {table} WHERE document_id=%s", (id,))["n"]


def test_a_file_that_kills_the_worker_is_left_out_after_three_tries(shelf):
    bad = _row(shelf)["id"]
    folders.set_state("worker", {"at": time.time(), "doing": "processing"})
    advice = forecast.forecast()["next"]  # another test may have left a document that is worth trying again
    db.rows("UPDATE documents SET priority=9 WHERE id=%s", (bad,))
    for _ in range(ingest.MAX_ATTEMPTS):  # taken, and then the process is gone: nothing is written, and the lease runs out
        assert ingest.leave_out_stoppers() == 0
        assert ingest.claim("identify")["id"] == bad
        db.rows("UPDATE documents SET lease_until = now() - interval '1 second' WHERE id=%s", (bad,))
    ingest.process_documents()
    d = _row(shelf)
    assert (d["stage"], d["failed_stage"], d["lease_until"]) == ("failed", "identify", None) and "stopped the worker" in d["error"]
    assert forecast.forecast()["next"] == advice  # trying this one again would only stop the worker again
    assert ingest.cover_path(bad).exists()  # it is still on the shelf
    assert _row(shelf, "two")["stage"] == _row(shelf, "three")["stage"] == "ready"


def test_a_book_in_work_is_not_taken_for_a_lost_one(shelf):
    db.rows("UPDATE documents SET attempts=3, lease_until = now() + interval '20 minutes' WHERE id=%s", (_row(shelf)["id"],))
    assert ingest.leave_out_stoppers() == 0 and _row(shelf)["stage"] == "added"


@pytest.mark.parametrize("hang", ["time.sleep(60)", "re.match(r'(a+)+$', 'a' * 60 + 'b')"], ids=["waiting", "holding the lock of every thread"])
def test_a_file_that_never_ends_ends_the_process(hang):
    start = time.monotonic()
    r = subprocess.run([sys.executable, "-c", f"import re, time\nfrom bookhound import lifecycle\nwith lifecycle.guarded(1):\n    {hang}"], capture_output=True, text=True, timeout=40, env=os.environ)
    assert r.returncode == 1 and "Timeout" in r.stderr and time.monotonic() - start < 30


def test_slow_work_that_shows_signs_of_life_goes_on():
    code = "import time\nfrom bookhound import lifecycle\nwith lifecycle.guarded(1):\n    for _ in range(4):\n        time.sleep(0.5); lifecycle.alive()\ntime.sleep(1.5)\nprint('done')"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=40, env=os.environ)
    assert r.returncode == 0 and r.stdout.strip() == "done"


def test_only_the_worker_is_guarded_and_every_step_shows_life(shelf, monkeypatch):
    seen = []
    monkeypatch.setattr(ingest.lifecycle, "alive", lambda: seen.append(ingest.lifecycle._silence))
    db.rows("DELETE FROM model_calls WHERE purpose IN ('plan','reflect','write','verify')")
    ingest.run_stage("identify", ingest.claim("identify") | {"background": True})
    assert len(seen) >= 5 and set(seen) == {ingest.SILENT}
    seen.clear()
    ingest.run_stage("identify", ingest.claim("identify"))
    assert seen and set(seen) == {None}


def test_a_book_with_something_missing_says_so_and_can_still_be_searched(shelf, monkeypatch):
    monkeypatch.setattr(ingest, "check", lambda id, ai: {"shares": {"words kept": 0.5}, "passages": 3, "faults": ["words kept"]})
    ingest.process_documents()
    d = _row(shelf)
    assert d["stage"] == "ready" and d["faults"] == ["words kept"]
    assert {"book": d["id"], "faults": ["words kept"]} in forecast.forecast()["ready but incomplete"]
    assert f"book {d['id']} is ready but not complete: words kept" in forecast.as_text(forecast.forecast())
    assert d["id"] in {x["id"] for x in folders.progress("me")["incomplete"]}
    db.rows("UPDATE collections SET members='{lawyer}' WHERE name=%s", (d["collection"],))
    try:
        assert d["id"] not in {x["id"] for x in folders.progress("me")["incomplete"]}  # not even its title, to a reader who may not open it
    finally:
        db.rows("UPDATE collections SET members='{}' WHERE name=%s", (d["collection"],))
    monkeypatch.undo()
    ingest.reprocess_document(d["id"])
    ingest.process_documents()
    assert _row(shelf)["faults"] == []


def test_reading_again_replaces_and_never_adds(shelf):
    ingest.process_documents()
    before = _row(shelf)
    n, books = {t: _count(t, before["id"]) for t in ("pages", "chunks")}, db.one("SELECT count(*) AS n FROM documents")["n"]
    assert before["read_version"] == passages.READ_VERSION and n["chunks"]
    assert before["id"] not in {r["id"] for r in db.rows("SELECT id FROM documents WHERE stage='identified'")}
    db.rows("UPDATE documents SET read_version=NULL WHERE id=%s", (before["id"],))
    assert forecast.forecast()["read by an older version"] == 1
    assert ingest.read_outdated_again() == 1 and _row(shelf)["stage"] == "identified"
    assert _count("chunks", before["id"]) == n["chunks"]  # the old passages can be found until the new ones take their place
    ingest.process_documents()
    ingest.reprocess_document(before["id"])
    ingest.process_documents()
    after = _row(shelf)
    assert {t: _count(t, before["id"]) for t in n} == n and db.one("SELECT count(*) AS n FROM documents")["n"] == books
    assert all(after[k] == before[k] for k in ("id", "title", "authors", "doc_type", "summary", "read_version", "stage"))
    assert db.one("SELECT count(*) AS n FROM chunks WHERE document_id=%s AND embedding IS NULL", (before["id"],))["n"] == 0


def test_a_book_in_work_is_not_queued_twice(shelf):
    ingest.process_documents()
    db.rows("UPDATE documents SET read_version=1, stage='extracted', lease_until = now() + interval '20 minutes' WHERE id=%s", (_row(shelf)["id"],))
    assert ingest.read_outdated_again() == 0


def test_files_of_another_kind_are_counted(library, tmp_path):
    for name in ("talk.pptx", "talk 2.PPTX", "sheet.xlsx", "photo.png", ".hidden.docx"):
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "note.md").write_text(TEXT)
    assert ingest.add_documents(tmp_path)["skipped"] == {"pptx": 2, "xlsx": 1, "other": 1}
    folders.add_folder(str(tmp_path))
    while folders.scan_due_folder():
        pass
    assert next(f["skipped"] for f in folders.progress("me")["folders"] if f["path"] == str(tmp_path.resolve())) == {"pptx": 2, "xlsx": 1, "other": 1}
    r = forecast.forecast()
    assert list(r["files not read"].items())[0] == ("pptx", 2) and "Not read     2 pptx, 1 xlsx, 1 other" in forecast.as_text(r)
    folders.remove_folder(str(tmp_path.resolve()))
    assert not db.one("SELECT 1 AS x FROM app_state WHERE key LIKE 'skipped:%%' AND key LIKE %s", (f"%{tmp_path.name}",))


def test_a_template_never_becomes_the_title_or_the_author(tmp_path):
    from bookhound.ingestion.extract import Front, unscramble
    from bookhound.ingestion.identify import rules, split_authors
    assert split_authors("AUTHOR NAMES HERE") == split_authors("Author") == []
    assert split_authors("Ada Poe | Sam Roe  |Kim Doe") == ["Ada Poe", "Sam Roe", "Kim Doe"]
    assert split_authors("Hope Name, Ann Title") == ["Hope Name", "Ann Title"]  # a real person can be called that
    assert unscramble("GarcÃ\x00a") == "García" and unscramble("García") == "García" and unscramble("Ãrea") == "Ãrea"
    pages = ["Deep Learning Shelf Systems by Ada Poe", "Copyright 2024"]
    def found(**f): return rules({"front": Front(300, pages, **f), "path": tmp_path / "Deep Learning Shelf Systems - Ada Poe.pdf"})["found"]
    assert found(meta_title="Title", meta_author="Author")["title"] == "Deep Learning Shelf Systems"
    d = found(headline="Learning")  # one word of the cover is far larger than the rest
    assert (d["title"], d["authors"]) == ("Deep Learning Shelf Systems", ["Ada Poe"])
    assert found(headline="Another Name")["title"] == "Another Name"


def test_the_add_page_says_how_long_and_why_it_waits(shelf):
    folders.set_state("hours_left", {"at": time.time(), "hours": 2.5})
    db.rows("UPDATE documents SET stage='identified' WHERE stage='added'")
    db.rows("DELETE FROM model_calls WHERE purpose IN ('plan','reflect','write','verify')")
    seen = folders.progress("local")
    assert (seen["eta_seconds"], seen["making_room"]) == (9000, False)
    folders.set_state("hours_left", {"at": time.time() - 86400, "hours": 2.5})
    assert folders.progress("local")["eta_seconds"] is None  # an old estimate is worse than none
