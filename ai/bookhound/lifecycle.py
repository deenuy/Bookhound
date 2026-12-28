"""Process-level behaviour: stopping cleanly on SIGTERM, and logging a crash that nothing else caught.

The worker finishes the batch it is in, gives its lease back and exits, so a restart does not leave a document locked
for half an hour. launchd was seen to send a second signal after five seconds, and one answer from a model can take
longer than that. So after GRACE seconds the lease is given back from another thread and the process ends.
"""
import faulthandler
import os
import signal
import sys
import threading
from collections.abc import Callable
from contextlib import contextmanager

from . import log

GRACE = 3.0  # seconds, less than the five that launchd gives
_stop = threading.Event()
_give_back: Callable[[], None] | None = None
_log = log.get()
_silence: float | None = None  # seconds that the work in hand may go without a sign of life


@contextmanager
def guarded(seconds: float):
    """Ends the process when the work inside gives no sign of life for this long, and writes down where it hung.

    A library that never returns can not be interrupted from Python, and it may hold the lock that every Python thread needs.
    The timer of faulthandler runs outside both. launchd then starts the worker again, and the try has been counted."""
    global _silence
    _silence = seconds
    alive()
    try:
        yield
    finally:
        _silence = None
        faulthandler.cancel_dump_traceback_later()


def alive() -> None:
    """A sign of life: a step began, or a page or a batch is done. Does nothing outside `guarded`."""
    if _silence is not None:
        faulthandler.dump_traceback_later(_silence, exit=True, file=sys.__stderr__)


def stopping() -> bool:
    return _stop.is_set()


def pause(seconds: float) -> None:
    """Sleeps, but wakes at once when the process is asked to stop."""
    _stop.wait(seconds)


def _on_signal(signum, _frame) -> None:
    name = signal.Signals(signum).name
    if _stop.is_set():  # the second request means: now
        _log.warning("service.killed", signal=name)
        os._exit(130)
    _stop.set()
    _log.info("service.stopping", signal=name)
    if _give_back:
        timer = threading.Timer(GRACE, _leave)
        timer.daemon = True  # a worker that finishes in time does not wait for it
        timer.start()


def _leave() -> None:
    """The work in hand did not finish in time. Give it back, then end: the main thread may be waiting for a model for minutes."""
    try:
        _give_back()
        _log.info("service.stopped", outcome="work given back")
    except Exception as e:  # the lease then runs out by itself
        _log.warning("service.stopped", exc=e, outcome="work not given back")
    os._exit(0)


def install(signals: tuple = (signal.SIGTERM, signal.SIGINT), give_back: Callable[[], None] | None = None) -> None:
    """Call from the main thread of a long-running process: the worker, and the CLI when it watches.
    `give_back` releases the work in hand when it does not finish in time."""
    global _give_back
    _give_back = give_back
    for sig in signals:
        signal.signal(sig, _on_signal)


def install_crash_logging() -> None:
    """An exception that reaches the top, or kills a thread, becomes one log line with its traceback."""
    previous = sys.excepthook

    def top(kind, value, tb):
        if not issubclass(kind, KeyboardInterrupt):
            _log.error("process.crashed", exc=value)
        previous(kind, value, tb)

    def thread(args):
        if args.exc_type is not SystemExit:
            _log.error("thread.crashed", exc=args.exc_value, detail=args.thread.name if args.thread else "")

    sys.excepthook = top
    threading.excepthook = thread
