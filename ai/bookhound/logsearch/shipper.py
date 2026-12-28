"""Sends the JSON log lines to OpenSearch by following the files that the services write.

The files stay the source of truth. Services never wait for OpenSearch. This process reads only complete lines, sends
them in batches, and saves its place after each batch that OpenSearch accepted, so a line is sent at least once.
Each line's `_id` is a hash of the line itself, so a line sent twice is written over itself and never counted twice.
A file cut back by rotation is read to its end from the copy at `.1` first, so nothing is skipped. The one gap is the
instant between that copy and the cut, as in docs/LOGGING-GUIDE.md.
"""
import hashlib
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

from .. import log
from . import store as S

_log = log.get("bookhound.logsearch")
SERVICES = ("ai", "api", "worker", "mcp")  # web and ollama write their own text, so they are not sent
KEEP = 5  # rotated copies per file, as bookhound.logfiles keeps them
HEAD = 256  # bytes that identify a file after a cut: each line starts with its time, so this is plenty
BATCH = 500
CHUNK = 1 << 20
PRUNE_EVERY = 3600  # seconds
UNAVAILABLE = "opensearch_unreachable"
LOCAL = "local_file_error"  # a log or the state file could not be read or written


def digest(path: Path, n: int) -> str | None:
    """A hash of the first n bytes of a file, or None when the file is shorter than that."""
    with path.open("rb") as f:
        data = f.read(n)
    return hashlib.sha256(data).hexdigest() if len(data) == n else None


def read_lines(path: Path, start: int):
    """Yields (line, end) for each complete line from `start`. A last line without its newline is not yielded."""
    with path.open("rb") as f:
        f.seek(start)
        pos, buf = start, b""
        while block := f.read(CHUNK):
            *parts, buf = (buf + block).split(b"\n")
            for part in parts:
                pos += len(part) + 1
                yield part, pos


def prepare(raw: bytes, first_day: date):
    """What a line becomes: ('ok', (index, id, document)), ('old', None) when it is before the limit, or ('bad', None)."""
    try:
        line = json.loads(raw)
        if not isinstance(line, dict):
            return "bad", None
        ts = datetime.fromisoformat(str(line["ts"]).replace("Z", "+00:00"))
    except (ValueError, KeyError, TypeError):
        return "bad", None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    day = ts.astimezone(UTC).date()
    if day < first_day:
        return "old", None
    # Only the fields the template lists are kept. Anything else is dropped here, so it is never stored.
    doc = {k: v for k, v in line.items() if k in S.PROPERTIES}
    if "err" in doc:
        err = doc["err"] if isinstance(doc["err"], dict) else {}
        doc["err"] = {k: err[k] for k in ("type", "message", "stack") if k in err}
    doc["id"] = hashlib.sha256(raw).hexdigest()
    return "ok", (S.index_name(day), doc["id"], doc)  # the order the store writes: index, id, document


