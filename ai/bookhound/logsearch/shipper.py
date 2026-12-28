"""Sends the service logs to OpenSearch by following the files that the services write.

The files stay the source of truth. Services never wait for OpenSearch. This process reads only complete lines, sends
them in batches, and saves its place after each batch that OpenSearch accepted, so a record is sent at least once.
A record's `_id` is a hash of its place in the log (its source, generation and byte offset) and its text, so a record
sent twice is written over itself, while two identical lines at different places are kept apart. `seq` orders records
within one file, and breaks ties in time. A file cut back by rotation is read to its end from the copy at `.1` first,
so nothing is skipped. The one gap is the instant between that copy and the cut, as in docs/LOGGING-GUIDE.md.
"""
import hashlib
import json
import os
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path

from .. import log
from . import plain
from . import store as S

_log = log.get("bookhound.logsearch")
# Every log file the services write. Each one is read: JSON lines as they are, plain lines through plain.py.
SOURCES = ("ai", "api", "worker", "mcp", "web", "ollama", "stream", "rotate-logs", "ship-logs")
OWN = "ship-logs"  # this process's own output: counted as dropped, never sent, so its own lines can not feed back
KEEP = 5  # rotated copies per file, as bookhound.logfiles keeps them
HEAD = 256  # bytes that identify a file after a cut: each line starts with its time, so this is plenty
BATCH = 500
# seq orders the records of a file, and is unique across sources. It stays below 2**53, so a browser reads every digit.
SEQ_GENERATIONS, SEQ_BYTES = 10_000, 10**11
PRUNE_EVERY = 3600  # seconds
UNAVAILABLE = "opensearch_unreachable"
LOCAL = "local_file_error"  # a log or the state file could not be read or written


def digest(path: Path, n: int) -> str | None:
    """A hash of the first n bytes of a file, or None when the file is shorter than that."""
    with path.open("rb") as f:
        data = f.read(n)
    return hashlib.sha256(data).hexdigest() if len(data) == n else None


def seq_of(source: str, gen: int, begin: int) -> int:
    """The place of a record in the logs: its source, its generation of the file, and its byte offset in that generation."""
    return (SOURCES.index(source) * SEQ_GENERATIONS + gen % SEQ_GENERATIONS) * SEQ_BYTES + begin


def json_doc(raw: bytes, first_day: date, source: str, seq: int):
    """What a JSON line becomes: ('ok', (index, id, document)), ('old', None) when it is before the limit, or ('bad', None)."""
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
    if doc.get("level") == "warn":  # the Node services write the short word, and one level must not be counted as two
        doc["level"] = "warning"
    if "err" in doc:
        err = doc["err"] if isinstance(doc["err"], dict) else {}
        doc["err"] = {k: err[k] for k in ("type", "message", "stack") if k in err}
    doc |= {"source": source, "seq": seq, "approx": False}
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


def _fresh_pend() -> dict:
    return {"sent": 0, "rejected": 0, "too_old": 0, "withheld": 0, "dropped": Counter(), "last_line": "", "last_sent": ""}


