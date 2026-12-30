"""What code can work out from a small table of made-up data, so that no model judges a sum. At the end: which numbers of a sentence have an origin.

The list is short and fixed. A model only names one of these measures and the columns it needs. Code writes the question for it, works out the
answer and compares the reply with it. Nothing that a model wrote is ever run.
"""
import math
import random
import re
from dataclasses import dataclass

YES, NO = {"yes", "y", "1", "true", "relevant"}, {"no", "n", "0", "false", "not relevant", "irrelevant"}
SMOOTH = 60  # the usual constant of reciprocal rank fusion
# measure: (question, how many columns it reads). The question is written here, so that it always asks for what code works out.
MEASURES = {
    "precision": ("What is the precision of this result list?", 1),
    "recall": ("What is the recall of this search?", 2),
    "reciprocal_rank": ("What is the reciprocal rank of this result list?", 1),
    "ndcg": ("What is the nDCG of this result list?", 1),
    "average": ("What is the average of the {0} column?", 1),
    "rank_fusion": ("Which row comes first after reciprocal rank fusion?", 2),
}
ABOUT = ("`precision`, `reciprocal_rank` and `ndcg` read one column with yes or no for relevant, with the rows in the order of the list. `recall` reads two columns with yes or no: returned, and relevant. "
         "`average` reads one column of numbers. `rank_fusion` reads two columns with the rank of each row in two lists")


@dataclass(frozen=True)
class Answer:
    text: str                    # what the reader should have said, such as "0.6"
    how: str                     # the working, in one sentence
    value: float | None = None   # None when the answer is the name of a row
    share: bool = False          # between 0 and 1, so it can also be said in percent


def number(cell: str) -> float | None:
    m = re.fullmatch(r"\s*[^\d\s.-]?\s*(-?\d+(?:[.,]\d{3})*(?:\.\d+)?|-?\.\d+)\s*(?:%|[a-zA-Z]{1,8})?\s*", cell)
    try:
        return float(re.sub(r",(?=\d{3})", "", m[1])) if m else None
    except ValueError:
        return None


def _flags(cells: list[str]) -> list[bool] | None:
    low = [" ".join(c.lower().split()) for c in cells]
    return [c in YES for c in low] if all(c in YES | NO for c in low) else None


GRADES = {g: i for i, g in enumerate(("none", "very low", "low", "medium-low", "medium", "medium-high", "high", "very high"))} | {"poor": 1, "fair": 3, "good": 5, "excellent": 7, "weak": 1, "strong": 6, "moderate": 4, "slow": 1, "fast": 6}
LESS = re.compile(r"\b(?:latency|time|delay|cost|price|errors?|memory|storage|loss|lost|missed|misses|failures?|duplicates?|noise|slow\w*)\b", re.I)  # of these, less is better


def grades(cells: list[str]) -> list[float] | None:
    """The cells of a column as numbers that can be put in order, or None when they have none, such as names."""
    low = [" ".join(c.lower().replace("\u2013", "-").split()) for c in cells]
    if all(c in GRADES for c in low):
        return [float(GRADES[c]) for c in low]
    if (yes := _flags(cells)) is not None:
        return [float(x) for x in yes]
    found = [number(c) for c in cells]
    return None if None in found else found


def one_look(columns: list[str], rows: list[list[str]]) -> str:
    """Why a choice from this table takes no thought, or nothing when it does. A row that is best at everything, or a table with one thing to compare, answers it at one look."""
    judged = [[-x for x in g] if LESS.search(h) else g for i, h in enumerate(columns) if i and (g := grades([r[i] for r in rows])) and len(set(g)) > 1]
    if len(judged) < 2:
        return "the table needs two columns to weigh against each other, with a number, yes and no, or low, medium and high in every cell"
    if any(all(g[i] == max(g) for g in judged) for i in range(len(rows))):
        return "one row is best at everything, so there is nothing to weigh"
    return ""


def _say(x: float) -> str:
    return f"{x:.3f}".rstrip("0").rstrip(".")


def question(measure: str, uses: list[str]) -> str:
    """The unit in a heading, as in "Latency (ms)", is not said."""
    return MEASURES[measure][0].format(*(" ".join(re.sub(r"\([^)]*\)", " ", u).split()) for u in uses))


