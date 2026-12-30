"""A small example with the reader's own numbers, such as 60 documents of 2,000 words.

Nothing in it is a statement on the subject, which only a page can back.

No page holds that example, so it was refused as not covered. Now code takes the numbers out of the question, a model says which parts the
subject works with and how large one is usually, and code finds the sums and does them. The model never writes a sum, because a small one divided words by documents. What it assumes is shown as an assumption.
The block has a label of its own, no citation, and is never counted among the statements that are backed by a page.
"""
import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field, create_model

from . import blocks

LABEL = "Illustration, built from your numbers and not from your library"
CHUNK = 250.0  # words, a usual size
MOST = 4  # numbers of the reader in one example
TIMES = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "billion": 1e9}
AMOUNT = re.compile(r"(?<![\w.,])(\d+(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(thousand|million|billion|k|m)?\s+([^\W\d_][\w-]*(?:\s+[^\W\d_][\w-]*){0,2})", re.I)
ENDS = re.compile(r"\s*\b(?:and|or|of|in|on|at|for|with|that|which|to|from|by|per|each|is|are|was|were|has|have|as|i|we|they|it|then|so|how|what|help|long|explain|show)\b.*$", re.I)
SPEECH = re.compile(r"^(?:min(?:ute)?s?|sec(?:ond)?s?|sentences?|bullets?|points?|parts?|ways?|reasons?|things?|examples?|steps?|options?)$", re.I)  # how to answer, and not what about
ASKS = re.compile(r"\b(?:examples?|suppose|imagine|assum(?:e|ing)|let(?:['’]s| us) say|say (?:i|we)|if (?:i|we|you|there)|when (?:i|we) have|(?:i|we) have|given|illustrate|walk me through)\b", re.I)
CLAUSE = re.compile(r",?\s*\b(?:for example|for instance|such as|if (?:i|we|you|there)|suppose|imagine|assuming|let(?:['’]s| us) say|say (?:i|we)|given|with (?:an? )?example)\b.*$", re.I | re.S)


def own_numbers(question: str) -> list[tuple[str, float]]:
    """What the reader counts, as ("documents", 100). Empty when the question brings no example, so that a number in passing starts nothing."""
    out: dict[str, float] = {}
    for n, by, what in AMOUNT.findall(question):
        name = ENDS.sub("", what).strip().lower()
        if name and not SPEECH.match(name) and (value := float(n.replace(",", "")) * TIMES.get(by.lower(), 1)) > 0:
            out.setdefault(name, value)
    return list(out.items())[:MOST] if len(out) > 1 or ASKS.search(question) else []


def without_example(question: str) -> str:
    """The question for the search, without the part that only the reader's numbers can answer. As it was when nothing else is left."""
    kept = []
    for x in re.split(r"(?<=[.!?])\s+", question.strip()):
        if AMOUNT.search(x):
            x = CLAUSE.sub("", x).strip()
            x = x if x and not AMOUNT.search(x) else ""
            x = f"{x.rstrip(' ,.')}?" if x and x[-1] not in ".!?" else x
        kept += [x] if len(x.split()) > 1 or x.endswith("!") else []
    left = " ".join(kept)
    return left if len(re.findall(r"\w+", left)) >= 3 else question


# "60 documents of 2,000 words" and "3 sessions each" say how much one of the others has.
IN_EACH = re.compile(r"\b(?:of|with)\s+(?:about\s+|around\s+)?$", re.I), re.compile(r"^\s*(?:each|apiece|per\b|in (?:each|every)\b|a piece)", re.I)


def in_each(question: str, given: list[tuple[str, float]]) -> str:
    """The id of the number that says how much one of the others has, when the words show it. Then no model has to guess."""
    names, found = [n for n, _ in given], set()
    for m in AMOUNT.finditer(question):
        name = ENDS.sub("", m[3]).strip().lower()
        after = question[m.start(3) + len(name):]
        # "with 3 sessions" alone says nothing, and "of 2,000 words" does.
        if name in names and (IN_EACH[1].match(after) or (IN_EACH[0].search(question[:m.start()]) and re.search(r"\bof\s+(?:\w+\s+)?$", question[:m.start()], re.I))):
            found.add(f"g{names.index(name) + 1}")
    return found.pop() if len(found) == 1 and len(given) > 1 else ""


def form(given: int) -> type[BaseModel]:
    """Only choices, one name and one size. There is no place for a sum or for a result."""
    ids = [f"g{i}" for i in range(1, given + 1)]
    return create_model("Example", part=(str, ...), amount=(Literal[tuple(ids)], ...), size=(Annotated[float, Field(gt=0, le=1e9)], ...), way=(Literal["so_many_in_one_part", "so_many_parts_in_each"], ...),
                        other=(Literal[tuple(["", *ids])], ...), belongs=(Literal["each_has_the_amount", "they_share_the_amount", "not_at_all"], ...), simple=(str, ...))


