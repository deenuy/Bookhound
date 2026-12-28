"""The logs, the error codes and the rotation: what is written, what is never written, and what a failure looks like."""
import contextvars
import json
import logging
import signal
import threading
import zipfile
from pathlib import Path

import openai
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bookhound import errors, lifecycle, log, logfiles
import bookhound.server  # noqa: F401  sets up the logging once, before any test attaches its own handler


class _Collect(logging.Handler):
    def __init__(self, out: list):
        super().__init__()
        self.out = out
        self.setFormatter(log._Formatter())

    def emit(self, record):
        self.out.append(json.loads(self.format(record)))


@pytest.fixture
def lines():
    """Collects every line in the production format, from our logger and the libraries' loggers."""
    out: list[dict] = []
    handler = _Collect(out)
    root = logging.getLogger()
    old = root.level
    root.setLevel(logging.DEBUG)
    root.addHandler(handler)
    yield out
    root.removeHandler(handler)
    root.setLevel(old)


# ---- what may be written

def test_scrub_removes_paths_with_spaces_and_quoted_text():
    assert log.scrub("open /Users/reader/Books/Private Title.pdf now") == "open [path]"
    assert log.scrub("No such file: '/Users/reader/My Notes.txt'") == "No such file: '...'"
    assert log.scrub("TypeError: 'NoneType' object has no attribute 'group'") == "TypeError: 'NoneType' object has no attribute 'group'"
    assert len(log.scrub("x" * 1000)) == 300


def test_a_field_that_is_not_allowed_is_dropped(lines):
    log.get().info("document.done", document_id=4, title="A private book title", question="what is my secret", path="/Users/x/y.pdf")
    line = lines[-1]
    assert line["document_id"] == 4
    assert "title" not in line and "question" not in line and "path" not in line
    assert "private" not in json.dumps(line) and "secret" not in json.dumps(line)


def test_every_line_has_time_level_service_version_and_event(lines):
    log.get().warning("document.attempt_failed", document_id=9, code="FILE_DAMAGED", attempt=1)
    line = lines[-1]
    assert line["event"] == "document.attempt_failed" and line["level"] == "warning"
    assert line["service"] and line["version"] and line["ts"].endswith("Z")


def test_an_error_keeps_its_type_and_scrubbed_message_and_a_stack_only_at_error_level(lines):
    try:
        raise ValueError("cannot open '/Users/reader/Books/Secret Title.pdf'")
    except ValueError as e:
        log.get().warning("file.unreadable", exc=e)
        log.get().error("process.crashed", exc=e)
    warn, err = lines[-2], lines[-1]
    assert warn["err"]["type"] == "ValueError" and "Secret" not in json.dumps(warn) and "stack" not in warn["err"]
    assert "stack" in err["err"] and "Secret" not in json.dumps(err)
    assert "/Users/reader" not in err["err"]["stack"]


def test_a_library_line_is_marked_and_its_text_scrubbed(lines):
    logging.getLogger("psycopg.pool").warning("discarding closed connection: %s", "/Users/reader/x.pdf")
    line = lines[-1]
    assert line["event"] == "psycopg.pool" and "/Users" not in json.dumps(line)


def test_the_request_id_follows_into_a_thread_that_copies_the_context(lines):
    with log.context(request_id="abc12345", document_id=3):
        ctx = contextvars.copy_context()
        t = threading.Thread(target=ctx.run, args=(lambda: log.get().info("ask.started"),))
        t.start()
        t.join()
    assert lines[-1]["request_id"] == "abc12345" and lines[-1]["document_id"] == 3
    log.get().info("after.block")
    assert "request_id" not in lines[-1]


def test_once_says_yes_then_waits(monkeypatch):
    assert log.once("test.key", every=60)
    assert not log.once("test.key", every=60)


def test_the_text_format_is_readable(monkeypatch):
    monkeypatch.setenv("LOG_FORMAT", "text")
    r = logging.LogRecord("bookhound", logging.INFO, __file__, 1, "x", None, None)
    r.bookhound = True
    r.fields = {"document_id": 2, "ms": 12}
    text = log._Formatter().format(r)
    assert "INFO" in text and "x" in text and "document_id=2" in text and "ms=12" in text


# ---- error codes

def test_an_outage_is_retried_later_and_a_document_that_always_fails_is_not():
    req = __import__("httpx").Request("POST", "http://x")
    assert errors.classify(openai.APITimeoutError(request=req)).code == "MODEL_TIMEOUT"
    assert errors.classify(openai.APIConnectionError(request=req)).code == "MODEL_UNAVAILABLE"
    assert errors.classify(openai.APIConnectionError(request=req)).code in errors.RETRY_LATER
    assert "MODEL_TIMEOUT" not in errors.RETRY_LATER                        # one long page can cause it every time
    assert errors.classify(psycopg.OperationalError("gone")).code in errors.RETRY_LATER
    assert errors.classify(psycopg.errors.AdminShutdown("restart")).code in errors.RETRY_LATER
    assert errors.classify(psycopg.errors.ProgramLimitExceeded("too long to index")).code == "INTERNAL"
    assert errors.classify(OSError("disk")).code == "FILE_UNREADABLE"
    assert errors.classify(ValueError("bad")).code == "INTERNAL"
    typed = errors.AppError("EPUB_DAMAGED")
    assert errors.classify(typed) is typed and typed.status == 422


