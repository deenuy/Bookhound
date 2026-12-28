"""The sources that can answer. A source is a module with ID, NAME, INTERVAL and search(query, limit).

Built in: Open Library and the Internet Archive, which need no key. Firecrawl is listed only when it is set up.
A source that is not in ONLY_SOURCES is never called. Adding one: see docs/ONLINE-SEARCH-GUIDE.md.
"""
from types import ModuleType

from ... import log
from ...config import settings
from . import firecrawl, internet_archive, openlibrary

_log = log.get()

BUILT_IN: dict[str, ModuleType] = {m.ID: m for m in (openlibrary, internet_archive, firecrawl)}


def listed() -> list[str]:
    return [n.strip() for n in settings().online_sources.split(",") if n.strip()]


def enabled() -> list[ModuleType]:
    """The sources that are listed in ONLINE_SOURCES and set up. Anything else is never called."""
    out = []
    for name in listed():
        mod = BUILT_IN.get(name)
        if mod is None:
            _log.warning("online.config", source=name, outcome="unknown_source", count=0)
            continue
        ok, _ = mod.configured() if hasattr(mod, "configured") else (True, "")
        if ok:
            out.append(mod)
    return out


def status() -> list[dict]:
    """What the page shows about each listed source. Makes no call to any of them."""
    out = []
    for name in listed():
        mod = BUILT_IN.get(name)
        if mod is None:
            continue
        ok, why = mod.configured() if hasattr(mod, "configured") else (True, "")
        out.append({"id": mod.ID, "name": mod.NAME, "on": ok, "reason": why})
    return out
