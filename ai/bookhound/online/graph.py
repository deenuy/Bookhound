"""Find books online, as one LangGraph graph: understand, gather, combine, own, rank, covers, finish.

The sources are asked at the same time, each with its own time limit. One that fails leaves a plain note and the
others still show. Covers come last, from their own pool, so the list never waits for a picture.
Nothing the reader types is logged, traced or stored: only the source, the outcome, the time and the count.
"""
import concurrent.futures as cf
import time
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..config import settings
from .. import log, tracing
from . import covers, errors, limits, merge, owned, rank, sources, store
from .model import Book
from .query import Query, parse

_log = log.get()

BUDGET = 9.0          # seconds for all sources together. Unfinished ones are reported as timed out
COVER_BUDGET = 6.0    # seconds for all covers together
MAX_COVERS = 24
SEARCH_POOL = cf.ThreadPoolExecutor(max_workers=8, thread_name_prefix="online-search")
COVER_POOL = cf.ThreadPoolExecutor(max_workers=6, thread_name_prefix="online-cover")
NOTES = {
    "timeout": "{name} took too long to answer, so its results are not shown.",
    "rate_limited": "{name} asked us to slow down, so its results are not shown. Try again in a few minutes.",
    "unavailable": "{name} could not be reached, so its results are not shown.",
    "blocked": "{name} sent a link Bookhound does not follow, so some results were skipped.",
    "bad_response": "{name} sent an answer that could not be read, so its results are not shown.",
    "not_set_up": "{name} is not set up on this library.",
    "error": "{name} failed, so its results are not shown.",
}
NONE_ANSWERED = "No source answered. Check the internet connection, then try again."


class Online(TypedDict, total=False):
    text: str
    user: str
    limit: int
    cache: bool
    query: Query
    outcomes: list[dict]
    answers: dict[str, list[Book]]
    items: list[tuple[Book, dict]]
    result: dict


def _outcome(mod, outcome: str, ms: int, count: int) -> dict:
    _log.info("online.search", source=mod.ID, outcome=outcome, ms=ms, count=count)
    return {"id": mod.ID, "name": mod.NAME, "outcome": outcome, "ms": ms, "count": count}


def _ask(mod, query: Query, limit: int) -> tuple[list[Book], str, int]:
    """Calls one source. Never raises: a failure is an outcome, and only the exception's type is kept."""
    start = time.monotonic()
    try:
        limits.POLITE.check(mod.ID)
        return mod.search(query, limit), "ok", _ms(start)
    except errors.OnlineError as e:
        if isinstance(e, errors.RateLimited):
            limits.POLITE.cool_down(mod.ID, e.retry_after)
        return [], e.code, _ms(start)
    except Exception as e:  # one broken source must not break the page; the message could hold the query, so only the type is kept
        _log.warning("online.search", source=mod.ID, outcome="error", ms=_ms(start), count=0, code=type(e).__name__)
        return [], "error", _ms(start)


def _ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def understand(s: Online) -> dict:
    return {"query": parse(s["text"])}


def gather(s: Online) -> dict:
    query, limit, use_cache = s["query"], s["limit"], s.get("cache", True)
    answers, outcomes, todo = {}, [], []
    for mod in sources.enabled():
        if not getattr(mod, "applies", lambda q: True)(query):
            continue
        hit = store.get_answer(mod.ID, query.text, limit) if use_cache else None
        if hit is not None:
            answers[mod.ID] = [Book.from_dict(x) for x in hit]
            outcomes.append(_outcome(mod, "cached", 0, len(hit)))
        else:
            todo.append(mod)
    futures = {SEARCH_POOL.submit(_ask, mod, query, limit): mod for mod in todo}
    done, _ = cf.wait(futures, timeout=BUDGET)
    for fut, mod in futures.items():
        if fut not in done:
            outcomes.append(_outcome(mod, "timeout", int(BUDGET * 1000), 0))
            continue
        books, outcome, ms = fut.result()
        if outcome == "ok" and use_cache:
            store.put_answer(mod.ID, query.text, limit, [b.as_dict() for b in books])
        answers[mod.ID] = books
        outcomes.append(_outcome(mod, outcome, ms, len(books)))
    order = {m.ID: i for i, m in enumerate(sources.enabled())}  # the order the sources are listed in
    return {"answers": answers, "outcomes": sorted(outcomes, key=lambda o: order.get(o["id"], 99))}


def combine(s: Online) -> dict:
    raw = [b for mod in sources.enabled() for b in s["answers"].get(mod.ID, [])]
    return {"items": [(b, {}) for b in merge.merge(raw)]}


def own(s: Online) -> dict:
    books = [b for b, _ in s["items"]]
    states = owned.mark(books, s["user"])
    return {"items": [(b, st) for (b, _), st in zip(s["items"], states)]}


def ranking(s: Online) -> dict:
    items = sorted(s["items"], key=lambda it: (it[0].kind != "book", -rank.score(it[0], s["query"])))
    return {"items": items}


def cover_step(s: Online) -> dict:
    wanted = [(b.cover_url, b.source) for b, _ in s["items"] if b.kind == "book" and b.cover_url][:MAX_COVERS]
    keys = covers.fetch_many(wanted, COVER_POOL, COVER_BUDGET) if wanted else {}
    for b, _ in s["items"]:
        b.cover = keys.get(b.cover_url, "")
    return {}


def finish(s: Online) -> dict:
    outcomes = s["outcomes"]
    answered = [o for o in outcomes if o["outcome"] in ("ok", "cached")]
    notes = [NOTES.get(o["outcome"], NOTES["error"]).format(name=o["name"]) for o in outcomes if o["outcome"] not in ("ok", "cached")]
    if not outcomes:
        notes.append("No source is set up on this library. Ask the owner to check the settings file.")
    elif not answered:
        notes.insert(0, NONE_ANSWERED)
    results = [{**b.as_dict(), **st, "score": rank.score(b, s["query"])} for b, st in s["items"]]
    return {"result": {"query": {"kind": s["query"].kind, "text": s["query"].text}, "results": results, "sources": outcomes,
                       "notes": notes, "failed": bool(outcomes) and not answered}}


def build():
    g = StateGraph(Online)
    for node in (understand, gather, combine, own, ranking, cover_step, finish):
        g.add_node(node.__name__, tracing.step(node))
    g.add_edge(START, "understand")
    for a, b in zip(("understand", "gather", "combine", "own", "ranking", "cover_step"), ("gather", "combine", "own", "ranking", "cover_step", "finish")):
        g.add_edge(a, b)
    g.add_edge("finish", END)
    return g.compile()


GRAPH = build()


def search(text: str, user: str, limit: int = 20, cache: bool = True) -> dict:
    """The whole feature. Raises Disabled when the owner has not turned it on, and BadQuery for an empty search."""
    if not settings().online_search:
        raise errors.Disabled()
    if not parse(text).text:
        raise errors.BadQuery()
    start = time.monotonic()
    with tracing.trace("online search", "chain", user=user):
        state = GRAPH.invoke({"text": text, "user": user, "limit": limit, "cache": cache}, config={"recursion_limit": 12})
    result = state["result"] | {"latency_ms": _ms(start)}
    _log.info("online.search", source="all", outcome="failed" if result["failed"] else "ok",
              ms=result["latency_ms"], count=len(result["results"]))
    return result


def status() -> dict:
    return {"enabled": settings().online_search, "sources": sources.status()}