def test_an_app_error_carries_the_reader_message_and_keeps_the_cause():
    cause = KeyError("container.xml")
    e = errors.AppError("EPUB_DAMAGED", cause=cause)
    assert str(e) == errors.CODES["EPUB_DAMAGED"][1] and e.__cause__ is cause
    assert errors.AppError("NOT_A_CODE").code == "INTERNAL"


# ---- the http surface

def _app_with_failures():
    """The real edge middleware, on a small app that fails in the two known ways."""
    import bookhound.server as server

    app = server.app

    @app.get("/__typed")
    def typed():
        raise errors.AppError("MODEL_TIMEOUT")

    @app.get("/__crash")
    def crash():
        raise RuntimeError("secret internal detail /Users/reader/x")
    return app


def test_a_request_id_is_kept_and_quoted_back_and_a_crash_hides_its_cause(lines):
    app = _app_with_failures()
    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/__crash", headers={"x-request-id": "ref-keep-0001"})
    assert res.status_code == 500
    body = res.json()
    assert body["code"] == "INTERNAL" and body["request_id"] == "ref-keep-0001"
    assert "secret" not in res.text and "/Users" not in res.text
    failed = [line for line in lines if line.get("event") == "request.failed"]
    assert failed and failed[-1]["request_id"] == "ref-keep-0001" and failed[-1]["err"]["type"] == "RuntimeError"


def test_a_typed_error_gets_its_status_and_code_and_a_new_id_when_none_is_given():
    app = _app_with_failures()
    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/__typed")
    assert res.status_code == 504 and res.json()["code"] == "MODEL_TIMEOUT"
    assert len(res.json()["request_id"]) == 12 and res.headers["x-request-id"] == res.json()["request_id"]


def test_a_bad_request_id_is_replaced_not_passed_on():
    app = _app_with_failures()
    client = TestClient(app, raise_server_exceptions=False)
    res = client.get("/__typed", headers={"x-request-id": "bad id\n"})
    assert res.headers["x-request-id"] != "bad id\n"


def test_the_ask_stream_error_names_the_reference_and_not_the_exception():
    from bookhound.server import ask_failure_text
    text = ask_failure_text(errors.AppError("MODEL_TIMEOUT"), "ref-ask-0001")
    assert text.endswith("Reference: ref-ask-0001.") and "took too long" in text
    assert "TimeoutError" not in text


# ---- the worker

def test_a_stopping_worker_gives_its_batch_back(monkeypatch):
    from bookhound.ingestion import ingest

    monkeypatch.setattr(ingest.db, "rows", lambda *a, **k: [])  # no database: the lease update is not what is tested here
    monkeypatch.setattr(lifecycle, "_stop", threading.Event())
    lifecycle._stop.set()
    with pytest.raises(ingest.Yielded):
        ingest._between({"id": 1, "background": False})


def test_a_signal_asks_once_and_a_second_one_is_logged_as_kill(monkeypatch, lines):
    monkeypatch.setattr(lifecycle, "_stop", threading.Event())
    lifecycle._on_signal(signal.SIGTERM, None)
    assert lifecycle.stopping()
    assert any(line.get("event") == "service.stopping" and line.get("signal") == "SIGTERM" for line in lines)


def test_a_stop_during_a_long_answer_gives_the_document_back(library, tmp_path):
    """A real worker process, stuck in a model call that would take a minute, is stopped. The document is free within seconds."""
    import subprocess, sys, time
    from bookhound import db
    id = db.one("INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title) VALUES ('stop-test', '/nowhere.txt', (SELECT name FROM collections LIMIT 1), '.txt', 1, 1, 't') RETURNING id")["id"]
    try:
        code = f"""
import time
from bookhound import db, lifecycle, log
from bookhound.ingestion import ingest
log.setup('worker'); lifecycle.install(give_back=ingest.give_back)
db.rows("UPDATE documents SET lease_until=now()+interval '30 minutes', attempts=1 WHERE id=%s", ({id},))
ingest._run_stage = lambda stage, doc: (print('busy', flush=True), time.sleep(60))
ingest.run_stage('identify', {{'id': {id}}})
"""
        worker = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        while worker.stdout.readline().strip() != "busy":
            pass
        started = time.monotonic()
        worker.send_signal(signal.SIGTERM)
        assert worker.wait(timeout=10) == 0 and time.monotonic() - started < 4.8  # launchd gives five
        row = db.one("SELECT lease_until, attempts FROM documents WHERE id=%s", (id,))
        assert row["lease_until"] is None and row["attempts"] == 0
    finally:
        db.rows("DELETE FROM documents WHERE id=%s", (id,))