TEXT, SEARCHES = {"words", "tokens"}, re.compile(r"\b(?:search\w*|retriev\w*|embedd\w*|vectors?|index\w*|chunk\w*|rag)\b", re.I)


def usual(given: list[tuple[str, float]], subject: str) -> dict | None:
    """Text that is searched is cut into chunks. That is the example most people bring here, so it needs no model."""
    if not SEARCHES.search(subject) or not (at := next((i for i, (n, v) in enumerate(given, 1) if n in TEXT and v > CHUNK), None)):
        return None
    other = next((i for i in range(1, len(given) + 1) if i != at), None)
    return {"part": "chunk", "amount": f"g{at}", "size": CHUNK, "way": "so_many_in_one_part", "other": f"g{other}" if other else "", "belongs": "each_has_the_amount" if other else "not_at_all", "simple": "chunks do not overlap"}


def say(x: float) -> str:
    return f"{x:,.2f}".rstrip("0").rstrip(".") if x != int(x) else f"{int(x):,}"


def one(name: str) -> str:
    """"documents" as "document". Good enough for the names of things that are counted."""
    return re.sub(r"(?<=[a-z]{2})(?:(?<=ch|sh|ss)es|(?<=x)es|ies|(?<!s)s)$", lambda m: "y" if m[0] == "ies" else "", name)


def many(name: str) -> str:
    return re.sub(r"(?<![aeiou])y$", "ie", name) + ("es" if re.search(r"(?:ch|sh|ss|x)$", name) else "s")


def _words(x: str, most: int) -> str:
    """A few words without a number, or nothing. A number in them would be one that nobody worked out."""
    x = " ".join(x.split()).strip(" .:")
    return x[:1].lower() + x[1:] if x and not re.search(r"\d", x) and len(x.split()) <= most and "NOT_FOUND" not in x else ""


def work_out(f: dict, given: list[tuple[str, float]], each: str = "") -> tuple[blocks.Illustration | None, str]:
    """The example with its sums, which code chooses by what belongs to what, or None and what is wrong with the form. `each` is what `in_each` found in the words of the reader."""
    part, at = one(_words(f["part"], 2)), {f"g{i}": x for i, x in enumerate(given, 1)}
    amount, other, how = f["amount"], f["other"], f["belongs"]
    if other and other != amount and how == "they_share_the_amount" and part == one(at[other][0]) and not each:  # rows over shards are the whole example
        (what, n), (among, k) = at[amount], at[other]
        return blocks.Illustration(label=LABEL, yours=[f"{say(v)} {name}" for name, v in given], assumed=["every one has the same share"], sums=[blocks.Sum(text=f"{what[:1].upper()}{what[1:]} in one {one(among)}", sum=f"{say(n)} ÷ {say(k)} = {say(n / k)}")]), ""
    if not part or part in (one(n) for n, _ in given):
        return None, "`part` has to be a new thing that the person does not count, in one or two words and without a number"
    if each:
        amount, other, how = each, other if other and other != each else next(g for g in at if g != each), "each_has_the_amount"
    elif len(given) > 1 and (not other or other == amount or how == "not_at_all"):
        return None, "use two numbers of the person, one in `amount` and another one in `other`, and say how they belong together"
    (what, n), size, sums = at[amount], f["size"], []
    cuts = f["way"] == "so_many_in_one_part"

    def add(text: str, a: float, by: str, b: float, whole: bool = False) -> float:
        r = {"×": a * b, "÷": a / b}[by]
        up = float(-(-r // 1)) if whole else r  # three and a half chunks are four
        sums.append(blocks.Sum(text=text, sum=f"{say(a)} {by} {say(b)} = {say(r)}" + (f", so {say(up)}" if say(r) != say(up) else "")))
        return up

    def parts(text: str, x: float) -> float:
        return add(text, x, "÷", size, True) if cuts else add(text, x, "×", size)
    names = many(part)[:1].upper() + many(part)[1:]
    held = n / at[other][1] if other and how == "they_share_the_amount" else n
    if size == 1 or (cuts and size >= held):
        return None, "the size has to be a usual one that is smaller than the amount, and not one"
    if other and other != amount and how == "each_has_the_amount":
        add(f"{names} in all", parts(f"{names} in one {one(at[other][0])}", n), "×", at[other][1])
    elif other and other != amount and how == "they_share_the_amount":
        parts(f"{names} in one {one(at[other][0])}", add(f"{what[:1].upper()}{what[1:]} in one {one(at[other][0])}", n, "÷", at[other][1]))
    else:
        parts(f"{names} in all", n)
    assumed = [f"{say(size)} {what} in one {part}" if cuts else f"{say(size)} {many(part)} in each {one(what)}", *filter(None, [_words(f["simple"], 8)])]
    return blocks.Illustration(label=LABEL, yours=[f"{say(v)} {name}" for name, v in given], assumed=assumed, sums=sums), ""
