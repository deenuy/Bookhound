"""Structured logs. One JSON line per event in production, a readable line when LOG_FORMAT=text.

Every line has a time, a level, the service, the version and an event name such as `document.failed`. Fields are
allowed by name in FIELDS, and any other field is dropped, so a new log call can not leak text by accident.
What is never logged is written down in docs/LOGGING-GUIDE.md. Messages are scrubbed of quoted text and paths,
because an exception message can carry a title or a question.
"""
import contextlib
import json
import logging
import os
import re
import sys
import threading
import time
import tomllib
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

SERVICE = os.environ.get("BOOKHOUND_SERVICE", "ai")


def _version() -> str:
    """Of the code that runs. What is installed can be older, because a source tree is not installed again for each version."""
    try:
        return tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())["project"]["version"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):  # installed as a package, without its source tree
        try:
            return version("bookhound-ai")
        except PackageNotFoundError:
            return "unknown"


VERSION = _version()

# The only field names a log line may carry. Adding one is a decision: say what it holds, and that it is not text.
FIELDS = frozenset({
    "request_id", "route", "method", "status", "ms", "user", "document_id", "run_id", "trace_id", "stage", "attempt",
    "code", "outcome", "reason", "component", "model", "purpose", "tool", "n", "pages", "chunks", "passages", "batch",
    "bytes", "extractor", "file_type", "steps", "count", "seconds", "signal", "pid", "detail", "queued", "paused", "delay",
    "page", "added", "unchanged", "unreadable", "set_aside", "skipped", "source", "client",
})
QUIET_ROUTES = frozenset({"/health", "/ingestion", "/models", "/ready"})  # polled every few seconds, logged only when they fail

_context: ContextVar[dict] = ContextVar("bookhound_log_context", default={})
_once: dict[str, float] = {}
_dropped: set[str] = set()
_lock = threading.Lock()

# A file name can hold spaces, so a path runs to the end of its segment. Too much is removed, on purpose.
_PATH = re.compile(r"(?:/Users|/Volumes|/private|/home|/tmp|/var|/opt|/mnt|/media|/srv|/usr|/etc|/Library|/Applications|/app|/code|/data|/projects)/[^\n'\"()[\]]*|~/[^\n'\"()[\]]*")
_QUOTED = re.compile(r"'([^']*)'|\"([^\"]*)\"")
_IDENT = re.compile(r"^[A-Za-z_][\w.]*$")
_HOME = re.compile(r"/Users/[^/\s]+")
# A whole URL goes, query string and all, because a search is in the query. Then mail, hosts, addresses and tokens.
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://\S+")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_HOST = re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.(?:ts\.net|local|lan|internal)\b")
_ADDRESS = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
# A long run of letters and digits that has both, such as a key or a session token. A request id is too short to match.
_TOKEN = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{24,}\b")


def scrub(text: object, limit: int = 300, strict: bool = False) -> str:
    """Removes what may be private from a message: URLs, paths, quoted text unless it is a plain name such as 'NoneType',
    mail addresses, host names, addresses and tokens. Strict keeps no quoted text at all, which plain log lines need."""
    def quoted(m: re.Match) -> str:
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        return m.group(0) if not strict and _IDENT.match(inner) and len(inner) < 60 else "'...'"
    out = _URL.sub("[url]", str(text))
    out = _QUOTED.sub(quoted, _PATH.sub("[path]", out))
    out = _TOKEN.sub("[token]", _ADDRESS.sub("[address]", _HOST.sub("[host]", _EMAIL.sub("[email]", out))))
    return out[:limit]


def _clean(value: object) -> object:
    if value is None or isinstance(value, bool | int | float):
        return value
    return scrub(value) if isinstance(value, str) else scrub(repr(value))


def _error(exc: BaseException | None, *, with_stack: bool) -> dict | None:
    if exc is None:
        return None
    out = {"type": type(exc).__name__, "message": scrub(exc)}
    if with_stack:
        # The frames keep their code locations, with the home folder shortened to ~. Every other line, including the
        # final one that repeats the message, is scrubbed, because it can hold a title or a question.
        lines = "".join(traceback.format_exception(exc)).splitlines()
        kept = [line if line.lstrip().startswith('File "') else scrub(line, 500) for line in lines]
        out["stack"] = _HOME.sub("~", "\n".join(kept)).strip()[-4000:]
    return out


