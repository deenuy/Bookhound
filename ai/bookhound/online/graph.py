"""Find books online, as one LangGraph graph:

    understand -> gather -> read_names -> confirm -> combine -> own -> ranking -> finish
                    ^                        |
                    +------ search again ----+   once, when the web named fewer than ten books

The catalogues and the web search are asked at the same time, each with its own time limit. One that fails leaves a plain
note and the others still show. The web answers with pages, so the local model reads their titles and short texts and names
the books in them. Code then checks that each name really stands in that text, and looks it up in Open Library.

The text from the web is written by strangers. The model that reads it has no tools and no text from the library, and all it can
give back is names of books and two more searches. Nothing the reader types is logged or traced: only the source, the outcome,
the time and the count. The words and the books are kept in the reader's own list of searches (history.py).
"""
import concurrent.futures as cf
import contextvars
import re
import time
from collections.abc import Callable
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from .. import log, prompts, record, tracing
from ..config import settings
from ..llm import models
from . import covers, errors, history, limits, merge, owned, rank, sources, store
from .model import Book
from .query import Query, parse
from .text import clean, main_title, norm, person, same_title, surnames

_log = log.get()

SHOWN = 10            # books on the page
ROUNDS = 2            # of web searches
BUDGET = 9.0          # seconds for all sources together. Unfinished ones are reported as timed out
CONFIRM_BUDGET = 9.0  # seconds to look the names up. A book that is not confirmed in time is shown as the web named it
COVER_BUDGET = 6.0    # seconds for all covers together
MAX_NAMES = 15


class Pool(cf.ThreadPoolExecutor):
    """Each job knows for whom it runs, as the code that started it does."""
    def submit(self, fn, /, *args, **kwargs):
        return super().submit(contextvars.copy_context().run, fn, *args, **kwargs)


SEARCH_POOL = Pool(max_workers=8, thread_name_prefix="online-search")
COVER_POOL = Pool(max_workers=6, thread_name_prefix="online-cover")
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
NOT_READ = "The model on this computer did not answer, so the web results could not be read. The catalogues are shown."
Emit = Callable[[dict], None]


class Named(BaseModel):
    title: str
    author: str = ""
    year: int | None = None


class Names(BaseModel):
    """What the model may say about web results, and nothing else."""
    books: list[Named] = Field(default_factory=list)
    search_next: list[str] = Field(default_factory=list)


class Online(TypedDict, total=False):
    text: str
    user: str
    limit: int
    cache: bool
    emit: Emit
    query: Query
    round: int
    asks: list[str]         # the web searches of this round
    outcomes: list[dict]
    answers: dict[str, list[Book]]
    pages: list[Book]       # what the web search returned in this round
    names: list[Named]      # new ones of this round
    search_next: list[str]
    picked: list[Book]      # the books that the web named, looked up
    notes: list[str]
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


def _of_web(mod) -> bool:
    return getattr(mod, "WEB", False)


def _say(s: Online, text: str) -> None:
    s["emit"]({"type": "step", "text": text})


def web_searches(q: Query) -> list[str]:
    """The first round, by rule. An ISBN is looked up in the catalogues alone."""
    if q.kind == "isbn":
        return []
    if q.kind == "author":
        return [f"books written by {q.author}", f"{q.author} author books"]
    if q.kind == "title" or re.search(r"\bbooks?\b", q.text, re.I):
        return [q.text, f"{q.text} book" if q.kind == "title" else f"{q.text} list"]
    return [f"best books about {q.text}", f"{q.text} books"]  # the second also finds the books of a person


def understand(s: Online) -> dict:
    q = parse(s["text"])
    return {"query": q, "round": 1, "asks": web_searches(q), "answers": {}, "outcomes": [], "picked": [], "notes": []}


