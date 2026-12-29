"""Order of the list. A place high in what the web recommends counts most, and the reader's words in the title and authors,
which decides when a particular book is looked for. Then what makes a result easy to trust: several sources agreeing, a
cover and an ISBN. Each part is listed so that the order can be explained."""
from .model import Book
from .query import Query
from .text import norm

WEIGHTS = {"pick": 0.4, "match": 0.35, "cover": 0.1, "agree": 0.1, "isbn": 0.05}
PLACES = 20


def score(b: Book, query: Query) -> float:
    words = set(query.words)
    have = set(norm(b.title + " " + " ".join(b.authors)).split())
    match = len(words & have) / len(words) if words else 0.0
    if query.isbn and query.isbn in b.isbns:
        match = 1.0
    parts = {"pick": max(0.0, 1 - (b.pick - 1) / PLACES) if b.pick else 0.0, "match": match, "cover": bool(b.cover_url),
             "agree": min(len(b.found_by), 3) / 3, "isbn": bool(b.isbns)}
    return round(sum(WEIGHTS[k] * float(v) for k, v in parts.items()), 4)
