"""One entry per book. The same ISBN 13 is the same edition. The same main title with an author in common is the same
work, and its other editions are kept beside the first. Web results are never merged with books."""
from .model import Book
from .text import same_title, surnames

PRIORITY = ("openlibrary", "internet_archive", "web", "firecrawl")  # which record is shown first when sources disagree


def same_work(a: Book, b: Book) -> bool:
    if a.kind != "book" or b.kind != "book":
        return False
    if set(a.isbns) & set(b.isbns):
        return True
    if not same_title(a.title, b.title):
        return False
    sa, sb = surnames(a.authors), surnames(b.authors)
    return not sa or not sb or bool(sa & sb)


def merge(books: list[Book]) -> list[Book]:
    parent = list(range(len(books)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(books)):
        for j in range(i + 1, len(books)):
            if same_work(books[i], books[j]):
                parent[root(j)] = root(i)
    groups: dict[int, list[Book]] = {}
    for i, b in enumerate(books):
        groups.setdefault(root(i), []).append(b)
    return [_combine(sorted(g, key=_priority)) for g in groups.values()]


def _priority(b: Book) -> int:
    return PRIORITY.index(b.source) if b.source in PRIORITY else len(PRIORITY)


def _combine(group: list[Book]) -> Book:
    out = Book.from_dict(group[0].as_dict())
    out.readers = max(b.readers for b in group)
    out.pick = min((b.pick for b in group if b.pick), default=0)
    for other in group[1:]:
        out.authors = out.authors or other.authors
        out.year = out.year or other.year
        out.publisher = out.publisher or other.publisher
        out.pages = out.pages or other.pages
        out.description = out.description or other.description
        out.language = out.language or other.language
        out.cover_url = out.cover_url or other.cover_url
        out.isbns = sorted(set(out.isbns) | set(other.isbns))
        out.found_by = list(dict.fromkeys(out.found_by + other.found_by))
        out.editions.append({"year": other.year, "publisher": other.publisher, "isbn": other.isbns[0] if other.isbns else "",
                             "source": other.source_name, "link": other.link})
    return out
