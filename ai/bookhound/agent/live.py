"""Answers that are being made now. The work belongs to the question and not to the page that shows it, so a reader can
leave, reload or open a second tab, and read along from the first event. Kept in memory: the question itself is in
`agent_runs` from the start, and one that a restart cut off is shown there as not finished."""
import contextvars
import json
import threading
import time
from collections.abc import Callable, Iterator

KEEP_SECONDS = 120  # an answer that has just ended can still be read along, so nothing is lost between two requests
_runs: dict[str, "Live"] = {}
_lock = threading.Lock()


class Live:
    def __init__(self, user: str):
        self.user, self.id, self.start, self.end = user, None, time.monotonic(), None
        self.events: list[dict] = []
        self.stopped = threading.Event()
        self.news = threading.Condition()

    def emit(self, e: dict):
        if self.stopped.is_set():
            raise InterruptedError("stopped by the reader")
        if e["type"] == "started":
            self.id = e["id"]
            with _lock:
                for old in [k for k, r in _runs.items() if r.end and time.monotonic() - r.end > KEEP_SECONDS]:
                    del _runs[old]
                _runs[self.id] = self
        self._add(e)

    def _add(self, e: dict):
        with self.news:
            self.events.append(e)
            self.news.notify_all()

    def fail(self, text: str, code: str = ""):
        self._add({"type": "error", "text": text} | ({"code": code} if code else {}))

    def finish(self):
        with self.news:
            self.end = time.monotonic()
            self.news.notify_all()

    def read(self) -> Iterator[str]:
        """Server-sent events from the first one. The time so far goes with "started", for the clock on the page."""
        seen = 0
        while True:
            with self.news:
                self.news.wait_for(lambda: len(self.events) > seen or self.end is not None, timeout=10)
                fresh, over = self.events[seen:], self.end is not None
            if not fresh:
                if over:
                    return
                yield ": still working\n\n"  # keeps proxies from closing a slow local model
            seen += len(fresh)
            for e in fresh:
                e = e | {"ms": int((time.monotonic() - self.start) * 1000)} if e["type"] == "started" else e
                yield f"data: {json.dumps(e, default=str)}\n\n"


def begin(user: str, work: Callable[[Live], None]) -> Live:
    """Runs the work in its own thread, with the request id copied across and the tracing context whole."""
    run = Live(user)

    def go():
        try:
            work(run)
        finally:
            run.finish()
    threading.Thread(target=contextvars.copy_context().run, args=(go,), daemon=True).start()
    return run


def find(rid: str, user: str) -> Live | None:
    """Somebody else's answer does not exist."""
    with _lock:
        run = _runs.get(rid)
    return run if run and run.user == user else None
