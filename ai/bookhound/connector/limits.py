"""How much one connector may take out of the library. Counted in memory, so a restart starts the counts again.

Two limits, counted for each credential. Calls per minute stop a loop. Characters of book text per day stop the
library being copied. The counts live in memory, so a restart starts them again.
"""
import threading
import time
from collections import deque

from ..config import settings
from .auth import CALLER

WINDOW_SECONDS = 60
DAY_SECONDS = 24 * 60 * 60


class Limits:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._calls: deque[float] = deque()
        self._text: deque[tuple[float, int]] = deque()
        self._lock = threading.Lock()

    def call_allowed(self) -> bool:
        """Takes one call from the minute's allowance, or says there is none left."""
        now = self._clock()
        with self._lock:
            while self._calls and now - self._calls[0] >= WINDOW_SECONDS:
                self._calls.popleft()
            if len(self._calls) >= settings().mcp_calls_per_minute:
                return False
            self._calls.append(now)
            return True

    def text_left(self) -> int:
        """Characters of book text still allowed in the last 24 hours."""
        with self._lock:
            self._forget_old_text()
            return max(0, settings().mcp_daily_text_limit - sum(n for _, n in self._text))

    def spend(self, characters: int) -> bool:
        """Records text that is about to be returned. False, and nothing recorded, when it would go over the day's allowance."""
        with self._lock:
            self._forget_old_text()
            if sum(n for _, n in self._text) + characters > settings().mcp_daily_text_limit:
                return False
            self._text.append((self._clock(), characters))
            return True

    def _forget_old_text(self) -> None:
        now = self._clock()
        while self._text and now - self._text[0][0] >= DAY_SECONDS:
            self._text.popleft()


class Budgets:
    """One Limits for each credential. A project that asks a lot uses up its own allowance and no one else's."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._by_caller: dict[str, Limits] = {}
        self._lock = threading.Lock()

    def of(self, caller: str) -> Limits:
        with self._lock:
            if caller not in self._by_caller:
                self._by_caller[caller] = Limits(self._clock)
            return self._by_caller[caller]


BUDGETS = Budgets()


def mine() -> Limits:
    """The allowance of the credential the current request came with."""
    return BUDGETS.of(CALLER.get())