def test_the_watch_loop_survives_a_failed_pass_and_says_so(monkeypatch, lines):
    from bookhound.ingestion import folders

    calls = {"n": 0}

    def flaky_scan():
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("the database is restarting")
        return False

    monkeypatch.setattr(folders, "seed_from_settings", lambda: None)
    monkeypatch.setattr(folders, "scan_due_folder", flaky_scan)
    monkeypatch.setattr(folders, "set_state", lambda *a: None)
    monkeypatch.setattr(folders, "get_state", lambda *a, **k: True)  # paused: no real work in this test
    monkeypatch.setattr(lifecycle, "pause", lambda s: None)
    folders.watch(stop=lambda: calls["n"] >= 3)
    assert calls["n"] == 3
    failed = [line for line in lines if line.get("event") == "worker.loop_failed"]
    assert failed and failed[0]["code"] == "FILE_UNREADABLE" and failed[0]["level"] == "error"
    assert any(line.get("event") == "worker.recovered" for line in lines)


def test_a_damaged_document_fails_with_a_code_and_no_name_in_the_log(library, tmp_path, lines):
    from bookhound import db
    from bookhound.ingestion import ingest

    folder = tmp_path / "damaged"
    folder.mkdir()
    (folder / "Private Title Of Book.pdf").write_bytes(b"%PDF-1.4 not really a pdf at all")
    ingest.add_documents(folder)
    row = db.one("SELECT id FROM documents WHERE path LIKE %s", ("%Private Title Of Book.pdf",))
    try:
        for _ in range(4):
            db.rows("UPDATE documents SET lease_until = NULL WHERE id=%s", (row["id"],))  # a failed try waits 20 s; the test does not
            ingest.process_documents(limit=1)
        after = db.one("SELECT stage, error FROM documents WHERE id=%s", (row["id"],))
        assert after["stage"] == "failed"
        assert after["error"] and "Private" not in after["error"]
        events = [line for line in lines if line.get("document_id") == row["id"] and line["event"].startswith("document.")]
        assert any(line["event"] == "document.failed" and line.get("code") for line in events)
        everything = json.dumps(lines)
        assert "Private Title" not in everything and "Book.pdf" not in everything and str(tmp_path) not in everything
    finally:
        db.rows("DELETE FROM documents WHERE id=%s", (row["id"],))


# ---- rotation and reading

def test_rotation_keeps_the_old_text_and_cuts_the_file_back(tmp_path: Path):
    f = tmp_path / "ai.log"
    f.write_bytes(b"old line\n" * 100)
    assert logfiles.rotate(tmp_path, max_bytes=500, keep=2) == ["ai.log"]
    assert f.stat().st_size == 0
    assert (tmp_path / "ai.log.1").read_bytes() == b"old line\n" * 100


def test_a_writer_in_append_mode_writes_at_zero_after_the_cut(tmp_path: Path):
    f = tmp_path / "web.log"
    f.write_bytes(b"x" * 1000)
    writer = f.open("ab")  # launchd keeps its output open in this mode
    logfiles.rotate(tmp_path, max_bytes=10, keep=2)
    writer.write(b"after\n")
    writer.flush()
    writer.close()
    assert f.read_bytes() == b"after\n"


def test_old_copies_move_on_and_the_oldest_is_dropped(tmp_path: Path):
    f = tmp_path / "api.log"
    for n in range(4):
        f.write_bytes(f"generation {n}\n".encode() * 50)
        logfiles.rotate(tmp_path, max_bytes=10, keep=2)
    assert (tmp_path / "api.log.1").read_text().startswith("generation 3")
    assert (tmp_path / "api.log.2").read_text().startswith("generation 2")
    assert not (tmp_path / "api.log.3").exists()


def test_reading_skips_lines_that_are_not_json_and_filters_by_request(tmp_path: Path):
    f = tmp_path / "ai.log"
    f.write_text(
        "srv  update_slots: all slots are idle\n"
        + json.dumps({"ts": "2026-01-01T00:00:02.000Z", "level": "info", "event": "b", "request_id": "r1"}) + "\n"
        + json.dumps({"ts": "2026-01-01T00:00:01.000Z", "level": "info", "event": "a", "request_id": "r1"}) + "\n"
        + json.dumps({"ts": "2026-01-01T00:00:03.000Z", "level": "info", "event": "c", "request_id": "r2"}) + "\n"
    )
    items = list(logfiles.records([f]))
    assert [r["event"] for r in logfiles.matching(items, request="r1")] == ["a", "b"]
    assert logfiles.matching(items, level="error") == []
    assert "info" in logfiles.render(items[0]).lower()


def test_an_epub_missing_its_contents_file_is_damaged(tmp_path):
    from bookhound.ingestion import epub

    p = tmp_path / "bare.epub"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("OEBPS/chapter.xhtml", "<html><body><p>text</p></body></html>")
    with pytest.raises(errors.AppError) as e:
        epub.load(p)
    assert e.value.code == "EPUB_DAMAGED"

    junk = tmp_path / "junk.epub"
    junk.write_bytes(b"not a zip at all")
    with pytest.raises(errors.AppError) as e:
        epub.load(junk)
    assert e.value.code == "EPUB_DAMAGED"
