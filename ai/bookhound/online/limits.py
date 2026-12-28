"""Politeness and self-protection, in memory: one process, one library. Spaces calls to each source, backs off after 429,
and limits how often one reader may search, so the owner's outbound quota is not used up by one tab left open."""
import threading
import time
from collections import defaultdict, deque

from .errors import RateLimited

READER_WINDOW = 600  # seconds
READER_MAX = 30      # searches per reader per window


class Politeness:
    def __init__(self):
        self._lock = threading.Lock()
        self._next: dict[str, float] = defaultdict(float)
        self._cool_until: dict[str, float] = defaultdict(float)

    def pause_for(self, source: str, interval: float) -> float:
        """Seconds to wait before the next call to this source. Raises while the source is cooling down after a 429."""
        with self._lock:
            now = time.monotonic()
            if self._cool_until[source] > now:
                raise RateLimited(retry_after=self._cool_until[source] - now)
            start = max(now, self._next[source])
            self._next[source] = start + interval
            return start - now

    def check(self, source: str) -> None:
        """Raises while the source is cooling down after a 429, so no call is made at all."""
        with self._lock:
            left = self._cool_until[source] - time.monotonic()
        if left > 0:
            raise RateLimited(retry_after=left)

    def cool_down(self, source: str, seconds: float) -> None:
        with self._lock:
            self._cool_until[source] = time.monotonic() + min(max(seconds, 10), 300)


POLITE = Politeness()
_recent: dict[str, deque] = defaultdict(deque)
_recent_lock = threading.Lock()


def reader_allows(user: str) -> bool:
    """True when this reader has searched fewer than READER_MAX times in the last READER_WINDOW seconds."""
    now = time.monotonic()
    with _recent_lock:
        q = _recent[user]
        while q and now - q[0] > READER_WINDOW:
            q.popleft()
        if len(q) >= READER_MAX:
            return False
        q.append(now)
        return True


def pace(source: str, interval: float) -> None:
    """Waits until this source may be called again. Called before every request to it, including the second ones."""
    time.sleep(POLITE.pause_for(source, interval))
