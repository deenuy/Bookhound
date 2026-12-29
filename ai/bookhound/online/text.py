"""Titles and names made comparable. Case, accents, punctuation, leading articles, subtitles and edition words are set aside."""
import re
import unicodedata

ARTICLES = {"the", "a", "an"}
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}
EDITION = re.compile(r"\(?\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:edition|ed\.?)\)?|\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+edition\b", re.I)


def norm(text: str) -> str:
    """Lower case, no accents or punctuation, leading article removed. Two titles are the same when these are equal."""
    s = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    words = re.findall(r"[a-z0-9]+", s)
    if words and words[0] in ARTICLES:
        words = words[1:]
    return " ".join(words)


def main_title(title: str) -> str:
    """The part before a colon or a dash, with the edition words removed. Sources differ on subtitles, not on the main title."""
    head = re.split(r"\s*:\s*|\s+-\s+", title or "", maxsplit=1)[0]
    return EDITION.sub(" ", head).strip()


def same_title(a: str, b: str) -> bool:
    """The same main title. Also a title that has the other one first and more words after it, when a subtitle has no colon.
    The shorter one needs three words, so that 'Clean' never matches 'Clean Architecture'."""
    x, y = norm(main_title(a)), norm(main_title(b))
    if not x or not y:
        return False
    if x == y:
        return True
    short, long_ = sorted((x, y), key=len)
    return len(short.split()) >= 3 and long_.startswith(short + " ")


def edition(title: str) -> int | None:
    """The edition number named in a title, when there is one."""
    m = EDITION.search(title or "")
    if not m:
        return None
    return int(m.group(1)) if m.group(1) else ORDINALS.get(m.group(2).lower())


def surnames(authors: list[str]) -> set[str]:
    """The family name of each author. 'Kleppmann, Martin' and 'Martin Kleppmann' both give 'kleppmann', and an address in brackets is ignored."""
    out = set()
    for a in authors:
        name = re.sub(r"<[^>]*>|\S+@\S+", " ", a)  # an address in a name is not part of it
        name = name.split(",")[0] if "," in name else name
        words = norm(name).split()
        if words:
            out.add(words[-1])
    return out


def person(name: str) -> str:
    """`Lee, Ann, 1949- author` is Ann Lee, and `et al.` is nobody."""
    n = re.sub(r",?\s+(et al\.?|and others)$", "", name, flags=re.I)
    n = re.sub(r",\s*(?:born\s+)?\d{4}\??(?:-\d{0,4})?\.?(?:,?\s+(?:author|editor))?$|,\s+(?:author|editor)$", "", n, flags=re.I)
    m = re.fullmatch(r"([^\s,]+),\s+([^,\d]{2,40})", n)
    return f"{re.sub(r'(?<=[a-z]{2})[.]$', '', m[2])} {m[1]}" if m else n


def clean(text: str, limit: int) -> str:
    """Plain text from a source: no control characters, no markup, one line, cut at a word."""
    s = re.sub(r"<[^>]{1,500}>", " ", text or "")
    s = "".join(ch if ch.isprintable() or ch == " " else " " for ch in s)
    s = " ".join(s.split())
    if len(s) <= limit:
        return s
    return s[:limit].rsplit(" ", 1)[0].rstrip(".,;:") + "..."
