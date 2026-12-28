"""Reads the log files line by line and turns them into records for the shipper.

A JSON line is one record, as the services have always written. A plain line (uvicorn, Next.js, Ollama, NATS and the
tracebacks of any of them) is read into a record too: an event, a level and its text after scrubbing. Lines that
belong together, such as a traceback, become one record. Blank lines, progress bars, binary bytes and frames made only
of box-drawing characters are dropped and counted by reason. Ollama writes a great deal of model output, so only its
starts, stops, model loads, warnings and errors are kept. Nothing here sends anything, so the functions can be run on
a copy of the files to count what would be kept.
"""
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from .. import log

BLANK, BINARY, PROGRESS, BOX, ROUTINE = "blank", "binary", "progress", "box_drawing", "routine"
BINARY_RX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f�]")
PROGRESS_RX = re.compile(r"[▀-▟]|\d+%\||it/s\]|\[=+|\b\d+/\d+ \[")
BOX_RX = re.compile(r"[─-╿]")
# A line that starts a new record. Any other line that is not indented starts one too, unless it ends a group.
STARTER = re.compile(r"^(\d{4}[-/]\d{2}[-/]\d{2}[ T]\d{2}:\d{2}|time=|(INFO|WARNING|ERROR|DEBUG|CRITICAL):|\[\d+\]|Traceback \(most recent call last\))")
ACCESS = re.compile(r'^INFO:\s+\S+ - "(GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS) (\S+) HTTP/[\d.]+" (\d{3})')
TIME = re.compile(r"(\d{4})[-/](\d{2})[-/](\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:[.,](\d{1,6}))?(Z|[+-]\d{2}:?\d{2})?")
SLOG_LEVEL = re.compile(r"level=(\w+)")
MSG = re.compile(r'msg="?([^"\n]*)')
# What a line says about its service, first match wins. Ollama's `msg` is matched the same way.
EVENTS = [  # the framework lines that say a service started, stopped, or loaded a model
    (re.compile(r"Started server process|Waiting for application startup"), "service.starting"),
    (re.compile(r"Application startup complete|Uvicorn running on|Ready in|started server on"), "service.started"),
    (re.compile(r"Waiting for application shutdown"), "service.stopping"),
    (re.compile(r"Application shutdown complete|Finished server process|server stopped"), "service.stopped"),
    (re.compile(r"llama runner started|model .*loaded"), "model.loaded"),
]
# Ollama's `msg=` says these in its own words, so the looser words are matched there and only there.
OLLAMA_EVENTS = [
    (re.compile(r"llama runner started|\bloaded\b|\bload\b", re.I), "model.loaded"),
    (re.compile(r"\bstarting\b|\bstarted\b|\blistening\b", re.I), "service.starting"),
    (re.compile(r"\bstopp?(ed|ing)\b|\bshutting down\b", re.I), "service.stopped"),
]
LIFECYCLE = {"service.starting", "service.started", "service.stopping", "service.stopped", "model.loaded"}
LEVELS = {"debug": "debug", "info": "info", "warn": "warning", "warning": "warning", "error": "error", "critical": "error"}
# A path, a query, an at sign or an unbalanced quote left after scrubbing means the text can not be stored as it is.
UNSAFE = [re.compile(r"[\"']"), re.compile(r"://|@|&\w+="), re.compile(r"(^|[\s=:(])[~/][\w.-]+/")]
SAFE_QUOTES = re.compile(r"'\.\.\.'")  # the placeholder that scrubbing leaves for quoted text, and nothing else
TEXT_LIMIT = 2000  # characters kept per record; a longer one is cut and marked


def read_lines(path, start: int):
    """Yields (line, end) for each complete line from `start`. A last line without its newline is not yielded."""
    with path.open("rb") as f:
        f.seek(start)
        pos, buf = start, b""
        while block := f.read(1 << 20):
            *parts, buf = (buf + block).split(b"\n")
            for part in parts:
                pos += len(part) + 1
                yield part, pos


@dataclass
class Item:
    """One record, or drops only. `begin` to `end` is the byte range it covers, so the cursor can move over it.
    `pre` counts the lines dropped just before it, so they are counted once, with the record that follows them."""
    kind: str  # "json", "text", "drops", or "open" (a traceback the file has not finished)
    begin: int
    end: int
    lines: list = field(default_factory=list)
    raw: bytes = b""
    pre: Counter = field(default_factory=Counter)
    traceback: bool = False


def _drop_reason(text: str) -> str | None:
    if not text.strip():
        return BLANK
    if BINARY_RX.search(text):
        return BINARY
    if PROGRESS_RX.search(text):
        return PROGRESS
    if not BOX_RX.sub("", text).strip():
        return BOX
    return None


