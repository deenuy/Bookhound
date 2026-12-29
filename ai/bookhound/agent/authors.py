"""Who or which book a question asks about, found by comparing with the catalogue. No model is involved.

Likeness only makes candidates. A name is taken as one person when it is written the same, or when exactly one author fits.
When several fit, a title in the question or an earlier question decides, and otherwise the reader is asked.
Two names in the catalogue are never joined because they look alike: each spelling is its own author.
"""
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field, replace

from .. import db
from ..retrieval.search import Scope

MAX_CHOICES = 6
SAY = "say|says|said|think|thinks|explain|explains|explained|argue|argues|recommend|recommends|describe|describes|suggest|suggests|define|defines|teach|teaches|advise|advises|propose|proposes|write|writes|claim|claims|prepare|measure|mean|warn|warns"
# Where a name stands in a question. After "according to" or "does ... say" it can only be a source, so a name nobody has is reported.
AFTER = re.compile(r"\baccording to\s+(?P<n>[^,?;:]+)", re.I)
BETWEEN = re.compile(rf"\b(?:does|did|do|would|has|have)\s+(?P<n>[^,?;:]{{2,80}}?)\s+(?:{SAY})\b", re.I)
BEFORE = re.compile(rf"(?P<n>(?:[^\s,?;:]+\s+){{0,3}}[^\s,?;:]+)\s+(?:{SAY})\b", re.I)
OWNS = re.compile(r"(?P<n>(?:[^\s,?;:]+\s+){0,3}[^\s,?;:]+?)['’]s\s+(?:\w+\s+)?(?:books?|views?|advice|opinions?|ideas?|approach|definition|explanation|arguments?|work|chapters?|writing)\b", re.I)
BY = re.compile(r"\b(?:by|from)\s+(?P<n>[^,?;:]+)", re.I)
PRONOUN = re.compile(r"\b(?:he|she|they|this author|the author)\b", re.I)
WORK = r"(?:books?|titles?|views?|advice|opinions?|ideas?|approach|definition|explanation|arguments?|work|chapters?|writing|co-?authors?)"
# "his books", "which titles are his", "what else has she written"
THEIRS = re.compile(rf"\b(?:his|her|their|(?:this|the) author['’]s)\s+(?:[\w-]+\s+)?{WORK}\b|\b{WORK}\s+(?:are|is|were)\s+(?:his|hers|theirs)\b|\b(?:has|have|did)\s+(?:he|she|they)\s+(?:also\s+)?(?:written|wrote|write|published|publish)\b", re.I)
# Where a title can only be the source. "In Machine Learning" is a subject as often as a book, so "in" alone is not here.
SOURCE = re.compile(r"\b(?i:according to|(?:use|using|search|from)\s+only|only\s+(?:use|from|in|search)|only|does|(?:in|from|of)\s+the\s+(?:book|paper|report))\s+[\"“']?(?=(?P<t>[A-Z0-9].*))")
# A question for a summary is about the work it names. After "the paper" or a quotation mark a title is certain. Without them it has to look like one,
# because "summarise machine learning" asks for a subject.
SUMMARISES = re.compile(r"\bsummari[sz]e\b|\b(?:summary|overview|outline|main (?:ideas|points|arguments)) of\b|\btable of contents\b|\bwhat(?:'s|’s| is) .{1,90} about\s*\??$", re.I)
CERTAIN = re.compile(r"(?:\b(?:books?|papers?|reports?|articles?|(?:chapters?|parts?|sections?)\s+[\w-]+\s+(?:of|from|in)(?:\s+the\s+(?:book|paper|report))?)\s+(?:(?:called|titled|named)\s+)?[\"“‘']?|[\"“‘])(?=(?P<t>\w.*))", re.I)
MAYBE = re.compile(r"(?<![\w'’-])(?=(?P<t>[A-Z0-9].*))")
EDITION = re.compile(r"[\s,(]*\b(?:MEAP(?:\s+V\d+)?|(?:\w+\s+)?(?:Edition|Draft))\b.*$", re.I)
INITIAL = re.compile(r"^(?:[A-Z]\.)+$")
TITLES = {"jr", "sr", "phd", "ii", "iii", "dr", "prof", "md"}
NOT_NAMES = set("is are be all with not no as at a an the this that these those my your our his her their it its he she they we you i author authors book books paper papers what how who when where why which and or of in on for to".split())