def gather(s: Online) -> dict:
    """Every catalogue once, and the web with each search of this round."""
    limit, use_cache, first = s["limit"], s.get("cache", True), s["round"] == 1
    mods = [m for m in sources.enabled() if _of_web(m) or (first and getattr(m, "applies", lambda q: True)(s["query"]))]
    jobs = [(m, q) for m in mods for q in ([Query(text=a) for a in s["asks"]] if _of_web(m) else [s["query"]])]
    _say(s, "Looking in " + " and ".join(dict.fromkeys(m.NAME.lower() if _of_web(m) else m.NAME for m, _ in jobs)) if first and jobs else "Searching the web again, with other words")
    got: dict[str, list[tuple[list[Book], str, int]]] = {m.ID: [] for m, _ in jobs}
    futures = {}
    for mod, q in jobs:
        hit = store.get_answer(mod.ID, q.text, limit) if use_cache else None
        if hit is not None:
            got[mod.ID].append(([Book.from_dict(x) for x in hit], "cached", 0))
        else:
            futures[SEARCH_POOL.submit(_ask, mod, q, limit)] = (mod, q)
    done, _ = cf.wait(futures, timeout=BUDGET)
    for fut, (mod, q) in futures.items():
        books, outcome, ms = fut.result() if fut in done else ([], "timeout", int(BUDGET * 1000))
        if outcome == "ok" and use_cache:
            store.put_answer(mod.ID, q.text, limit, [b.as_dict() for b in books])
        got[mod.ID].append((books, outcome, ms))
    answers, outcomes, pages = dict(s["answers"]), {o["id"]: o for o in s["outcomes"]}, []
    for mod in dict.fromkeys(m for m, _ in jobs):
        parts = got[mod.ID]
        books = [b for bs, _, _ in parts for b in bs]
        outcome = next((o for want in ("ok", "cached") for _, o, _ in parts if o == want), parts[0][1])  # one search that worked is enough
        if first or mod.ID not in outcomes:
            outcomes[mod.ID] = _outcome(mod, outcome, max(ms for _, _, ms in parts), len(books))
        if _of_web(mod):
            pages += books
        else:
            answers[mod.ID] = books
    order = {m.ID: i for i, m in enumerate(sources.enabled())}  # the order the sources are listed in
    return {"answers": answers, "pages": pages, "outcomes": sorted(outcomes.values(), key=lambda o: order.get(o["id"], 99))}


def _written(title: str, page: Book) -> bool:
    return f" {norm(main_title(title))} " in f" {norm(page.title + ' ' + page.description)} "


def _whole(title: str) -> str:
    """Search engines cut long titles. Then the part before the colon is the title, or what there is without the dots."""
    cut = re.sub(r"\s*(\.{2,}|…)$", "", title)
    return main_title(cut) if cut != title and ":" in cut else cut


def read_names(s: Online) -> dict:
    """The local model names the books. A name that does not stand in the text it was given is dropped, whoever made it up."""
    pages = list({p.link: p for p in s["pages"]}.values())
    if not pages or models.is_offline():
        return {"names": [], "search_next": []}
    _say(s, f"Reading {len(pages)} web results for the names of books")
    text = "\n".join(f"- {p.title}: {p.description[:450]}" for p in pages)
    try:
        found = models.ask_json("online", Names, prompts.get("find_books"), f"The reader looks for: {s['query'].text}\n\nWeb results:\n{text}")
    except Exception as e:  # noqa: BLE001  a model that is busy or missing must not take the catalogues with it
        _log.warning("online.read", outcome="error", count=0, code=type(e).__name__)
        return {"names": [], "search_next": [], "notes": [*s["notes"], NOT_READ]}
    names, have = [], [b.title for b in s["picked"]]
    for n in found.books[:MAX_NAMES]:
        title = _whole(clean(n.title, 200))
        if len(norm(main_title(title))) > 2 and any(_written(title, p) for p in pages) and not any(same_title(title, t) for t in have):
            year = n.year if n.year and any(_written(title, p) and re.search(rf"\b{n.year}\b", f"{p.title} {p.description}") for p in pages) else None
            names.append(Named(title=title, author=person(clean(n.author, 160)), year=year))
            have.append(title)
    _log.info("online.read", outcome="ok", count=len(names))
    return {"names": names, "search_next": [clean(x, 100) for x in found.search_next[:2] if clean(x, 100)]}


