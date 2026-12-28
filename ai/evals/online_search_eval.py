"""Measures the online sources on public books, with real calls, a few dozen in all, spaced as the sources ask.

    uv run --extra dev python evals/online_search_eval.py

For each query and each source it records: whether a book was found that matches the query (by ISBN, or by the title's
words), whether its cover could be fetched and redrawn, how many of the usual fields the best match has, and the time.
The queries are public books chosen for this check, never titles from anyone's library. Nothing is cached, so every
number is a live call. The cover check proves a picture was fetched and redrawn, not that it is the right book: look at
the covers in the interface for that.
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="bookhound-online-eval-"))
os.environ.setdefault("LANGFUSE_PUBLIC_KEY", "")

from bookhound.online import covers, errors, query, sources, text  # noqa: E402
from bookhound.online.isbn import isbn13  # noqa: E402

QUERIES = [
    ("exact title", "The Pragmatic Programmer"),
    ("title and author", "Designing Data-Intensive Applications by Martin Kleppmann"),
    ("author only", "Martin Kleppmann"),
    ("ISBN 13", "9781449373320"),
    ("ISBN 10", "1449373321"),
    ("topic", "vector databases"),
    ("misspelling", "Designng Data Intensive Aplications"),
    ("very new technical book", "AI Engineering Chip Huyen"),
    ("subtitle in the title", "Clean Architecture Robert Martin"),
    ("nonsense", "qzxv wplm ytrk"),
]


def wanted(kind: str, text_in: str) -> set[str]:
    """What a correct answer looks like: its ISBN, or its title words in the result."""
    if kind.startswith("ISBN"):
        return {isbn13(text_in)} - {""}
    return {w for w in text.norm(text_in).split() if len(w) > 2}


def found(books, kind: str, text_in: str) -> bool:
    want = wanted(kind, text_in)
    if not want:
        return False
    for b in books:
        if want & set(b.isbns):
            return True
        if kind.startswith("ISBN"):
            continue
        words = set(text.norm(b.title + " " + " ".join(b.authors)).split())
        if len(want & words) / len(want) >= 0.6:  # the words of the query in the title or the authors
            return True
    return False


def complete(b) -> int:
    return sum(bool(x) for x in (b.title, b.authors, b.year, b.publisher, b.isbns, b.link))


def main() -> None:
    rows = []
    calls = 0
    for label, typed in QUERIES:
        q = query.parse(typed)
        for mod in sources.enabled():
            start = time.monotonic()
            try:
                books = mod.search(q, 10)
                outcome = "ok"
            except errors.OnlineError as e:
                books, outcome = [], e.code
            calls += 1
            ms = int((time.monotonic() - start) * 1000)
            top = books[0] if books else None
            cover = ""
            if top and top.cover_url:
                cover = covers.fetch(top.cover_url, mod.ID)
                calls += 1
            rows.append({
                "query": label, "source": mod.NAME, "outcome": outcome, "found": found(books, q.kind, typed) if books else False,
                "results": len(books), "cover": bool(cover), "fields": f"{complete(top)}/6" if top else "-", "ms": ms,
            })
            print(f"{label:24} {mod.NAME:18} {outcome:12} found={rows[-1]['found']!s:5} results={len(books):2} "
                  f"cover={rows[-1]['cover']!s:5} fields={rows[-1]['fields']:4} {ms} ms", flush=True)
    print(f"\n{calls} live calls in total")
    total = {m.NAME: [r for r in rows if r["source"] == m.NAME] for m in sources.enabled()}
    for name, rs in total.items():
        n = len(rs)
        ok = [r for r in rs if r["outcome"] == "ok"]
        print(f"{name}: found {sum(r['found'] for r in rs)} of {n}, covers {sum(r['cover'] for r in rs)} of {n} "
              f"({sum(r['cover'] for r in rs if r['found'])} with a match), answered {len(ok)} of {n}, "
              f"median {sorted(r['ms'] for r in rs)[n // 2]} ms")
    sys.exit(0)


if __name__ == "__main__":
    main()
