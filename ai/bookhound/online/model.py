"""One book, as every source describes it after normalising. Text is plain data: it is never run or rendered as markup."""
from dataclasses import asdict, dataclass, field
from urllib.parse import urlsplit

from .text import clean

BLOCKED_SITES = (  # sources of pirated copies. Never searched, ranked or linked. This list is a floor, not a complete one
    "libgen", "z-lib", "zlibrary", "sci-hub", "scihub", "annas-archive", "bookfi", "ebookee", "bookzz", "1lib",
)


def safe_link(url: str) -> str:
    """Only https links to a site that is not on the blocked list. Links are shown, never followed by Bookhound."""
    try:
        p = urlsplit(url)
    except ValueError:
        return ""
    host = (p.hostname or "").lower()
    if p.scheme != "https" or not host or p.username or p.password or len(url) > 500:
        return ""
    if any(bad in host for bad in BLOCKED_SITES):
        return ""
    return url


@dataclass
class Book:
    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    publisher: str = ""
    isbns: list[str] = field(default_factory=list)  # ISBN 13
    pages: int | None = None
    description: str = ""
    language: str = ""
    link: str = ""            # https page at the source
    cover_url: str = ""       # https on an allowed cover host. The server fetches it, never the browser
    kind: str = "book"        # book, or web for a page that a web search returned
    source: str = ""          # id of the first source that named it
    source_name: str = ""
    found_by: list[str] = field(default_factory=list)  # names of every source that returned it, after merging
    editions: list[dict] = field(default_factory=list)  # other editions merged in: year, publisher, isbn
    readers: int = 0          # people who have it on their reading list at Open Library
    pick: int = 0             # 1 for the book that the web search names first. 0 when it was only found in a catalogue

    def __post_init__(self):
        self.title = clean(self.title, 300)
        self.authors = [clean(a, 120) for a in self.authors][:12]
        self.publisher = clean(self.publisher, 160)
        self.description = clean(self.description, 700)
        self.link = safe_link(self.link)
        self.cover_url = self.cover_url if self.kind == "book" else ""
        if not self.source_name and self.source:
            self.source_name = self.source
        if self.source_name and self.source_name not in self.found_by:
            self.found_by.append(self.source_name)

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Book":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