def _look_up(mod, n: Named, use_cache: bool) -> Book | None:
    """The same book in Open Library: the title has to be the same, and the author too when the web gave one. A list often names its
    own author next to a book, so a long title that is not found with the author is looked for without."""
    book = _same(mod, n, use_cache)
    if book is None and n.author and len(norm(main_title(n.title)).split()) >= 3:
        book = _same(mod, Named(title=n.title), use_cache)
    return book


def _same(mod, n: Named, use_cache: bool) -> Book | None:
    first = re.split(r",| and |&|;", n.author)[0].strip()
    q = Query(text=f"{main_title(n.title)} by {first}" if first else main_title(n.title), kind="title", title=main_title(n.title), author=first)
    hit = store.get_answer(mod.ID, q.text, 3) if use_cache else None
    if hit is None:
        books, outcome, _ = _ask(mod, q, 3)
        if outcome == "ok" and use_cache:
            store.put_answer(mod.ID, q.text, 3, [b.as_dict() for b in books])
    else:
        books = [Book.from_dict(x) for x in hit]
    fits = [b for b in books if same_title(b.title, n.title) and (not first or not b.authors or surnames([first]) & surnames(b.authors))]
    return max(fits, key=lambda b: (bool(b.cover_url), bool(b.year)), default=None)


def confirm(s: Online) -> dict:
    """Looks each name up, for the year, the authors as they are printed, and the cover."""
    names, picked = s["names"], list(s["picked"])
    if not names:
        return {}
    catalogue = next((m for m in sources.enabled() if m.ID == "openlibrary"), None)
    futures = {}
    if catalogue:
        _say(s, f"Checking {len(names)} {'book' if len(names) == 1 else 'books'} in {catalogue.NAME}")
        futures = {i: SEARCH_POOL.submit(_look_up, catalogue, n, s.get("cache", True)) for i, n in enumerate(names)}
        cf.wait(futures.values(), timeout=CONFIRM_BUDGET)
    web = next((m for m in sources.enabled() if _of_web(m)), None)
    for i, n in enumerate(names):
        page = next((p for p in s["pages"] if _written(n.title, p)), None)
        book = futures[i].result() if i in futures and futures[i].done() and not futures[i].exception() else None
        if book is None:
            book = Book(title=n.title, authors=[n.author] if n.author else [], year=n.year, link=page.link if page else "", source=web.ID if web else "web", source_name=web.NAME if web else "Web search")
        elif web:
            book.found_by = list(dict.fromkeys([*book.found_by, web.NAME]))
        book.pick = len(picked) + 1
        picked.append(book)
    return {"picked": picked}


def again(s: Online) -> str:
    """One more round, when the web named too few. Not when the one book that was asked for is found, or when the catalogues
    know enough books of the author."""
    q, picked = s["query"], s["picked"]
    if s["round"] >= ROUNDS or not s.get("search_next") or q.kind not in ("words", "author") or any(same_title(b.title, q.text) for b in picked):
        return "combine"
    return "search_again" if (len(combine(s)["items"]) if q.kind == "author" else len(picked)) < SHOWN else "combine"


def search_again(s: Online) -> dict:
    ranking(s | combine(s))  # the reader sees what was found so far
    return {"round": s["round"] + 1, "asks": s["search_next"]}


def _wrote(q: Query, b: Book) -> bool:
    """Every word of the name stands in one author's name. `Doug` also finds Douglas."""
    return any(all(any(have.startswith(w) for have in norm(a).split()) for w in q.words) for a in b.authors)


def combine(s: Online) -> dict:
    raw = s["picked"] + [b for mod in sources.enabled() for b in s["answers"].get(mod.ID, [])]
    if s["query"].kind == "author":
        raw = [b for b in raw if _wrote(s["query"], b)]
    return {"items": [(b, {}) for b in rank.relevant(merge.merge(raw), s["query"])]}


def own(s: Online) -> dict:
    books = [b for b, _ in s["items"]]
    return {"items": list(zip(books, owned.mark(books, s["user"])))}


