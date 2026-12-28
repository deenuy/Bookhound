"""The log search: files to OpenSearch, and back. Most tests use a fake OpenSearch with the same HTTP shapes, so they run
in CI with no server. The tests at the end run against a real OpenSearch when OPENSEARCH_TEST_URL is set, and skip otherwise."""
import fnmatch
import hashlib
import json
import os
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from bookhound import log
from bookhound.logsearch import shipper as sh
from bookhound.logsearch import store as S

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
TODAY = NOW.date()


def line(ts: str, event: str = "document.stage_done", service: str = "worker", **fields) -> str:
    """A made-up log line in the shape the services write. Nothing here is a real log."""
    return json.dumps({"ts": ts, "level": "info", "service": service, "version": "0.4.0", "event": event, **fields}, ensure_ascii=False)


def stamp(day: date, minute: int = 0) -> str:
    return f"{day.isoformat()}T10:{minute:02d}:00.000Z"


class FakeOpenSearch:
    """Keeps indices in memory and answers the few endpoints the store uses. `down` makes every call fail to connect."""

    def __init__(self):
        self.indices: dict[str, dict[str, dict]] = {}
        self.mappings: dict[str, dict] = {}
        self.down = False
        self.bulk_calls = 0
        self.fail_next_bulk = False

    def client(self) -> httpx.Client:
        return httpx.Client(base_url="http://fake", transport=httpx.MockTransport(self.handle))

    def handle(self, req: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused", request=req)
        path, method = req.url.path, req.method
        if method == "GET" and path == "/":
            return httpx.Response(200, json={"version": {"number": "3.10.1"}})
        if method == "PUT" and path == "/_index_template/bookhound-logs":
            return httpx.Response(200, json={"acknowledged": True})
        if method == "PUT" and path.count("/") == 1:
            name = path[1:]
            if name in self.indices:
                return httpx.Response(400, json={"error": {"type": "resource_already_exists_exception"}})
            self.indices[name] = {}
            self.mappings[name] = json.loads(req.content)
            return httpx.Response(200, json={"acknowledged": True})
        if method == "POST" and path == "/_bulk":
            self.bulk_calls += 1
            if self.fail_next_bulk:
                self.fail_next_bulk = False
                return httpx.Response(500, json={})
            return self.bulk(req.content.decode())
        if method == "GET" and path.startswith("/_cat/indices/"):
            pattern = path.removeprefix("/_cat/indices/")
            return httpx.Response(200, json=[{"index": n} for n in self.indices if fnmatch.fnmatch(n, pattern)])
        if method == "DELETE" and path.count("/") == 1:
            name = path[1:]
            if name not in self.indices:
                return httpx.Response(404, json={})
            del self.indices[name]
            return httpx.Response(200, json={"acknowledged": True})
        return httpx.Response(404, json={"error": f"no fake for {method} {path}"})

    def bulk(self, body: str) -> httpx.Response:
        items, errors = [], False
        lines = body.strip("\n").split("\n")
        for head, doc in zip(lines[0::2], lines[1::2]):
            action = json.loads(head)["index"]
            data = json.loads(doc)
            if action["_index"] not in self.indices:  # as a real cluster with auto-creation off: the index must exist
                items.append({"index": {"status": 404, "error": {"type": "index_not_found_exception"}}})
                errors = True
                continue
            index = self.indices[action["_index"]]
            # A field of the wrong type is refused, as the real mapping refuses it, and nothing else in the batch is affected.
            if "status" in data and not isinstance(data["status"], int):
                items.append({"index": {"status": 400, "error": {"type": "mapper_parsing_exception"}}})
                errors = True
                continue
            index[action["_id"]] = data
            items.append({"index": {"status": 201, "_id": action["_id"]}})
        return httpx.Response(200, json={"errors": errors, "items": items})

    def docs(self, index: str | None = None) -> list[dict]:
        names = [index] if index else list(self.indices)
        return [d for n in names for d in self.indices.get(n, {}).values()]


@pytest.fixture
def fake():
    return FakeOpenSearch()


@pytest.fixture
def logs(tmp_path: Path) -> Path:
    folder = tmp_path / "logs"
    folder.mkdir()
    return folder


def make(logs: Path, fake: FakeOpenSearch, days: int = 45, state: Path | None = None) -> sh.Shipper:
    store = S.Store("http://fake", client=fake.client())
    return sh.Shipper(logs, state or logs.parent / "state.json", store, days)


def write(path: Path, *lines: str, end_newline: bool = True) -> None:
    text = "\n".join(lines) + ("\n" if end_newline and lines else "")
    with path.open("a", encoding="utf-8") as f:
        f.write(text)


def sent_events(fake: FakeOpenSearch) -> list[str]:
    return sorted(d.get("detail") or d.get("event") for d in fake.docs())


# ---- what a line becomes

def test_each_line_has_the_hash_of_its_bytes_as_id():
    raw = line(stamp(TODAY), request_id="3f9a1c0be247").encode()
    status, (index, doc_id, doc) = sh.json_doc(raw, S.oldest_kept(TODAY, 45), "worker", 0)
    assert status == "ok" and doc_id == hashlib.sha256(raw).hexdigest() == doc["id"]
    assert index == f"bookhound-logs-{TODAY:%Y.%m.%d}"


def test_only_listed_fields_are_kept():
    raw = line(stamp(TODAY), title="A private title", request_id="abc", password="x").encode()
    _, (_, _, doc) = sh.json_doc(raw, S.oldest_kept(TODAY, 45), "worker", 0)
    assert "title" not in doc and "password" not in doc
    assert doc["request_id"] == "abc"


def test_error_keeps_only_type_message_and_stack():
    raw = line(stamp(TODAY), err={"type": "ValueError", "message": "bad", "stack": "File x", "extra": "no"}).encode()
    _, (_, _, doc) = sh.json_doc(raw, S.oldest_kept(TODAY, 45), "worker", 0)
    assert doc["err"] == {"type": "ValueError", "message": "bad", "stack": "File x"}


def test_every_field_the_services_may_write_is_in_the_template():
    # The template must list every field of the logging allow-list, or a field would be written and never searchable.
    assert log.FIELDS <= S.PROPERTIES
    assert {"err", "event", "detail", "ts", "level", "service", "version", "id"} <= S.PROPERTIES


def test_a_json_line_without_a_usable_time_is_bad():
    first = S.oldest_kept(TODAY, 45)
    assert sh.json_doc(b'{"event": "x"}', first, "worker", 0)[0] == "bad"
    assert sh.json_doc(b'{"ts": "nope", "event": "x"}', first, "worker", 0)[0] == "bad"
    assert sh.json_doc(b"[1, 2]", first, "worker", 0)[0] == "bad"


def test_the_day_is_the_utc_day_of_the_line():
    yesterday_late = line("2026-12-27T23:59:59.999Z")
    _, (index, _, _) = sh.json_doc(yesterday_late.encode(), S.oldest_kept(TODAY, 45), "worker", 0)
    assert index == "bookhound-logs-2026.12.27"


# ---- the files: follow, rotate, half lines, restart

def test_first_run_sends_every_complete_line_and_nothing_else(logs, fake):
    write(logs / "worker.log", line(stamp(TODAY, 1)), line(stamp(TODAY, 2)))
    write(logs / "web.log", line(stamp(TODAY, 3), service="web"))
    write(logs / "ollama.log", line(stamp(TODAY, 4), service="ollama"))
    ship = make(logs, fake)
    status = ship.cycle(NOW)
    assert status["totals"]["accepted"] == 4  # every source is read, so the web and ollama lines are sent too
    assert status["pending_bytes"] == 0 and status["last_error"] is None
    assert len(fake.docs()) == 4


def test_a_half_written_last_line_waits_for_its_newline(logs, fake):
    write(logs / "api.log", line(stamp(TODAY, 1), service="api"))
    write(logs / "api.log", line(stamp(TODAY, 2), service="api")[:40], end_newline=False)
    ship = make(logs, fake)
    ship.cycle(NOW)
    assert len(fake.docs()) == 1
    write(logs / "api.log", line(stamp(TODAY, 2), service="api")[40:], "")  # the rest of it arrives
    ship.cycle(NOW)
    assert len(fake.docs()) == 2


def test_a_restart_resumes_from_the_saved_place(logs, fake):
    write(logs / "ai.log", line(stamp(TODAY, 1), service="ai"))
    make(logs, fake).cycle(NOW)
    before = fake.bulk_calls
    write(logs / "ai.log", line(stamp(TODAY, 2), service="ai"))
    make(logs, fake).cycle(NOW)  # a new process reads the state file
    assert fake.bulk_calls == before + 1 and len(fake.docs()) == 2


def test_an_outage_keeps_the_place_and_catches_up(logs, fake):
    write(logs / "worker.log", line(stamp(TODAY, 1)))
    ship = make(logs, fake)
    fake.down = True
    status = ship.cycle(NOW)
    assert status["last_error"]["code"] == "opensearch_unreachable"
    assert status["pending_bytes"] > 0 and status["pending_since"]
    write(logs / "worker.log", line(stamp(TODAY, 2)))
    fake.down = False
    status = ship.cycle(NOW + timedelta(seconds=5))
    assert status["last_error"] is None and status["pending_bytes"] == 0 and status["pending_since"] is None
    assert len(fake.docs()) == 2


def test_a_send_that_is_repeated_never_makes_a_duplicate(logs, fake):
    # The worst case of at least once: the batch is accepted, then the place is lost. The next run sends it again.
    write(logs / "worker.log", line(stamp(TODAY, 1)), line(stamp(TODAY, 2)))
    make(logs, fake).cycle(NOW)
    (logs.parent / "state.json").unlink()
    make(logs, fake).cycle(NOW)
    assert list(fake.indices) == [f"bookhound-logs-{TODAY:%Y.%m.%d}"]  # every line in the day's own index
    assert len(fake.docs()) == 2


def test_a_failed_checkpoint_after_a_send_is_sent_again_without_a_copy(logs, fake, monkeypatch):
    write(logs / "worker.log", line(stamp(TODAY, 1)), line(stamp(TODAY, 2)), line(stamp(TODAY, 3)))
    ship = make(logs, fake)
    real = sh.save
    calls = {"n": 0}

    def flaky(path, state):
        calls["n"] += 1
        if fake.bulk_calls and not calls.get("failed"):  # after a batch has been accepted, the place can not be saved
            calls["failed"] = True
            raise OSError("disk full")
        real(path, state)

    monkeypatch.setattr(sh, "save", flaky)
    status = ship.cycle(NOW)  # the batch was accepted, then the place could not be written
    assert status["last_error"]["code"] == "local_file_error" and len(fake.docs()) == 3
    monkeypatch.setattr(sh, "save", real)
    make(logs, fake).cycle(NOW)
    assert len(fake.docs()) == 3


def test_rotation_by_truncation_reads_the_copy_to_its_end_first(logs, fake):
    live = logs / "worker.log"
    write(live, line(stamp(TODAY, 1)), line(stamp(TODAY, 2)))
    ship = make(logs, fake)
    ship.cycle(NOW)
    write(live, line(stamp(TODAY, 3)), line(stamp(TODAY, 4)))  # written, not yet sent when the file is cut back
    (logs / "worker.log.1").write_bytes(live.read_bytes())  # what bookhound.logfiles.rotate does: copy ...
    live.write_bytes(b"")  # ... then cut back
    write(live, line(stamp(TODAY, 5)))
    ship.cycle(NOW + timedelta(seconds=5))
    assert len(fake.docs()) == 5  # lines 3 and 4 came from the copy, line 5 from the new file, nothing twice


def test_a_file_cut_back_and_grown_past_its_old_size_is_still_noticed(logs, fake):
    live = logs / "worker.log"
    write(live, line(stamp(TODAY, 1)))
    ship = make(logs, fake)
    ship.cycle(NOW)
    old = live.read_bytes()
    (logs / "worker.log.1").write_bytes(old + line(stamp(TODAY, 2)).encode() + b"\n")
    live.write_bytes(b"")
    write(live, line(stamp(TODAY, 3)), line(stamp(TODAY, 4)), line(stamp(TODAY, 5)))  # longer than the old file
    ship.cycle(NOW + timedelta(seconds=5))
    assert len(fake.docs()) == 5  # line 2 is only in the copy, so it is read from there before the new file


def test_the_first_run_sends_the_copies_that_are_still_on_disk(logs, fake):
    write(logs / "mcp.log.2", line(stamp(TODAY, 1), service="mcp"))
    write(logs / "mcp.log.1", line(stamp(TODAY - timedelta(days=1), 2), service="mcp"))
    write(logs / "mcp.log", line(stamp(TODAY, 3), service="mcp"))
    make(logs, fake).cycle(NOW)
    assert len(fake.docs()) == 3


# ---- the limit, the mapping and bad lines

def test_a_backfill_does_not_index_lines_older_than_the_limit(logs, fake):
    old = TODAY - timedelta(days=50)
    recent = TODAY - timedelta(days=10)
    write(logs / "api.log", line(stamp(old), service="api", detail="old"), line(stamp(recent), service="api", detail="recent"))
    status = make(logs, fake, days=45).cycle(NOW)
    assert status["totals"]["too_old"] == 1 and status["totals"]["accepted"] == 1
    assert sent_events(fake) == ["recent"]


def test_the_oldest_kept_day_is_today_minus_days_plus_one():
    assert S.oldest_kept(TODAY, 45) == TODAY - timedelta(days=44)
    assert S.oldest_kept(TODAY, 1) == TODAY


def test_a_rejected_document_does_not_stop_the_lines_after_it(logs, fake):
    write(logs / "worker.log", line(stamp(TODAY, 1), status="not a number"), line(stamp(TODAY, 2)))
    status = make(logs, fake).cycle(NOW)
    assert status["totals"]["rejected"] == 1 and status["totals"]["accepted"] == 1
    assert status["pending_bytes"] == 0


def test_a_bad_line_is_counted_and_skipped(logs, fake):
    write(logs / "worker.log", '{"ts": "nope"}', line(stamp(TODAY, 2)))
    status = make(logs, fake).cycle(NOW)
    assert status["sources"]["worker"]["dropped"] == {"bad_json": 1} and status["totals"]["accepted"] == 1


def test_an_index_deleted_while_running_is_made_again_and_nothing_is_lost(logs, fake):
    write(logs / "worker.log", line(stamp(TODAY, 1)))
    ship = make(logs, fake)
    ship.cycle(NOW)
    fake.indices.clear()  # someone removes the day's index
    write(logs / "worker.log", line(stamp(TODAY, 2)))
    status = ship.cycle(NOW + timedelta(seconds=5))
    assert status["totals"]["rejected"] == 0 and status["last_error"] is None
    assert len(fake.docs()) == 1  # the new line is there; the old one was in the index that was removed


def test_the_index_is_made_with_the_mapping_before_its_first_write(logs, fake):
    write(logs / "worker.log", line(stamp(TODAY, 1)))
    make(logs, fake).cycle(NOW)
    name = f"bookhound-logs-{TODAY:%Y.%m.%d}"
    assert fake.mappings[name]["mappings"]["dynamic"] is False
    assert fake.mappings[name]["aliases"] == {"bookhound-logs": {}}
    assert fake.mappings[name]["settings"]["number_of_replicas"] == 0


def test_the_template_file_is_valid_for_one_shard_and_no_replicas():
    body = S.TEMPLATE["template"]
    assert body["settings"]["number_of_shards"] == 1 and body["settings"]["number_of_replicas"] == 0
    assert S.PREFIX == "bookhound-logs" and S.MAPPING["aliases"] == {"bookhound-logs": {}}
    assert "index_patterns" not in S.TEMPLATE and "aliases" not in body
    assert S.TEMPLATE["template"]["mappings"]["dynamic"] is False


# ---- retention: whole daily indices, strict names, nothing else

MALFORMED = ["bookhound-logs-2026.13.01", "bookhound-logs-2026.1.1", "bookhound-logs-2020.01.01.bak", "bookhound-logs-backup",
             "bookhound-logs-2020.01.01-old", "other-2020.01.01", "kb-2020.01.01", "bookhound-logs-2020-01-01"]


def test_expiry_keeps_the_limit_day_and_drops_the_day_before_it():
    names = [S.index_name(TODAY - timedelta(days=44)), S.index_name(TODAY - timedelta(days=45))]
    assert S.expired(names, TODAY, 45) == [S.index_name(TODAY - timedelta(days=45))]


def test_expiry_never_touches_a_name_that_is_not_a_daily_index():
    old = S.index_name(TODAY - timedelta(days=400))
    assert S.expired(MALFORMED + [old, "bookhound-logs-*"], TODAY, 45) == [old]


def test_the_number_of_days_is_a_setting(fake):
    store = S.Store("http://fake", client=fake.client())
    for d in (5, 20, 40):
        store.ensure_index(S.index_name(TODAY - timedelta(days=d)))
    assert store.prune(TODAY, 30) == [S.index_name(TODAY - timedelta(days=40))]


def test_prune_deletes_only_expired_daily_indices(fake):
    store = S.Store("http://fake", client=fake.client())
    for name in [S.index_name(TODAY - timedelta(days=d)) for d in (0, 44, 45, 60)] + MALFORMED:
        fake.indices[name] = {}
    gone = store.prune(TODAY, 45)
    assert sorted(gone) == sorted([S.index_name(TODAY - timedelta(days=45)), S.index_name(TODAY - timedelta(days=60))])
    assert set(fake.indices) == {S.index_name(TODAY), S.index_name(TODAY - timedelta(days=44))} | set(MALFORMED)


def test_delete_refuses_any_name_that_is_not_a_daily_index(fake):
    store = S.Store("http://fake", client=fake.client())
    fake.indices["bookhound-logs-2020.01.01.bak"] = {}
    for bad in ["bookhound-logs-*", "bookhound-logs-2020.01.01.bak", "kb_ca", "bookhound-logs-2020.02.30"]:
        with pytest.raises(ValueError):
            store.delete_daily(bad)
    assert "bookhound-logs-2020.01.01.bak" in fake.indices


def test_a_prune_that_can_not_reach_opensearch_is_recorded_not_raised(logs, fake):
    write(logs / "worker.log", line(stamp(TODAY, 1)))
    ship = make(logs, fake)
    fake.down = True
    ship.cycle(NOW)
    assert ship.state["status"].get("last_prune_at") is not None or ship.state["status"]["last_error"]


def test_the_retention_runs_once_an_hour_and_not_on_every_cycle(logs, fake):
    write(logs / "worker.log", line(stamp(TODAY, 1)))
    ship = make(logs, fake)
    ship.cycle(NOW)
    first = ship.state["status"]["last_prune_at"]
    ship.cycle(NOW + timedelta(minutes=5))
    assert ship.state["status"]["last_prune_at"] == first
    ship.cycle(NOW + timedelta(hours=1, minutes=1))
    assert ship.state["status"]["last_prune_at"] != first


# ---- the real OpenSearch, when a test instance is running

REAL = os.environ.get("OPENSEARCH_TEST_URL")
real_only = pytest.mark.skipif(not REAL, reason="needs a test OpenSearch: set OPENSEARCH_TEST_URL")


@pytest.fixture
def real():
    store = S.Store(REAL)
    made = []
    yield store, made
    for name in made:  # only the indices this test made, by their exact names
        store.delete_daily(name)
    store.known.clear()


@real_only
def test_real_search_finds_a_word_inside_an_upper_case_name(real):
    store, made = real
    name = S.index_name(TODAY)
    made.append(name)
    store.ensure_index(name)
    store.bulk([(name, "real-1", {"ts": stamp(TODAY), "event": "model.failed", "id": "real-1", "detail": "MODEL_TIMEOUT"})])
    import time
    time.sleep(2.5)
    # The word must match inside the upper-case code. Only this test's own line is asked for, since the index may hold others.
    body = {"query": {"bool": {"must": [{"match": {"detail": "timeout"}}], "filter": [{"term": {"id": "real-1"}}]}}}
    hits = httpx.post(f"{REAL}/bookhound-logs/_search", json=body).json()["hits"]["hits"]
    assert [h["_id"] for h in hits] == ["real-1"]


@real_only
def test_real_mapping_refuses_an_unlisted_string_in_a_number_field(real):
    store, made = real
    name = S.index_name(TODAY)
    made.append(name)
    store.ensure_index(name)
    accepted, rejected = store.bulk([(name, "real-2", {"ts": stamp(TODAY), "event": "x", "id": "real-2", "status": "many"})])
    assert (accepted, rejected) == (0, 1)


@real_only
def test_real_shipper_round_trip_is_idempotent(real, tmp_path):
    store, made = real
    folder = tmp_path / "logs"
    folder.mkdir()
    write(folder / "worker.log", line(stamp(TODAY, 1), detail="made up line one"), line(stamp(TODAY, 2), detail="made up line two"))
    made.append(S.index_name(TODAY))
    sh.Shipper(folder, tmp_path / "s.json", store, 45).cycle(NOW)
    (tmp_path / "s.json").unlink()
    sh.Shipper(folder, tmp_path / "s.json", store, 45).cycle(NOW)
    import time
    time.sleep(2.5)
    assert httpx.get(f"{REAL}/{S.index_name(TODAY)}/_count").json()["count"] == 2  # the same two lines, sent twice


@real_only
def test_real_retention_deletes_only_the_expired_daily_index(real):
    store, _ = real
    old = S.index_name(TODAY - timedelta(days=60))
    lookalikes = ["bookhound-logs-2000.01.01.bak", "bookhound-logs-2000.13.01"]
    try:
        for name in [old, *lookalikes]:
            store._call("PUT", f"/{name}", json={})
        assert store.prune(TODAY, 45) == [old]
        names = store.daily_indices()
        assert old not in names and all(n in names for n in lookalikes)
    finally:
        for name in [old, *lookalikes]:  # the test's own names, each removed by its exact name
            store._call("DELETE", f"/{name}")



# ---- plain lines: uvicorn, Next.js, Ollama, NATS and tracebacks. Every secret below is made up.

from bookhound.logsearch import plain as P  # noqa: E402
from collections import Counter  # noqa: E402

SECRETS = ["Quiet Night Title", "zz-secret-query", "someone@example.com", "abcdef1234567890abcdef12", "mini.example.ts.net", "10.0.0.5", "/Users/someone/My Books"]


def parse(*lines: str, source: str = "ai"):
    """What the shipper keeps from one file: the stored fields of each record, and the drops counted by reason."""
    import tempfile

    path = Path(tempfile.mkdtemp()) / "x.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    docs, drops, carry = [], Counter(), None
    for item in P.records(path, 0):
        if item.kind in ("open", "json", "drops"):
            drops.update(item.pre)
            continue
        drops.update(item.pre)
        out = P.text_record(item, source, carry)
        if out[0] == "drop":
            drops[out[1]] += 1
            continue
        docs.append({**out[1], "ts": out[2], "approx": out[3]})
        if not out[3]:
            carry = out[2]
    return docs, drops


def test_no_secret_reaches_a_stored_plain_line():
    docs, _ = parse(
        'open "Quiet Night Title" from /Users/someone/My Books/Quiet Night.pdf now',
        'INFO:     10.0.0.5:5000 - "GET /api/search?q=zz-secret-query HTTP/1.1" 200 OK',
        "mail someone@example.com about abcdef1234567890abcdef12 on mini.example.ts.net",
        "Uvicorn running on http://mini.example.ts.net:9201/search?q=zz-secret-query",
    )
    stored = repr(docs)
    for secret in SECRETS:
        assert secret not in stored, secret
    assert len(docs) == 4


def test_an_access_line_keeps_its_route_and_status_and_drops_the_query():
    (doc,), _ = parse('INFO:     127.0.0.1:5000 - "GET /api/search?q=zz-secret-query HTTP/1.1" 200 OK')
    assert doc["event"] == "http.request" and doc["route"] == "/api/search" and doc["status"] == 200
    assert doc["method"] == "GET" and "text" not in doc and "zz-secret-query" not in repr(doc)


def test_a_line_that_can_not_be_made_safe_keeps_its_event_and_no_text():
    (doc,), _ = parse("it's the file /Users/someone/My Books/The Title.pdf")
    assert doc["text_withheld"] is True and "text" not in doc and doc["event"] == "service.output"


def test_a_traceback_is_one_record_with_its_frames_and_its_last_line():
    docs, _ = parse("Traceback (most recent call last):", '  File "/Users/someone/app/x.py", line 3, in run',
                    '    raise ValueError("bad")', "ValueError: bad value", "INFO:     next line")
    assert [d["event"] for d in docs] == ["service.error", "service.output"]
    assert docs[0]["level"] == "error" and "raise ValueError" in docs[0]["text"] and "bad value" in docs[0]["text"]


def test_an_open_traceback_at_the_end_of_the_file_waits_for_its_next_line():
    import tempfile

    path = Path(tempfile.mkdtemp()) / "x.log"
    path.write_text("Traceback (most recent call last):\n  File \"a.py\", line 1\n", encoding="utf-8")
    assert [it.kind for it in P.records(path, 0)] == ["open"]


def test_blank_progress_binary_and_box_only_lines_are_counted_by_reason():
    docs, drops = parse("first line", "", "\u2588\u2588\u2588 45% | 9/20 [00:01]", "\x00\x01 binary", "\u2500\u2500\u2500\u2500", "second line")
    assert drops == Counter({"blank": 1, "progress": 1, "binary": 1, "box_drawing": 1})
    assert [d["text"] for d in docs] == ["first line", "second line"]


def test_box_drawing_is_taken_off_a_line_and_the_words_are_kept():
    (doc,), _ = parse("\u2502 step finished in 12 ms \u2502")
    assert doc["text"] == "step finished in 12 ms"


def test_startup_ready_and_stop_lines_are_the_service_events_the_json_services_use():
    cases = {
        "INFO:     Started server process [4242]": "service.starting",
        "INFO:     Application startup complete.": "service.started",
        "INFO:     Waiting for application shutdown.": "service.stopping",
        "INFO:     Application shutdown complete.": "service.stopped",
        "\u2713 Ready in 512ms": "service.started",
    }
    for text, event in cases.items():
        (doc,), _ = parse(text)
        assert doc["event"] == event, text


def test_ollama_keeps_starts_loads_and_problems_and_counts_the_rest():
    docs, drops = parse(
        'time=2026-12-28T15:17:13.001-05:00 level=INFO source=server.go:1 msg="llama runner started in 2 seconds"',
        "llama_model_loader: - kv   0: general.architecture str = llama",
        "llama_model_loader: - kv   1: general.name str = example",
        'time=2026-12-28T15:17:14.000-05:00 level=WARN source=x.go:2 msg="context is short"',
        source="ollama",
    )
    assert [d["event"] for d in docs] == ["model.loaded", "service.warning"]
    assert drops == Counter({"routine": 2})


def test_ordinary_text_with_a_lifecycle_word_stays_an_ordinary_line():
    docs, _ = parse("worker stopped the queue for the night", "step starting over")
    assert [d["event"] for d in docs] == ["service.output", "service.output"]


def test_model_output_that_mentions_a_load_is_not_a_model_event():
    docs, drops = parse("llama_model_loader: loaded meta data with 25 key-value pairs", "server starting checks: ok", source="ollama")
    assert docs == [] and drops == Counter({"routine": 2})


def test_warn_and_warning_are_one_level():
    raw = json.dumps({"ts": stamp(TODAY), "level": "warn", "service": "web", "event": "upstream.unreachable"}).encode()
    assert sh.json_doc(raw, S.oldest_kept(TODAY, 45), "web", 0)[1][2]["level"] == "warning"


@pytest.fixture
def toronto(monkeypatch):
    """A line without a zone is in the computer's own time, so the test says which time that is."""
    monkeypatch.setenv("TZ", "America/Toronto")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_an_undated_line_takes_the_time_before_it_and_is_marked_approximate(toronto):
    docs, _ = parse("2026-12-28 15:17:12,345 WARNING worker slow", "plain line, no time")
    assert docs[0]["ts"] == "2026-12-28T20:17:12.345Z" and docs[0]["approx"] is False
    assert docs[1]["ts"] == "2026-12-28T20:17:12.345Z" and docs[1]["approx"] is True


def test_a_line_with_a_zone_keeps_its_time_and_is_not_approximate():
    (doc,), _ = parse('time=2026-12-28T15:17:13.001-05:00 level=INFO msg="model loaded"', source="ollama")
    assert doc["ts"] == "2026-12-28T20:17:13.001Z" and doc["approx"] is False


def test_identical_plain_lines_at_different_places_are_two_records_and_a_resend_adds_none(logs, fake, monkeypatch):
    write(logs / "api.log", "Uvicorn running on http://127.0.0.1:4200", "Uvicorn running on http://127.0.0.1:4200")
    ship = make(logs, fake)
    ship.cycle(NOW)
    index = next(iter(fake.indices))
    assert len(fake.indices[index]) == 2
    # A failed checkpoint means the same lines are read again: the same ids are written over the old documents.
    monkeypatch.setattr(ship, "checkpoint", lambda: None)
    ship.state["logs"]["api"].update(offset=0, head="", head_len=0)
    ship.cycle(NOW)
    assert len(fake.indices[index]) == 2


def test_the_order_inside_a_file_is_kept_by_seq(logs, fake):
    write(logs / "api.log", "first", "second", "third")
    make(logs, fake).cycle(NOW)
    docs = sorted(fake.docs(), key=lambda d: d["seq"])
    assert [d["text"] for d in docs] == ["first", "second", "third"]


def test_a_line_with_no_time_moves_last_line_seen_by_its_approximate_time(logs, fake):
    write(logs / "web.log", "\u2713 Ready in 512ms")
    status = make(logs, fake).cycle(NOW)
    assert status["sources"]["web"]["last_line"] != "" and status["sources"]["web"]["sent"] == 1


def test_a_box_frame_with_a_system_path_has_the_path_removed_not_withheld():
    docs, _ = parse("\u2502 /srv/app/worker.py:12 in step \u2502")
    assert docs[0]["text"] == "[path]"  # a path runs to the end of its segment, so the words after it go too, on purpose


def test_the_shipper_counts_what_it_drops_per_source_and_reports_the_last_line(logs, fake):
    write(logs / "ollama.log", 'time=2026-12-28T15:17:13.001-05:00 level=INFO msg="model loaded"', "llama_x: a", "llama_x: b", "", "\u2588\u2588 45%")
    status = make(logs, fake).cycle(NOW)
    src = status["sources"]["ollama"]
    assert src["sent"] == 1 and src["dropped"] == {"routine": 2, "blank": 1, "progress": 1}
    assert src["last_line"] == "2026-12-28T20:17:13.001Z"


def test_our_own_output_is_counted_and_never_sent(logs, fake):
    write(logs / "ship-logs.log", '{"ts": "2026-12-28T11:00:00.000Z", "event": "logsearch.sent", "service": "ship"}')
    status = make(logs, fake).cycle(NOW)
    assert fake.docs() == [] and status["sources"]["ship-logs"]["dropped"] == {"own_output": 1}


def test_every_log_file_the_services_write_is_a_source():
    # infra/services.sh writes ai, api, worker, mcp, web, ollama, stream, rotate-logs and ship-logs. Each must be read.
    assert set(sh.SOURCES) == {"ai", "api", "worker", "mcp", "web", "ollama", "stream", "rotate-logs", "ship-logs"}


def test_the_store_refuses_to_write_outside_the_prefix(fake):
    store = S.Store("http://fake", client=fake.client())
    with pytest.raises(ValueError):
        store.bulk([("other-app-2026.12.28", "1", {"ts": "x"})])
    with pytest.raises(ValueError):
        store.bulk([("bookhound-logsx-2026.12.28", "1", {"ts": "x"})])