def work_out(measure: str, columns: list[str], rows: list[list[str]], uses: list[str]) -> Answer | None:
    """The answer, or None when this table can not give one."""
    names = [" ".join(c.lower().split()) for c in columns]
    at = [names.index(u) for u in (" ".join(x.lower().split()) for x in uses) if u in names]
    if measure not in MEASURES or len(at) != len(uses) or len(set(at)) != MEASURES[measure][1] or not rows or any(len(r) != len(columns) for r in rows):
        return None
    cells = [[r[i] for r in rows] for i in at]
    if measure == "average":
        found = [number(c) for c in cells[0]]
        if None in found:
            return None
        mean = sum(found) / len(found)
        return Answer(_say(mean), f"Add up the {len(found)} values and divide by {len(found)}: {_say(sum(found))} / {len(found)} = {_say(mean)}.", mean)
    if measure == "rank_fusion":
        ranks = [[number(c) for c in col] for col in cells]
        if any(x is None or x < 1 or x != int(x) for col in ranks for x in col):
            return None
        firsts = []
        for k in (SMOOTH, 1):  # the constant is a choice, so the first row has to be the first with a small one too
            score = [1 / (k + a) + 1 / (k + b) for a, b in zip(*ranks)]
            best = sorted(range(len(score)), key=lambda i: -score[i])
            if len(best) > 1 and math.isclose(score[best[0]], score[best[1]], rel_tol=1e-9):
                return None
            firsts.append(best[0])
        if firsts[0] != firsts[1] or 0 in at:  # the first column has to name the row
            return None
        a, b = (int(col[firsts[0]]) for col in ranks)
        return Answer(rows[firsts[0]][0], f"Each list gives a row 1 / ({SMOOTH} + its rank). {rows[firsts[0]][0]} has ranks {a} and {b}, which gives the largest sum.")
    flags = [_flags(col) for col in cells]
    if None in flags:
        return None
    if measure == "recall":
        returned, relevant = flags
        both, all_ = sum(a and b for a, b in zip(returned, relevant)), sum(relevant)
        return Answer(_say(both / all_), f"{both} of the {all_} relevant rows were returned, so {both} / {all_} = {_say(both / all_)}.", both / all_, True) if all_ else None
    hits = flags[0]
    if not any(hits):
        return None
    if measure == "precision":
        return Answer(_say(sum(hits) / len(hits)), f"{sum(hits)} of the {len(hits)} rows are relevant, so {sum(hits)} / {len(hits)} = {_say(sum(hits) / len(hits))}.", sum(hits) / len(hits), True)
    first = hits.index(True) + 1
    if measure == "reciprocal_rank":
        return Answer(_say(1 / first), f"The first relevant row is number {first}, so 1 / {first} = {_say(1 / first)}.", 1 / first, True)
    gain = lambda xs: sum(1 / math.log2(i + 2) for i, x in enumerate(xs) if x)  # noqa: E731. With yes and no, both usual formulas for the gain agree
    got, best = gain(hits), gain(sorted(hits, reverse=True))
    return Answer(_say(got / best), f"The list gains {_say(got)}, and the best order of the same rows gains {_say(best)}, so {_say(got)} / {_say(best)} = {_say(got / best)}.", got / best, True)


TRIES = 200
# The words by which a passage shows that it explains a measure, the most special one first.
SPEAKS_OF = {"rank_fusion": re.compile(r"\breciprocal rank fusion\b|\bRRF\b"), "ndcg": re.compile(r"\bn?DCG\b", re.I), "reciprocal_rank": re.compile(r"\breciprocal rank\b(?! fusion)|\bMRR\b", re.I), "recall": re.compile(r"\brecall\b", re.I), "precision": re.compile(r"\bprecision\b", re.I)}


