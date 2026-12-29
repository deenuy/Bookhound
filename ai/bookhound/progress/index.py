"""Judgements that people already made, hidden in every book: the index at its back.

A term is on many pages, and the person who made the index chose the few where it is really discussed. That choice is what a
ranking has to reproduce, so each entry is a question with its right pages. A range such as 140-150 means a longer discussion than
a single page, and gets the higher grade.

What it can not tell: an index has terms and no sentences, so it says little about questions in a reader's own words, and it favours
search by words. Pages that the index left out are counted as wrong although some are useful, which is the same for every strategy.
Headings are not used, because the chapter title is stored with each passage and would give the answer away.
"""
import bisect
import hashlib
import re
from dataclasses import dataclass

INDEX = r"^\s*(subject\s+|general\s+)?index\s*$"
ENTRY = re.compile(r"^(?P<term>[^\d,][^,]*?(?:,[^\d,]+)*?),?\s+(?P<pages>\d{1,4}(?:\s?[\u2013-]\s?\d{1,4})?(?:\s*,\s*\d{1,4}(?:\s?[\u2013-]\s?\d{1,4})?)*)$")
SURE = 0.6       # share of the entries whose words are on the page they name. Below it the page numbers were not understood
LONGEST = 15     # an entry with more pages than this names a subject of the whole book


@dataclass
class Truth:
    first: int                                  # the pages a strategy searches: the body, without contents and index
    last: int
    offset: int                                 # what to add to a printed page number
    sure: float
    questions: list[tuple[str, dict[str, int]]]


def _lines(text: str) -> list[str]:
    """An entry that goes on in the next line is put together again."""
    out, held = [], ""
    for line in (x.strip() for x in text.splitlines()):
        if not line or re.fullmatch(r"[A-Z]|index|index\s+\d+|\d+\s+index", line, re.I) or (line.isdigit() and not held.endswith(",")):  # a letter, or the head of a page
            continue
        whole = f"{held} {line}".strip()
        if re.search(r"\d,?$", line) and not line.endswith(","):
            out.append(whole)
            held = ""
        else:
            held = whole if len(whole) < 160 else ""
    return out


def _pages(text: str) -> dict[int, int]:
    """Page to grade. 215-20 stands for 215 to 220."""
    out: dict[int, int] = {}
    for part in text.split(","):
        a, _, b = re.sub(r"\s", "", part).replace("\u2013", "-").partition("-")
        first = int(a)
        last = int(a[:len(a) - len(b)] + b if b and len(b) < len(a) else b or a)
        if first <= last <= first + 40:
            for p in range(first, last + 1):
                out[p] = max(out.get(p, 0), 2 if last > first else 1)
    return out


def _in_order(terms: list[str]) -> list[int]:
    """The longest run of entries in alphabetical order. What breaks the order belongs to the entry above it, such as "problems with" below "caching"."""
    tails, at, before = [], [], [-1] * len(terms)
    for i, t in enumerate(terms):
        j = bisect.bisect_right(tails, t)
        if j == len(tails):
            tails.append(t)
            at.append(i)
        else:
            tails[j], at[j] = t, i
        before[i] = at[j - 1] if j else -1
    out, i = [], at[-1] if at else -1
    while i >= 0:
        out.append(i)
        i = before[i]
    return out[::-1]


def _words(text: str) -> set[str]:
    return {w[:6] for w in re.findall(r"[a-z0-9]{3,}", text.lower())}  # six letters are enough to forgive an ending


def from_index(outline: list[dict], pages: dict[int, str], each: int = 15) -> Truth | None:
    """None when there is no index that can be read with confidence, which is better than wrong answers."""
    starts = [o["page"] for o in outline if re.search(INDEX, o["title"], re.I) and o.get("page")]
    if not starts or not pages:
        return None
    start = max(starts)
    after = min((o["page"] for o in outline if (o.get("page") or 0) > start and not re.fullmatch(r"\s*\w\s*", o["title"])), default=max(pages) + 1)
    found = [(m["term"].strip(" ,"), _pages(m["pages"])) for p in range(start, after) for x in _lines(pages.get(p, "")) if (m := ENTRY.match(x))]
    kept = [found[i] for i in _in_order([t.casefold() for t, _ in found])]
    kept = [(re.sub(r"\s*\(.*?\)|,?\s+defined$|,.*$", "", t).strip(), g) for t, g in kept if g and "see " not in t.lower()]
    kept = [(t, g) for t, g in kept if 3 <= len(t) <= 60 and _words(t)]
    if len(kept) < 40:
        return None
    on = {p: _words(t) for p, t in pages.items()}
    offset, sure = max(((o, sum(_words(t) <= on.get(min(g) + o, set()) for t, g in kept) / len(kept)) for o in range(-5, 81)), key=lambda x: x[1])
    if sure < SURE:
        return None
    first, last = max(1, 1 + offset), start - 1
    questions = {}
    for t, g in kept:
        right = {p + offset: v for p, v in g.items() if first <= p + offset <= last}
        everywhere = sum(_words(t) <= on.get(p, set()) for p in range(first, last + 1))
        # Without more pages that have the words than pages that are right, there is nothing to rank.
        if right and len(right) <= LONGEST and any(_words(t) <= on.get(p, set()) for p in right) and everywhere >= 2 * len(right) + 3:
            questions[t.casefold()] = (t, {str(p): v for p, v in right.items()})
    picked = sorted(questions.values(), key=lambda q: hashlib.sha256(q[0].encode()).digest())[:each]  # the same choice every time, and not only the letter A
    return Truth(first, last, offset, round(sure, 3), picked) if picked else None