@dataclass
class Named:
    """Either people or titles. `status` is known (one reading), ask (the reader has to choose) or unknown (nobody in the library)."""
    asked: str
    status: str
    people: list[str] = field(default_factory=list)
    documents: list[int] = field(default_factory=list)
    why: str = ""        # what is told to the reader when the name was not written like in the catalogue
    choices: list[dict] = field(default_factory=list)
    close: bool = True   # False when only half a name with a slip was given, which is a guess
    question: str = ""   # the question with the names as the catalogue writes them
    titles: list[str] = field(default_factory=list)  # a book that the question names as its source, as the catalogue writes it

    @property
    def whose(self) -> str:
        """After "books": by these people, or called this."""
        return f"by {' and '.join(self.people)}" if self.people else "called " + " and ".join(f"“{t}”" for t in self.titles)


def words(name: str) -> tuple[str, ...]:
    """Small letters without accents, signs, titles and anything in brackets. "O'Neil" stays one word."""
    name = re.sub(r"\([^)]*\)?|\[[^\]]*\]?|['’]s\b", " ", name)
    plain = "".join(c for c in unicodedata.normalize("NFKD", name.lower()) if not unicodedata.combining(c))
    return tuple(w for w in re.findall(r"[^\W\d_]+", re.sub(r"['’.]", lambda m: " " if m[0] == "." else "", plain)) if w not in TITLES)


def title_words(title: str) -> tuple[str, ...]:
    """With numbers, because V14 and V15 are two editions."""
    return tuple(re.findall(r"\w+", title.lower()))