def save(path: Path, state: dict) -> None:
    """Written to a temporary file and renamed, so a reader sees the old state or the new one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=1))
    os.replace(tmp, path)


def load(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def now_text(now: datetime) -> str:
    return now.astimezone(UTC).isoformat(timespec="seconds")


class Shipper:
    def __init__(self, folder: Path, state_path: Path, store: S.Store, days: int):
        self.folder, self.state_path, self.store, self.days = folder, state_path, store, days
        self.state = load(state_path)
        self.state.setdefault("logs", {})  # per service: the file the cursor is in, the offset in it, and a hash of the bytes before it
        self.state.setdefault("totals", {"accepted": 0, "rejected": 0, "too_old": 0, "bad": 0})
        self.state.setdefault("status", {})
        self.template_ready = False

    def checkpoint(self) -> None:
        save(self.state_path, self.state)

    def cycle(self, now: datetime) -> dict:
        """One pass over every service's files. Returns the status the api shows. An outage is recorded, never raised."""
        today = now.astimezone(UTC).date()
        first = S.oldest_kept(today, self.days)
        run = {"accepted": 0, "rejected": 0, "too_old": 0, "bad": 0, "newest": ""}
        status = self.state["status"]
        status["last_error"] = None
        try:
            if not self.template_ready:
                self.store.put_template()
                self.template_ready = True
            for name in SERVICES:
                self.ship(name, first, run)
            status["last_ok_at"] = now_text(now)
        except S.Unavailable as err:
            self.template_ready = False
            status["last_error"] = {"code": UNAVAILABLE, "at": now_text(now)}
            if log.once("logsearch.unavailable", 300):
                _log.warning("logsearch.unavailable", code=UNAVAILABLE, detail=str(err))
        except OSError as err:
            status["last_error"] = {"code": LOCAL, "at": now_text(now)}
            _log.warning("logsearch.local_error", code=LOCAL, detail=type(err).__name__)
        for key in ("accepted", "rejected", "too_old", "bad"):
            self.state["totals"][key] += run[key]
        if run["newest"] > status.get("newest_shipped", ""):
            status["newest_shipped"] = run["newest"]
        if run["accepted"]:
            _log.info("logsearch.sent", count=run["accepted"], skipped=run["too_old"] + run["bad"])
        if run["rejected"]:  # a field of the wrong type: the line is kept in its file, and the count says how many
            _log.warning("logsearch.rejected", count=run["rejected"])
        pending = self.pending_bytes()
        if not pending:
            status["pending_since"] = None
        elif not status.get("pending_since"):
            status["pending_since"] = now_text(now)
        status |= {"checked_at": now_text(now), "days": self.days, "pending_bytes": pending, "sent_last_cycle": run["accepted"], "totals": dict(self.state["totals"])}
        last = status.get("last_prune_at")
        if not last or now.timestamp() - datetime.fromisoformat(last).timestamp() >= PRUNE_EVERY:
            self.prune(now, today)
        self.checkpoint()
        return status

    def ship(self, name: str, first: date, run: dict) -> None:
        """Brings one service up to date. A first run sends the copies still on disk, oldest first, then the live file from its start."""
        live = self.folder / f"{name}.log"
        logs = self.state["logs"]
        if name not in logs:
            for n in range(KEEP, 0, -1):
                copy = self.folder / f"{name}.log.{n}"
                if copy.exists():
                    self.drain(copy, {"file": copy.name, "offset": 0, "head": "", "head_len": 0}, first, run, saving=False)
            logs[name] = {"file": live.name, "offset": 0, "head": "", "head_len": 0}
            self.checkpoint()
        cur = logs[name]
        if cur["file"] != live.name:  # the cursor is still in a copy that was cut back, so finish it first
            copy = self.folder / cur["file"]
            if copy.exists() and cur["head_len"] and digest(copy, cur["head_len"]) == cur["head"]:
                self.drain(copy, cur, first, run, saving=True)
            self.reset(cur, live.name)
        if not live.exists():
            return
        if cur["offset"] and (live.stat().st_size < cur["offset"] or digest(live, cur["head_len"]) != cur["head"]):
            # The live file was cut back. Its lines from before the cut are in the first copy, if that copy is still here.
            copy = self.folder / f"{name}.log.1"
            if copy.exists() and digest(copy, cur["head_len"]) == cur["head"]:
                cur["file"] = copy.name
                self.drain(copy, cur, first, run, saving=True)
            self.reset(cur, live.name)
        self.drain(live, cur, first, run, saving=True)

    def reset(self, cur: dict, name: str) -> None:
        cur.update(file=name, offset=0, head="", head_len=0)
        self.checkpoint()

    def drain(self, path: Path, cur: dict, first: date, run: dict, saving: bool) -> None:
        """Sends everything from the cursor on. The cursor moves only once OpenSearch has accepted the batch before it."""
        batch: list = []

        def send(end: int) -> None:
            if batch:
                accepted, rejected = self.store.bulk(batch)
                run["accepted"] += accepted
                run["rejected"] += rejected
                run["newest"] = max(run["newest"], max(doc["ts"] for _, _, doc in batch))
                batch.clear()
            cur["offset"] = end
            cur["head_len"] = min(HEAD, end)
            cur["head"] = digest(path, cur["head_len"]) if cur["head_len"] else ""
            if saving:
                self.checkpoint()

        end = cur["offset"]
        for raw, end in read_lines(path, cur["offset"]):
            status, item = prepare(raw, first)
            if status == "ok":
                self.store.ensure_index(item[0])
                batch.append(item)
            else:
                run["too_old" if status == "old" else "bad"] += 1
            if len(batch) >= BATCH:
                send(end)
        send(end)

    def pending_bytes(self) -> int:
        """Bytes of complete and partial lines in the files that have not been sent yet."""
        total = 0
        for name in SERVICES:
            live = self.folder / f"{name}.log"
            cur = self.state["logs"].get(name)
            if not cur:  # not started yet: everything on disk is waiting
                total += sum(p.stat().st_size for p in [live, *self.folder.glob(f"{name}.log.[1-{KEEP}]")] if p.exists())
                continue
            cursor_file = self.folder / cur["file"]
            total += max(0, cursor_file.stat().st_size - cur["offset"]) if cursor_file.exists() else 0
            if cur["file"] != live.name and live.exists():
                total += live.stat().st_size
        return total

    def prune(self, now: datetime, today: date) -> None:
        status = self.state["status"]
        status["last_prune_at"] = now_text(now)
        try:
            gone = self.store.prune(today, self.days)
            status["pruned_last"] = len(gone)
            if gone:
                _log.info("logsearch.pruned", count=len(gone))
        except S.Unavailable:
            status["last_prune_error"] = now_text(now)


def watch(shipper: Shipper, interval: float, stop, sleep=None) -> None:
    """Runs cycles until stop() is true. A failed cycle is logged and the next one runs, so one bad file can not stop the others."""
    import time

    sleep = sleep or time.sleep
    while not stop():
        try:
            shipper.cycle(datetime.now(UTC))
        except Exception as err:  # a bug in one cycle must not end the service; launchd would only start it again
            _log.error("logsearch.cycle_failed", exc=err)
        sleep(interval)