class _Formatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ours = record.__dict__.get("bookhound") is True
        payload = {"ts": datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                   "level": record.levelname.lower(), "service": SERVICE, "version": VERSION,
                   "event": record.getMessage() if ours else record.name}
        if not ours:  # a library's own line: its text goes in detail, scrubbed like everything else
            payload["detail"] = scrub(record.getMessage())
        payload |= _context.get()
        for key, value in record.__dict__.get("fields", {}).items():
            if key in FIELDS:
                payload[key] = _clean(value)
            elif key not in _dropped:
                _dropped.add(key)
                sys.stderr.write(json.dumps({"level": "warning", "service": SERVICE, "event": "log.field_dropped", "detail": key}) + "\n")
        if record.exc_info:
            payload["err"] = _error(record.exc_info[1], with_stack=record.levelno >= logging.ERROR)
        if os.environ.get("LOG_FORMAT") == "text":
            extra = " ".join(f"{k}={v}" for k, v in payload.items() if k not in ("ts", "level", "event", "service", "version", "err"))
            line = f"{payload['ts']} {payload['level'].upper():<7} {payload['event']} {extra}".rstrip()
            return line + ("\n" + payload["err"]["stack"] if payload.get("err", {}).get("stack") else "")
        return json.dumps(payload, ensure_ascii=False, default=str)


class Log:
    """What code calls. `log.info("document.done", document_id=3, ms=812)`; an exception goes in `exc`."""

    def __init__(self, name: str):
        self._log = logging.getLogger(name)

    def _emit(self, level: int, event: str, exc: BaseException | None, fields: dict) -> None:
        if self._log.isEnabledFor(level):
            self._log.log(level, event, exc_info=exc, extra={"bookhound": True, "fields": fields})

    def debug(self, event: str, **fields) -> None: self._emit(logging.DEBUG, event, None, fields)
    def info(self, event: str, **fields) -> None: self._emit(logging.INFO, event, None, fields)
    def warning(self, event: str, exc: BaseException | None = None, **fields) -> None: self._emit(logging.WARNING, event, exc, fields)
    def error(self, event: str, exc: BaseException | None = None, **fields) -> None: self._emit(logging.ERROR, event, exc, fields)


def get(name: str = "bookhound") -> Log:
    return Log(name)


def once(key: str, every: float = 300.0) -> bool:
    """True the first time `key` is seen, then again after `every` seconds. Stops a down model from filling the log."""
    now = time.monotonic()
    with _lock:
        if now - _once.get(key, -every) >= every:
            _once[key] = now
            return True
    return False


@contextlib.contextmanager
def context(**fields):
    """Adds fields such as request_id or document_id to every line written inside the block, in this thread or task."""
    token = _context.set(_context.get() | {k: v for k, v in fields.items() if k in FIELDS and v is not None})
    try:
        yield
    finally:
        _context.reset(token)


def current(key: str):
    return _context.get().get(key)


def new_request_id() -> str:
    return os.urandom(6).hex()


def valid_request_id(value: str | None) -> bool:
    return bool(value and re.fullmatch(r"[A-Za-z0-9_-]{8,64}", value))


def user_ref(login: str) -> str:
    """A reader's login is never logged. This is the same short hash that Langfuse receives."""
    import hashlib
    return hashlib.sha256(login.encode()).hexdigest()[:12] if login else ""


def setup(service: str, stream=None) -> None:
    """Called once when a process starts. Sends every log line, our own and the libraries', in the same format.
    A program that talks to a client on stdout, such as the MCP connector over stdio, passes stderr as the stream."""
    global SERVICE
    SERVICE = service
    level = os.environ.get("LOG_LEVEL", "info").upper()
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(_Formatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(getattr(logging, level, logging.INFO) if level in ("DEBUG", "INFO", "WARNING", "ERROR") else logging.INFO)
    for name in ("uvicorn", "uvicorn.error"):  # the server's own lines go through the same formatter
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = True
    logging.getLogger("uvicorn.access").disabled = True  # replaced by one line per request in server.py
    for name in ("psycopg.pool", "httpx", "httpx2", "httpcore", "openai", "docling"):  # an address for each model call, six lines for each scanned page
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger("pypdfium2").setLevel(logging.ERROR)  # it warns about every nested drawing, many times a page
    logging.getLogger("langfuse").addFilter(_no_context_noise)


class _no_context_noise(logging.Filter):
    """Langfuse warns each time it runs outside a span, which is normal for work done between two graph steps."""
    def filter(self, record: logging.LogRecord) -> bool:
        return not record.getMessage().startswith("Context error: No active span")