def near(a: str, b: str) -> bool:
    """One slip in a word of four letters or more: a letter wrong, missing, added, or two swapped. Slips on the first letter are rare."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or a[0] != b[0] or abs(len(a) - len(b)) > 1:
        return False
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return a[i + 1:] == b[i + 1:] or a[i:] == b[i + 1:] or a[i + 1:] == b[i:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


class Catalogue:
    """The authors of the documents that this reader may ask about."""

    def __init__(self, documents: list[dict]):
        self.names, self.books, self.surnames, self.other, self.titles = {}, defaultdict(list), defaultdict(set), [], defaultdict(dict)
        for d in documents:
            # The whole title, and without the subtitle and the edition. The short one stands for all editions.
            for t in {d["title"], EDITION.sub("", d["title"]), re.split(r":|\s[\u2013\u2014-]\s", d["title"])[0], EDITION.sub("", re.split(r":|\s[\u2013\u2014-]\s", d["title"])[0])}:
                if len(k := title_words(t)) >= 2:  # one word, such as Kubernetes, is a subject
                    self.titles[k][d["id"]] = d["title"]
            mine = set()
            for a in d["authors"] or []:
                k = words(a)
                if len(k) >= 2:  # one word is a publisher or half a name, and neither tells who is meant
                    self.names.setdefault(k, " ".join(a.split()))
                    self.books[k].append({"id": d["id"], "title": d["title"]})
                    self.surnames[k[-1]].add(k)
                    mine.add(k[-1])
            self.other.append((set(words(f"{d['title']} {d.get('publisher') or ''}")) - mine, words(d["title"])))

    def a_subject(self, word: str) -> bool:
        """Spring and Kubernetes are in titles by other people, so alone they are read as subjects."""
        return any(word in used for used, _ in self.other)

    def a_title(self, w: tuple[str, ...]) -> bool:
        return any(w == t[i:i + len(w)] for _, t in self.other for i in range(len(t) - len(w) + 1))

    def exact(self, w: tuple[str, ...]) -> set:
        return {w} if w in self.names else set()

    def without_middle(self, w: tuple[str, ...]) -> set:
        """Robert Martin is Robert C. Martin, and R. Martin is anyone whose first name starts so, unless several people fit."""
        if len(w) == 2 and len(w[0]) == 1:
            return {k for k in self.surnames.get(w[1], ()) if k[0][0] == w[0]}
        return {k for k in self.surnames.get(w[-1], ()) if k[0] == w[0] and set(w) <= set(k)} if len(w) >= 2 else set()

    def alike(self, w: tuple[str, ...]) -> set:
        def slips(k):
            return sum(a != b for a, b in zip(w, k)) if len(k) == len(w) and all(near(a, b) for a, b in zip(w, k)) else 9
        if len(w) < 2:
            return set()
        whole = {k for k in self.names if slips(k) <= 2}
        return whole or {k for k in self.names if len(k) > len(w) and near(w[0], k[0]) and near(w[-1], k[-1])}


def _named_books(question: str, c: Catalogue) -> dict[int, str]:
    """The books whose title stands where only a source can stand. The longest title wins, so that an edition which is named is the only one."""
    for m in SOURCE.finditer(question):
        w = title_words(m["t"])
        for n in range(min(len(w), 30), 1, -1):
            if books := c.titles.get(w[:n]):
                return books
    return _summarised(question, c) if SUMMARISES.search(question) else {}


def _summarised(question: str, c: Catalogue) -> dict[int, str]:
    for pattern in (CERTAIN, MAYBE):
        best = (0, {})
        for m in pattern.finditer(question):
            typed = re.findall(r"\w+", m["t"])
            for n in range(min(len(typed), 30), 1 if pattern is CERTAIN else 2, -1):
                if (books := c.titles.get(title_words(" ".join(typed[:n])))) and (pattern is CERTAIN or typed[n - 1][:1].isupper() or typed[n - 1].isdigit()):
                    best = max(best, (n, books), key=lambda b: b[0])
                    break
        if best[0]:
            return best[1]
    return {}


def catalogue(scope: Scope) -> Catalogue:
    where, params = scope.where()
    return Catalogue(db.rows(f"SELECT d.id, d.title, d.authors, d.publisher FROM documents d WHERE {where}", params))


def _places(question: str):
    """The words where a name can stand, where in them it stands, and whether it can only be a source."""
    for pattern, at_end, source in ((AFTER, False, True), (BETWEEN, False, True), (OWNS, True, False), (BEFORE, True, False), (BY, False, False)):
        for m in pattern.finditer(question):
            for piece in re.split(r"\s+and\s+|\s*&\s*|\s+or\s+", m["n"]):
                if piece.split():
                    yield piece.split()[-4:] if at_end else piece.split()[:4], at_end, source


def _windows(tokens: list[str], at_end: bool):
    """The words from longest to shortest, and whether a name goes on beside them: the Martin in Martin Fowler is no surname."""
    for n in range(len(tokens), 0, -1):
        part = tokens[-n:] if at_end else tokens[:n]
        w = words(" ".join(part))
        # The "A." of an initial is a name, and the "a" of "a book" is not.
        if w and not {x for t in part if not INITIAL.match(t) for x in words(t)} & NOT_NAMES:
            rest = tokens[:-n] if at_end else tokens[n:]
            beside = (rest[-1] if at_end else rest[0]) if rest else ""
            cut = beside[:1].isupper() and not set(words(beside)) & (NOT_NAMES | {"does", "did", "do"})
            yield re.sub(r"['’]s$", "", " ".join(part).strip(" .\"'“”()")), w, cut


def _choose(asked: str, found: set, question: str, c: Catalogue, earlier: list[str]) -> tuple[set, str]:
    """A book named in the question, or the author the conversation was about, settles which of several people is meant."""
    plain = " ".join(words(question))
    # "in Clean Code" names a book. "about generative AI" is a subject, even when a book has that title.
    titled = {k for k in found if any(t and re.search(rf"\b(?:in|from|book|called|titled) (?:the )?(?:book )?{' '.join(t)}\b", plain) for t in (words(re.split(r"[:,]", b["title"])[0]) for b in c.books[k]))}
    if len(titled) == 1:
        return titled, ", because you named one of their books"
    for q in earlier:
        said = {k for k in found if f" {' '.join(k)} " in f" {' '.join(words(q))} "}
        if len(said) == 1:
            return said, ", as earlier in this conversation"
    return found, ""


def _similar(asked: str, found: set, question: str, c: Catalogue) -> Named:
    people = sorted(found, key=lambda k: (-len(c.books[k]), k))
    shown = [{"name": c.names[k], "question": question.replace(asked, c.names[k], 1), "books": c.books[k][:5], "count": len(c.books[k])} for k in people[:MAX_CHOICES]]
    if 1 < len(people) <= MAX_CHOICES:
        both = [c.names[k] for k in people]
        shown.append({"name": "Search both authors" if len(both) == 2 else f"Search all {len(both)} authors", "question": question.replace(asked, " and ".join(both), 1), "books": [], "count": 0})
    return Named(asked, "ask", [c.names[k] for k in people], choices=shown)


def resolve(question: str, c: Catalogue, earlier: list[str] = ()) -> Named | None:
    """The person a question asks about, or None when it names nobody as a source. `earlier` holds the questions of this conversation, newest first."""
    known, asked, why, unknown, corrected = [], [], [], [], question
    for tokens, at_end, source in _places(question):
        if any(a in " ".join(tokens) or " ".join(tokens) in a for a in asked):  # another pattern found the same place
            continue
        tries = list(_windows(tokens, at_end))
        # The same name first, for every length, and only then a name that looks like it.
        hit = next(((a, f, n) for n, rule in enumerate((c.exact, c.without_middle, c.alike)) for a, w, _ in tries if (f := rule(w))), None)
        if not hit:
            for a, w, cut in tries:
                if len(w) == 1 and not cut and (source or a[:1].isupper()) and not c.a_subject(w[0]):
                    if f := set(c.surnames.get(w[0], ())):
                        hit = a, f, 1
                    elif source and a[:1].isupper() and len(w[0]) >= 6 and (f := {k for s, ks in c.surnames.items() if near(w[0], s) for k in ks}):
                        return replace(_similar(a, f, question, c), close=False)  # half a name with a slip is too little to go on, even for one person
        if hit:
            a, found, how = hit
            told = ""
            if len(found) > 1:
                found, told = _choose(a, found, question, c, earlier)
                if len(found) > 1:
                    return _similar(a, found, question, c)
            k = next(iter(found))
            asked.append(a)
            known.append(k)
            corrected = corrected.replace(a, c.names[k], 1)
            if how or told:
                why.append(f"I read “{a}” as {c.names[k]}{told}.")
        elif source:
            n = next((i for i, t in enumerate(tokens) if not t[:1].isupper()), len(tokens))
            w = words(" ".join(tokens[:n]))
            if len(w) >= 2 and not set(w) & NOT_NAMES and not c.a_title(w):
                name = " ".join(tokens[:n]).strip(" .\"'“”")
                unknown += [name] if name not in unknown else []
    titled = _named_books(question, c)
    if known:
        known = list(dict.fromkeys(known))
        ids = {b["id"] for k in known for b in c.books[k]}
        why += [f"I found no book by “{u}”." for u in unknown]
        if titled and not ids & titled.keys():  # an author and a book by somebody else: the reader has to know which of the two was searched
            why.append(f"“{next(iter(titled.values()))}” is not by {' or '.join(c.names[k] for k in known)}, so I searched the books by {' and '.join(c.names[k] for k in known)}.")
        return Named(" and ".join(asked), "known", [c.names[k] for k in known], sorted(ids & titled.keys() or ids), " ".join(why), question=corrected)
    if titled:
        return Named("", "known", [], sorted(titled), question=question, titles=sorted(set(titled.values())))
    if unknown:
        return Named(" and ".join(unknown), "unknown", unknown, question=question)
    if THEIRS.search(question) or any(PRONOUN.search(m["n"]) for p in (AFTER, BETWEEN, BEFORE) for m in p.finditer(question)):
        for q in earlier:  # "What does he say about X?"
            if (n := resolve(q, c)) and n.status == "known" and n.people:
                return Named("", "known", n.people, n.documents, f"I searched the books by {' and '.join(n.people)}, as earlier in this conversation.", question=question)
    return None


# What is left of "summarise the paper" when the title is taken out. It finds nothing by itself.
EMPTY = set("summarise summarize summary overview outline main ideas points arguments of the a an this book paper report article document what is what's whats about me give in for please short brief called titled find get read by its it table contents".split())


def look_for(text: str, n: Named) -> str:
    """Search words inside chosen books. When only the title was given, the title is the subject."""
    found = topic(text, n)
    return found if not n.titles or set(re.findall(r"[\w'’]+", found.lower())) - EMPTY else ""


FILLER = re.compile(r"\b(?:according to|author|title|subject)\b\s*:?|\b(?:AND|OR)\b|[\"“”]", re.I)


def topic(text: str, n: Named) -> str:
    """Search words without the name. The books are chosen already, and a name in the words pulls up reference lists."""
    drop = {w for name in (*n.people, *n.titles, n.asked) for w in words(name)} - {"and"}
    kept = [t for t in FILLER.sub(" ", text).split() if not (set(words(t.replace("’s", "").replace("'s", ""))) & drop and set(words(t.replace("’s", "").replace("'s", ""))) <= drop)]
    return " ".join(kept).strip(" ,.;:?()")