def records(path, start: int):
    """Yields the Items in file order from `start`, each covering the bytes after the one before it."""
    begin, pre, group, last = start, Counter(), None, start

    def close(end_of: int):
        nonlocal group, begin, pre
        item = Item("text", begin, end_of, group["lines"], group["raw"], group["pre"], group["traceback"])
        begin, group = end_of, None
        return item

    for raw, end in read_lines(path, start):
        last = end
        text = raw.decode("utf-8", "replace")
        if text.lstrip().startswith("{"):
            try:
                obj = json.loads(text)
            except ValueError:
                obj = None
            if isinstance(obj, dict):
                if group is not None:
                    yield close(end - len(raw) - 1)
                yield Item("json", begin, end, raw=raw, pre=pre)
                begin, pre = end, Counter()
                continue
        reason = _drop_reason(text)
        if reason is not None:
            if group is not None:
                yield close(end - len(raw) - 1)
            pre[reason] += 1
            continue
        clean = re.sub(r"[\u2500-\u257f] ?", "", text).rstrip()  # a frame's edge goes with the space after it
        indented = clean[:1] in (" ", "\t")
        if group is not None:
            traceback_group = group["traceback"]
            if indented or (traceback_group and not STARTER.match(clean)):
                group["lines"].append(clean)
                group["raw"] += raw + b"\n"
                continue
            yield close(end - len(raw) - 1)
        group = {"lines": [clean], "raw": raw + b"\n", "pre": pre,
                 "traceback": bool(re.match(r"^(Traceback|node:)", clean))}
        pre = Counter()
    if group is not None:
        if group["traceback"]:
            yield Item("open", begin, last, group["lines"], group["raw"], group["pre"], True)
            return
        yield close(last)
    if pre:
        yield Item("drops", begin, last, pre=pre)


def _ts_of(text: str, carry: str | None):
    """The time a line carries, as (iso, approximate). A line with no time takes the last one before it in the file."""
    m = TIME.search(text)
    if m:
        y, mo, d, h, mi, s, frac, zone = m.groups()
        micro = int((frac or "0").ljust(6, "0")[:6])
        when = datetime(int(y), int(mo), int(d), int(h), int(mi), int(s), micro)
        if zone is None:
            when = when.astimezone()  # no zone: this computer's clock, which is where the services run
        elif zone == "Z":
            when = when.replace(tzinfo=UTC)
        else:
            when = when.replace(tzinfo=datetime.strptime(zone[:3] + zone[-2:], "%z").tzinfo)
        return when.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"), False
    return carry, True


def _level(text: str) -> str:
    m = SLOG_LEVEL.search(text)
    if m:
        return LEVELS.get(m.group(1).lower(), "info")
    if re.search(r"\bCRITICAL\b|\bERROR\b|\[ERR\]|^Traceback|Exception\b", text):
        return "error"
    if re.search(r"\bWARN(ING)?\b|\[WRN\]", text):
        return "warning"
    return "info"


def _scrubbed(lines: list[str]) -> str | None:
    """The text after scrubbing, or None when a line can not be made safe. Then the event and the count are kept, not the text."""
    out = []
    for line in lines:
        clean = log.scrub(line, limit=TEXT_LIMIT, strict=True)
        if any(rx.search(SAFE_QUOTES.sub("", clean)) for rx in UNSAFE):
            return None
        out.append(clean)
    return "\n".join(out)[:TEXT_LIMIT]


def text_record(item: Item, source: str, carry: str | None):
    """What a plain record becomes: ('drop', reason), or ('doc', fields, ts, approx). Ollama keeps only what matters."""
    first = item.lines[0]
    level = _level(first)
    if item.traceback:
        level = "error"
    access = ACCESS.match(first)
    msg = MSG.search(first)
    event = None
    if access:
        event = "http.request"
    elif source == "ollama":  # its lifecycle is in msg=, and the model output around it is never a lifecycle line
        for rx, name in OLLAMA_EVENTS:
            if msg and rx.search(msg.group(1)):
                event = name
                break
    else:
        for rx, name in EVENTS:
            if rx.search(first):
                event = name
                break
    if source == "ollama" and level not in ("warning", "error") and event not in LIFECYCLE:
        return ("drop", ROUTINE)  # model output, token by token, is not kept
    ts, approx = _ts_of(first, carry)
    if event is None:
        event = "service.error" if level == "error" else "service.warning" if level == "warning" else "service.output"
    fields = {"event": event, "level": level}
    if access:
        method, target, status = access.groups()
        code = int(status)
        fields |= {"method": method, "route": target.split("?", 1)[0], "status": code}  # the query is dropped, not scrubbed
        fields["level"] = "error" if code >= 500 else "warning" if code >= 400 else "info"
    else:
        text = _scrubbed(item.lines)
        if text is not None:
            fields["text"] = text
        else:
            fields["text_withheld"] = True
    return ("doc", fields, ts, approx)
