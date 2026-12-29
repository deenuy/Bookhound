"""Understands what was typed, by rules only. A title, an author, an ISBN or a topic all go out as words, so no model is needed.

A local model would add seconds and one more place where text is read. The sources match words far better than a rule could guess.
"""
import re
from dataclasses import dataclass

from .isbn import isbn13
from .text import norm

MAX_CHARS = 200
MIN_CHARS = 4  # letters and digits. Shorter searches match everything. The page has the same number
SMALL = set("a an and the of on in to for from with by about book books best good list".split())
# "books by Ann Lee", "by Ann Lee", "author Ann Lee", "a book with author Ann Lee"
AUTHOR = r"(?:(?:an?|the|all|any|best|find)\s+)*(?:books?\s+)?(?:(?:written\s+|from\s+)?by|(?:(?:with|from|of)\s+)?(?:the\s+|an?\s+)?author:?)\s+(?!of\b)([^\d\s].+)"


@dataclass(frozen=True)
class Query:
    text: str
    kind: str = "words"      # isbn, title, author or words. Shown to the reader and used to pick the source parameter
    isbn: str = ""           # 13 digits
    title: str = ""
    author: str = ""

    @property
    def words(self) -> list[str]:
        return [w for w in norm(self.author if self.kind == "author" else self.text).split() if len(w) > 1]

    @property
    def telling(self) -> set[str]:
        """The words that say what is looked for. All words, when there are only small ones."""
        return set(self.words) - SMALL or set(self.words)

    @property
    def long_enough(self) -> bool:
        return sum(ch.isalnum() for ch in self.text) >= MIN_CHARS


def parse(typed: str) -> Query:
    text = " ".join((typed or "").split())[:MAX_CHARS]
    if not text:
        return Query(text="")
    if (isbn := isbn13(text)):
        return Query(text=text, kind="isbn", isbn=isbn)
    if m := re.fullmatch(r'["“](.+?)["”]\s*(?:by\s+(.+))?', text, re.I):
        return Query(text=text, kind="title", title=m.group(1).strip(), author=(m.group(2) or "").strip())
    if m := re.fullmatch(AUTHOR, text, re.I):
        return Query(text=text, kind="author", author=m.group(1).strip())
    if m := re.fullmatch(r"(.{3,}?)\s+by\s+([^\d].{2,})", text, re.I):
        return Query(text=text, kind="title", title=m.group(1).strip(), author=m.group(2).strip())
    return Query(text=text, kind="words")


def lucene_terms(words: str) -> str:
    """Only letters and digits reach a search syntax, and the words that mean something to it are dropped."""
    return " ".join(w for w in re.findall(r"[^\W_]+", words) if w.upper() not in ("AND", "OR", "NOT", "TO"))
