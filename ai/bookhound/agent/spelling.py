"""Names and titles in a question that look like ones in the library, but are written with a slip. No model is involved.

This only suggests, and the reader decides. `authors.py` settles what a sent question means, and stays as it is.
A slip is what `near` allows: one letter wrong, missing, added or swapped in a word of four letters or more.
A word that stands anywhere in the catalogue is taken as meant, unless it is one of at least four words of a title.
"""
import re
from collections import defaultdict

from .authors import Catalogue, near, words

TOKEN = re.compile(r"[^\W_]+(?:['’](?!s\b)[^\W_]+)*")
MOST = 5        # suggestions for one question
LONGEST = 12    # words of a title that are compared


def _initials(k: tuple[str, ...]) -> tuple[str, ...]:
    """A slip never changes the first letter, so only entries with the same first letters have to be compared."""
    return tuple(w[0] for w in k)


def _slips(typed: tuple[str, ...], k: tuple[str, ...]) -> list[str]:
    return [a for a, b in zip(typed, k) if a != b]


def _as_written(title: str, n: int) -> str:
    """The first n words of a title, as the catalogue writes them."""
    return title[:list(re.finditer(r"\w+", title))[n - 1].end()]


def _surname(name: str, surname: str) -> str:
    return next((t.strip(",.") for t in re.sub(r"\([^)]*\)?", " ", name).split() if words(t) == (surname,)), surname.title())


def check(text: str, c: Catalogue) -> list[dict]:
    """What to suggest, in the order of the question: the words as typed, the words of the catalogue, and what they are."""
    found = list(TOKEN.finditer(text))
    plain = [(words(m[0]) or (m[0].lower(),))[0] for m in found]
    lower = [m[0].lower() for m in found]
    used, out = set(), []
    known = {w for k in (*c.titles, *c.names) for w in k}
    titles, people = defaultdict(list), defaultdict(list)
    for k in c.titles:
        if len(k) <= LONGEST:
            titles[_initials(k)].append(k)
    for k in c.names:
        people[_initials(k)].append((k, k))
        if len(k) > 2:  # without the middle name
            people[_initials((k[0], k[-1]))].append(((k[0], k[-1]), k))

    def together(i: int, n: int, between: str) -> bool:
        return all(re.fullmatch(between, text[a.end():b.start()]) for a, b in zip(found[i:i + n - 1], found[i + 1:i + n]))

    def windows(longest: int, between: str):
        for n in range(min(longest, len(found)), 1, -1):
            for i in range(len(found) - n + 1):
                if not used & set(range(i, i + n)) and together(i, n, between):
                    yield i, n

    def suggest(i: int, n: int, to: set[str], kind: str) -> None:
        used.update(range(i, i + n))
        if len(to) == 1 and (typed := text[found[i].start():found[i + n - 1].end()]) != (wanted := next(iter(to))):
            out.append({"at": found[i].start(), "from": typed, "to": wanted, "kind": kind})

    # What is written the same is settled first, so that nothing inside it is taken for a slip.
    for i, n in windows(LONGEST, r"[\s\-:,&'’]+"):
        if tuple(lower[i:i + n]) in c.titles or tuple(plain[i:i + n]) in c.names:
            used.update(range(i, i + n))

    for i, n in windows(LONGEST, r"[\s\-:,&'’]+"):
        typed, hits = tuple(lower[i:i + n]), defaultdict(set)
        for k in titles.get(_initials(typed), ()):
            if not all(near(a, b) for a, b in zip(typed, k)):
                continue
            wrong = _slips(typed, k)
            if len(wrong) > (2 if n >= 4 else 1) or (n < 4 and any(w in known for w in wrong)):
                continue
            if n == 2 and not all(found[i + j][0][0].isupper() for j in range(2)):  # two small words are a subject more often than a title
                continue
            hits[len(wrong)].update(_as_written(t, n) for t in c.titles[k].values())
        if hits:
            best = {t.lower(): t for t in sorted(hits[min(hits)])}  # editions that differ only in capitals are one title
            suggest(i, n, set(best.values()), "title")

    for i, n in windows(4, r"[\s\-.]+"):
        typed, hits = tuple(plain[i:i + n]), defaultdict(set)
        for short, k in people.get(_initials(typed), ()):
            if all(near(a, b) for a, b in zip(typed, short)) and (wrong := _slips(typed, short)) and len(wrong) <= 2 and not any(w in known for w in wrong):
                hits[len(wrong)].add(re.sub(r"\s*\([^)]*\)?", "", c.names[k]).strip())
        if hits:
            suggest(i, n, hits[min(hits)], "person")

    for i, m in enumerate(found):  # a surname alone is short, so it has to look like a name
        if i not in used and m[0][0].isupper() and len(plain[i]) >= 6 and plain[i] not in known:
            if close := {s for s in c.surnames if len(s) >= 6 and near(plain[i], s)}:
                suggest(i, 1, {_surname(c.names[next(iter(c.surnames[s]))], s) for s in close}, "person")
    return [{k: v for k, v in s.items() if k != "at"} for s in sorted(out, key=lambda s: s["at"])[:MOST]]
