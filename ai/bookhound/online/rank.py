"""Order of the list. A place high in what the web recommends counts most, and the reader's words in the title and authors,
which decides when a particular book is looked for. Then what makes a result easy to trust: a known author and year, many
readers, several sources agreeing, a cover and an ISBN. Each part is listed so that the order can be explained."""
import math

from .model import Book
from .query import Query
from .text import norm

WEIGHTS = {"pick": 0.34, "match": 0.28, "readers": 0.12, "known": 0.1, "cover": 0.06, "agree": 0.06, "isbn": 0.04}
MANY = 1000  # readers that count in full
PLACES = 20


FITS = 0.5


def fit(b: Book, query: Query) -> float:
    """The part of the words looked for that stands in the title and the authors."""
    if query.isbn:
        return float(query.isbn in b.isbns)
    words, have = query.telling, set(norm(b.title + " " + " ".join(b.authors)).split())
    return len(words & have) / len(words) if words else 0.0


def relevant(books: list[Book], query: Query) -> list[Book]:
    """Without the ones that a catalogue adds because one word is the same. A short list is better than a filled one.
    When nothing is left, the words were probably misspelt, and the catalogue's own order is all there is."""
    return [b for b in books if b.pick or fit(b, query) >= FITS] or books


def score(b: Book, query: Query) -> float:
    match = fit(b, query)
    parts = {"pick": max(0.0, 1 - (b.pick - 1) / PLACES) if b.pick else 0.0, "match": match, "known": bool(b.authors and b.year), "cover": bool(b.cover_url),
             "readers": min(math.log(1 + b.readers) / math.log(1 + MANY), 1.0),
             "agree": min(len(b.found_by), 3) / 3, "isbn": bool(b.isbns)}
    return round(sum(WEIGHTS[k] * float(v) for k, v in parts.items()), 4)