class Shipper:
    def __init__(self, folder: Path, state_path: Path, store: S.Store, days: int):
        self.folder, self.state_path, self.store, self.days = folder, state_path, store, days
        self.state = load(state_path)
        self.state.setdefault("logs", {})  # per source: the file the cursor is in, its offset, a hash of the bytes before it, its generation
        self.state.setdefault("totals", {"accepted": 0, "rejected": 0, "too_old": 0, "dropped": 0})
        self.state.setdefault("status", {})
        self.state["status"].setdefault("sources", {})  # per source: what was sent, what was dropped and why, and how far it reached
        self.template_ready = False

    def checkpoint(self) -> None:
        save(self.state_path, self.state)

    def cycle(self, now: datetime) -> dict:
        """One pass over every source's files. Returns the status the api shows. An outage is recorded, never raised."""
        today = now.astimezone(UTC).date()
        first = S.oldest_kept(today, self.days)
        run = {"accepted": 0, "rejected": 0, "too_old": 0, "dropped": 0, "newest": ""}
        status = self.state["status"]
        status["last_error"] = None
        try:
            if not self.template_ready:
                self.store.put_template()
                self.template_ready = True
            for name in SOURCES:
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
        for key in ("accepted", "rejected", "too_old", "dropped"):
            self.state["totals"][key] += run[key]
        if run["newest"] > status.get("newest_shipped", ""):
            status["newest_shipped"] = run["newest"]
        if run["accepted"]:
            _log.info("logsearch.sent", count=run["accepted"], skipped=run["too_old"] + run["dropped"])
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
        """Brings one source up to date. A first run sends the copies still on disk, oldest first, then the live file from its start."""
        live = self.folder / f"{name}.log"
        logs = self.state["logs"]
        if name not in logs:
            for n in range(KEEP, 0, -1):  # copy .5 is the oldest, so it gets the lowest generation
                copy = self.folder / f"{name}.log.{n}"
                if copy.exists():
                    cur = {"file": copy.name, "offset": 0, "head": "", "head_len": 0, "gen": KEEP - n, "last_ts": ""}
                    self.drain(copy, cur, name, first, run, saving=False)
            logs[name] = {"file": live.name, "offset": 0, "head": "", "head_len": 0, "gen": KEEP, "last_ts": ""}
            self.checkpoint()
        cur = logs[name]
        if cur["file"] != live.name:  # the cursor is still in a copy that was cut back, so finish it first
            copy = self.folder / cur["file"]
            if copy.exists() and cur["head_len"] and digest(copy, cur["head_len"]) == cur["head"]:
                self.drain(copy, cur, name, first, run, saving=True)
            self.reset(cur, live.name)
        if not live.exists():
            return
        if cur["offset"] and (live.stat().st_size < cur["offset"] or digest(live, cur["head_len"]) != cur["head"]):
            # The live file was cut back. Its lines from before the cut are in the first copy, if that copy is still here.
            copy = self.folder / f"{name}.log.1"
            if copy.exists() and digest(copy, cur["head_len"]) == cur["head"]:
                cur["file"] = copy.name
                self.drain(copy, cur, name, first, run, saving=True)
            self.reset(cur, live.name)
        self.drain(live, cur, name, first, run, saving=True)

    def reset(self, cur: dict, name: str) -> None:
        cur.update(file=name, offset=0, head="", head_len=0, gen=cur["gen"] + 1, last_ts="")
        self.checkpoint()

    def drain(self, path: Path, cur: dict, name: str, first: date, run: dict, saving: bool) -> None:
        """Sends everything from the cursor on. The cursor and the counts move only once OpenSearch has accepted the batch before them."""
        batch: list = []
        pend = _fresh_pend()
        mtime = datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        carry = cur.get("last_ts") or None

        def send(end: int) -> None:
            nonlocal pend
            if batch:
                accepted, rejected = self.store.bulk(batch)
                pend["sent"], pend["rejected"] = accepted, rejected
                pend["last_sent"] = max(doc["ts"] for _, _, doc in batch)
                batch.clear()
            self.commit(name, pend, run)
            pend = _fresh_pend()
            cur["offset"], cur["last_ts"] = end, carry or ""
            cur["head_len"] = min(HEAD, end)
            cur["head"] = digest(path, cur["head_len"]) if cur["head_len"] else ""
            if saving:
                self.checkpoint()

        last = cur["offset"]
        for item in plain.records(path, cur["offset"]):
            if item.kind == "open":  # a traceback the file has not finished: the next cycle reads it whole
                break
            pend["dropped"].update(item.pre)
            if item.kind == "drops":
                pass
            elif name == OWN:
                pend["dropped"]["own_output"] += 1
            elif item.kind == "json":
                status, value = json_doc(item.raw, first, name, seq_of(name, cur["gen"], item.begin))
                if status == "ok":
                    batch.append(value)
                    pend["last_line"] = max(pend["last_line"], value[2]["ts"])
                elif status == "old":
                    pend["too_old"] += 1
                else:
                    pend["dropped"]["bad_json"] += 1
            else:
                made, ts, approx = self.text_item(item, name, first, cur, carry, mtime, pend)
                if made is not None:
                    batch.append(made)
                if ts:
                    pend["last_line"] = max(pend["last_line"], ts)
                if ts and not approx:  # a line with no time of its own does not move the time that the next line takes
                    carry = ts
            last = item.end
            if len(batch) >= BATCH:
                send(last)
        send(last)

    def text_item(self, item, name: str, first: date, cur: dict, carry, mtime: str, pend: dict):
        """A plain record as (document, ts, approx): the document is None when it was dropped, withheld or is too old."""
        out = plain.text_record(item, name, carry)
        if out[0] == "drop":
            pend["dropped"][out[1]] += 1
            return None, None, False
        _, fields, ts, approx = out
        if ts is None:  # no time in the line and none before it in the file: the file's last change is the closest known
            ts, approx = mtime, True
        day = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(UTC).date()
        if "text_withheld" in fields:
            pend["withheld"] += 1
        if day < first:
            pend["too_old"] += 1
            return None, ts, approx
        doc = {"ts": ts, "service": name, "source": name, "approx": approx, "seq": seq_of(name, cur["gen"], item.begin)}
        doc |= {k: v for k, v in fields.items() if k in S.PROPERTIES and k != "text_withheld"}
        doc["id"] = hashlib.sha256(f"{name}|{cur['gen']}|{item.begin}|".encode() + item.raw).hexdigest()
        return (S.index_name(day), doc["id"], doc), ts, approx

    def commit(self, name: str, pend: dict, run: dict) -> None:
        """Adds one batch's counts to the totals and to the source, once OpenSearch has taken what it sent."""
        stats = self.state["status"]["sources"].setdefault(name, {"sent": 0, "rejected": 0, "too_old": 0, "withheld": 0, "dropped": {}, "last_line": "", "last_sent": ""})
        stats["sent"] += pend["sent"]
        stats["rejected"] += pend["rejected"]
        stats["too_old"] += pend["too_old"]
        stats["withheld"] += pend["withheld"]
        for reason, n in pend["dropped"].items():
            stats["dropped"][reason] = stats["dropped"].get(reason, 0) + n
        if pend["last_line"] > stats["last_line"]:
            stats["last_line"] = pend["last_line"]
        if pend["last_sent"] > stats["last_sent"]:
            stats["last_sent"] = pend["last_sent"]
        run["accepted"] += pend["sent"]
        run["rejected"] += pend["rejected"]
        run["too_old"] += pend["too_old"]
        run["dropped"] += sum(pend["dropped"].values())
        run["newest"] = max(run["newest"], pend["last_sent"])

    def pending_bytes(self) -> int:
        """Bytes of complete and partial lines in the files that have not been sent yet."""
        total = 0
        for name in SOURCES:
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