def table_for(measure: str, seed: int) -> dict | None:
    """A small table for a measure, with an answer that takes work, or None. The same seed gives the same table. The tries are counted, so that nobody ever waits for a table that can not be made."""
    rng, names = random.Random(seed), [f"Document {x}" for x in "ABCDE"]
    yes = lambda flags: ["yes" if f else "no" for f in flags]  # noqa: E731
    for _ in range(TRIES):
        if measure == "rank_fusion":
            a, b = rng.sample(range(1, 5), 4), rng.sample(range(1, 5), 4)
            t = {"setting": "A search for words and a search for meaning ranked the same four documents.", "columns": ["Document", "Rank by words", "Rank by meaning"], "rows": [[n, str(x), str(y)] for n, x, y in zip(names, a, b)], "uses": ["Rank by words", "Rank by meaning"]}
            if a.index(1) != b.index(1) and work_out(measure, t["columns"], t["rows"], t["uses"]):
                return t  # each list has another first document, so one list alone does not tell
            continue
        flags = [rng.random() < 0.5 for _ in names]
        if measure == "recall":
            back = [rng.random() < 0.6 for _ in names]
            if 0 < sum(a and b for a, b in zip(flags, back)) < sum(flags) and sum(back) < len(names):
                return {"setting": "Five documents were in the store, and a search returned some of them.", "columns": ["Document", "Returned", "Relevant"], "rows": [list(r) for r in zip(names, yes(back), yes(flags))], "uses": ["Returned", "Relevant"]}
        elif 1 < sum(flags) < len(flags) and not flags[0]:
            return {"setting": "A search returned five documents, in this order.", "columns": ["Document", "Relevant"], "rows": [list(r) for r in zip(names, yes(flags))], "uses": ["Relevant"]}
    return None


FRACTION = re.compile(r"(\d+(?:\.\d+)?)\s*(?:/|out of|of the|of|over)\s*(\d+(?:\.\d+)?)")
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|per ?cent\b)")
PLAIN = re.compile(r"(?<![\w.])-?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?![\w%]|\.\d)")
MANY = 3  # more different results than this in one reply is a list of guesses


def agrees(reply: str, answer: Answer) -> bool | None:
    """Whether the reply has the right result, or None when it gives no result at all."""
    if answer.value is None:
        words = lambda t: f" {' '.join(re.findall(r'[^\W_]+', t.lower()))} "  # noqa: E731
        return True if words(answer.text) in words(reply) else None
    rest, found = reply, []
    if re.search(r"\d", tail := rest.rpartition("=")[2]):  # "(20 + 30) / 2 = 25" shows its working, and the result comes last
        rest = tail
    if answer.share:
        found = [float(a) / float(b) for a, b in FRACTION.findall(rest) if float(b)]
        rest = FRACTION.sub(" ", rest)
        found += [float(p) / 100 for p in PERCENT.findall(rest)]
    alone = [float(x.replace(",", "")) for x in PLAIN.findall(PERCENT.sub(" ", rest) if answer.share else rest.replace("%", " "))]
    # A whole number in a sentence about a share is mostly a count, such as "3 rows are relevant", unless the share itself is 0 or 1.
    found += [x for x in alone if not answer.share or x != int(x) or (x in (0, 1) and answer.value in (0, 1))]
    different = {round(x, 2) for x in found}
    if not found:
        return None
    near = max(0.0051, abs(answer.value) * 0.01) if not answer.share else 0.0051  # two decimals are enough
    return len(different) <= MANY and any(abs(x - answer.value) <= near for x in found)


# --- numbers in a sentence, for the executive advisor: does this amount stand in a page, or in what the reader typed?

SCALES = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9, "trillion": 1e12}
GLUED = re.compile(r"\b(USD|EUR|GBP|CAD|CHF|INR)(?=\d)", re.I)  # "EUR40" is an amount, and "BM25" is a name
WRITTEN = re.compile(r"(?<![A-Za-z\d])(?<![A-Za-z]-)(?<!\d[.,])(\d+(?:[.,]\d+)*)(?:\s?(thousand|million|billion|trillion)\b|(k|m|bn)\b|\s?(?:%|per ?cent\b))?", re.I)
UNKNOWN = "has a number that stands neither in its passage nor in the question"


def _worth(digits: str) -> float | str:
    """1,200 and 1200 are one number. What is none, such as 3.4.1, stays as it is written."""
    try:
        return float(re.sub(r",(?=\d{3}(?:\D|$))", "", digits))
    except ValueError:
        return digits


def amounts(text: str) -> dict[float | str, str]:
    """The numbers of a text by what they are worth, each as it is written first. A number inside a name is none."""
    out: dict[float | str, str] = {}
    for m in WRITTEN.finditer(GLUED.sub(r"\1 ", text)):
        n, scale = _worth(m[1]), SCALES.get((m[2] or m[3] or "").lower())
        out.setdefault(round(n * scale, 6) if scale and isinstance(n, float) else n, m[0])
    return out


def unknown(text: str, known: str) -> list[str]:
    """The numbers of a text that stand nowhere in what is known. "40 million" is not backed by "40 billion". Numbers in words, such as half, are not seen here."""
    have = amounts(known).keys() | {_worth(m[1]) for m in WRITTEN.finditer(GLUED.sub(r"\1 ", known))}
    return [written for n, written in amounts(text).items() if n not in have]


