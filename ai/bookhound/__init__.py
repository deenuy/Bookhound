"""Bookhound: agentic search over a private library."""
import os


def _follow(parent: int) -> None:
    """Ends this process when the desktop app that started it is gone, for example after a crash."""
    import threading
    import time

    def watch():
        while os.getppid() == parent:
            time.sleep(2)
        os._exit(0)
    threading.Thread(target=watch, daemon=True).start()


if os.environ.get("FOLLOW_PARENT"):
    _follow(int(os.environ["FOLLOW_PARENT"]))