def ranking(s: Online) -> dict:
    items = sorted(s["items"], key=lambda it: -rank.score(it[0], s["query"]))[:SHOWN]
    s["emit"]({"type": "books", "books": [_card(b, st) for b, st in items]})  # titles at once, covers when they are here
    return {"items": items}


def _card(b: Book, state: dict) -> dict:
    return {"title": b.title, "authors": b.authors, "year": b.year, "link": b.link, "from": b.source_name, **state}


def show(books: list[Book], states: list[dict], user: str, id: str) -> dict:
    """What the page needs: the books with their covers, and which of them the reader saved."""
    folder, there = covers.show(books, COVER_POOL, COVER_BUDGET)
    saved = history.saved_keys(user, books)
    return {"id": id, "covers": folder, "results": [_card(b, st) | {"n": i, "cover": f"{folder}/{i}" if there[i] else "", "saved": saved.get(history.key(b))}
                                                    for i, (b, st) in enumerate(zip(books, states))]}


def finish(s: Online) -> dict:
    outcomes = s["outcomes"]
    answered = [o for o in outcomes if o["outcome"] in ("ok", "cached")]
    notes = [NOTES.get(o["outcome"], NOTES["error"]).format(name=o["name"]) for o in outcomes if o["outcome"] not in ("ok", "cached")] + s["notes"]
    if not outcomes:
        notes.append("No source is set up on this library. Ask the owner to check the settings file.")
    elif not answered:
        notes.insert(0, NONE_ANSWERED)
    failed, books = bool(outcomes) and not answered, [b for b, _ in s["items"]]
    if books:
        _say(s, "Fetching the covers")
    id = "" if failed or not books else history.add_search(s["user"], s["query"].text, books)
    return {"result": show(books, [st for _, st in s["items"]], s["user"], id) | {"query": s["query"].text, "sources": outcomes, "notes": notes, "failed": failed}}


def build():
    g = StateGraph(Online)
    for node in (understand, gather, read_names, confirm, search_again, combine, own, ranking, finish):
        g.add_node(node.__name__, tracing.step(node))
    g.add_edge(START, "understand")
    for a, b in (("understand", "gather"), ("gather", "read_names"), ("read_names", "confirm"), ("search_again", "gather"),
                 ("combine", "own"), ("own", "ranking"), ("ranking", "finish"), ("finish", END)):
        g.add_edge(a, b)
    g.add_conditional_edges("confirm", again, ["search_again", "combine"])
    return g.compile()


GRAPH = build()


def check(text: str) -> None:
    """Raises Disabled when the owner has not turned it on, and BadQuery for a search that is too short. Before anything is sent."""
    if not settings().online_search:
        raise errors.Disabled()
    if not parse(text).long_enough:
        raise errors.BadQuery()


def search(text: str, user: str, limit: int = 20, cache: bool = True, emit: Emit = lambda e: None) -> dict:
    """The whole feature. `emit` hears about each step, for a page that shows them."""
    check(text)
    start = time.monotonic()
    with tracing.trace("online search", "chain", user=user), record.about(user, text):
        state = GRAPH.invoke({"text": text, "user": user, "limit": limit, "cache": cache, "emit": emit}, config={"recursion_limit": 20})
    result = state["result"] | {"latency_ms": _ms(start)}
    _log.info("online.search", source="all", outcome="failed" if result["failed"] else "ok",
              ms=result["latency_ms"], count=len(result["results"]))
    return result


def reopen(user: str, id) -> dict | None:
    """A search from the reader's list, as it was found. Only its covers are fetched again."""
    found = history.search(user, id)
    if not found:
        return None
    if not settings().online_search:
        raise errors.Disabled()
    books = found["books"]
    with record.about(user, found["query"]):
        shown = show(books, owned.mark(books, user), user, str(found["id"]))
    return shown | {"query": found["query"], "sources": [], "notes": [], "failed": False}


def status() -> dict:
    return {"enabled": settings().online_search, "sources": sources.status()}