# --- what the reader says they have, for the executive advisor. Code reads it and does the sums, so no model can drop a number or work one out

IN_WORDS = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
_N = rf"(?:\d+(?:[.,]\d+)*|{'|'.join(IN_WORDS)})"
MONEY = re.compile(r"(?:(?:US|CA|C|A)?[$€£]\s?\d+(?:[.,]\d+)*(?:\s?(?:thousand|million|billion|bn|k|m)\b)?|\b(?:USD|EUR|GBP|CAD|CHF|INR)\s?\d+(?:[.,]\d+)*(?:\s?(?:thousand|million|billion|bn|k|m)\b)?"
                   r"|\b\d+(?:[.,]\d+)*(?:\s?(?:thousand|million|billion|bn|k|m))?\s(?:dollars|euros|pounds|USD|EUR|GBP|CAD|CHF|INR)\b)", re.I)
RATE = re.compile(r"^\s*(?:(?:an?|per|each|every)\s|/)", re.I)  # "$400 a month" is a price and no budget
ROLE = r"(?:engineers?|developers?|people|persons?|analysts?|designers?|scientists?|consultants?|specialists?|librarians?|employees|colleagues|staff)"
SPAN = r"(?P<unit>day|week|month|quarter|year)s?"
PEOPLE = re.compile(rf"\b(?P<n>{_N})\s+(?P<who>(?:[a-z-]+\s+)?{ROLE})\b(?:\s+(?:for|over|during)\s+(?P<t>{_N})\s+{SPAN}\b)?", re.I)
TIME = re.compile(rf"\b(?:for|in|within|over|have|has|got|and)\s+(?P<t>{_N})\s+{SPAN}\b", re.I)
LASTS = re.compile(rf"\b(?P<t>{_N})[\s-]+{SPAN}\b", re.I)
WEEKS = {"week": 1, "month": 52 / 12, "quarter": 13, "year": 52}


@dataclass(frozen=True)
class Given:
    text: str                      # as the page shows it
    origin: str                    # yours: the reader typed it. derived: code worked it out from that


def _count(written: str) -> float:
    n = IN_WORDS.get(written.lower(), 0) or _worth(written)
    return n if isinstance(n, float | int) else 0


def times(text: str) -> set[tuple[float, str]]:
    """Every length of time in a text. The two of "two engineers" is no origin for "two months"."""
    return {(_count(m["t"]), m["unit"].lower()) for m in LASTS.finditer(text)}


def _many(n: float, one: str) -> str:
    return f"{_say(n)} {one if n == 1 else one + 's'}"


def given(typed: str) -> list[Given]:
    """The money, the people and the time that the reader named, and the few sums that follow. Nothing is assumed: without people and a time in one phrase there is no capacity."""
    money = next((m for m in MONEY.finditer(typed) if not RATE.match(typed[m.end():])), None)
    people, time = PEOPLE.search(typed), None
    if people and people["t"]:
        time = people
    else:
        time = TIME.search(typed)
    out = [Given(money[0], "yours")] if money else []
    n, t = _count(people["n"]) if people else 0, _count(time["t"]) if time else 0
    unit = time["unit"].lower() if time else ""
    if n:
        out.append(Given(" ".join(people[0].split()), "yours"))
    if t and time is not people:
        out.append(Given(f"{' '.join(time['t'].split())} {unit}{'' if t == 1 else 's'}", "yours"))
    if n > 1 and t and time is people:
        who = people["who"].split()[-1].lower()
        who = "person" if who in ("people", "persons", "employees", "colleagues", "staff") else who.removesuffix("s")
        out.append(Given(f"{_say(n)} × {_many(t, unit)} = {_many(n * t, f'{who}-{unit}')} of work", "derived"))
    if money and t > 1 and (sum_ := next((x for x in amounts(money[0]) if isinstance(x, float)), 0)):
        each = float(f"{sum_ / t:.3g}")
        sign = re.match(r"[^\d\s]*", money[0])[0]
        out.append(Given(f"{'' if math.isclose(each * t, sum_) else 'about '}{sign}{each:,.0f}{'' if sign else ' ' + money[0].split()[-1]} a {unit}", "derived"))
    if t and (half := t * WEEKS.get(unit, 0) / 2) >= 2:
        out.append(Given(f"half of the time is about {_many(round(half), 'week')}", "derived"))
    return out
