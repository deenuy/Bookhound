"""Order of the list. Words in the title and authors count most, then what makes a result easy to trust: several sources
agreeing, an ISBN, a cover and a description. Each part is listed so that the order can be explained."""
from .model import Book
from .query import Query
from .text import norm

WEIGHTS = {"match": 0.6, "cover": 0.12, "isbn": 0.1, "agree": 0.08, "description": 0.1}


def score(b: Book, query: Query) -> float:
    words = set(query.words)
    have = set(norm(b.title + " " + " ".join(b.authors)).split())
    match = len(words & have) / len(words) if words else 0.0
    if query.isbn and query.isbn in b.isbns:
        match = 1.0
    parts = {"match": match, "cover": bool(b.cover_url), "isbn": bool(b.isbns),
             "agree": min(len(b.found_by), 3) / 3, "description": bool(b.description)}
    return round(sum(WEIGHTS[k] * float(v) for k, v in parts.items()), 4)
