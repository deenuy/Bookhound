"""What counts as a good interview question. A model writes them, and these rules decide which ones the reader sees.

A person who interviews asks one thing in one sentence. So a question that breaks a rule is dropped. It is never cut or mended, because half of
a bad question is not a good one.
"""
import re

from ..llm import offline

MOST_WORDS = 15
ASKS = r"(?:what|which|why|how|when|where|who|whose|whom|do|does|did|is|are|was|were|can|could|should|would|will|has|have|had)"
STARTS = re.compile(rf"^{ASKS}\b", re.I)
AND_WHY = re.compile(r",? and why\?$", re.I)          # "Which size would you ship, and why?" is one decision with its reason
DECIDES = re.compile(r"^(?:which|would you|should)\b|^what\b.*\b(?:would|should|do) (?:you|we|i)\b", re.I)
TWO = re.compile(rf"\b(?:and|or|but|then)\s+(?:also\s+)?{ASKS}\b", re.I)
INSIDE = re.compile(r",(?!\d{3}(?!\d))|[;:!()\"“”\[\]|\u2013\u2014\n]|\.(?!\d)|\s-\s")  # a comma begins a second thought, but not in 40,000, and brackets hold an explanation
WANTS_NUMBER = re.compile(r"\bhow (?:many|much)\b|\b(?:calculate|compute|work out|sum|total|average|mean|median|percentage)\b|\bwhat (?:is|are) the (?:\w+ ){0,3}(?:precision|recall|ndcg|score|rate|value|number|reciprocal rank)\b", re.I)


# "Which has the highest recall?" is answered by one cell, and "the best balance" by one row.
READ_OFF = re.compile(r"\b(?:highest|lowest|most|least|fastest|slowest|largest|smallest|biggest|greatest|fewest|cheapest|best (?:balance|overall|mix|combination)|most balanced|overall best|balances? (?:both|best))\b", re.I)


DIAGRAM = "Can you explain this diagram in your own words?"  # always the same words, so that a reply to it is known to be about the picture


def one_question(text: str) -> bool:
    """One sentence that asks one thing, with at most 15 words, a question mark at the end and nothing before the question."""
    if not isinstance(text, str) or "\n" in text.strip():
        return False
    q = " ".join(text.split())
    body = AND_WHY.sub("?", q) if DECIDES.search(q) else q
    return q.endswith("?") and q.count("?") == 1 and 3 <= len(q.split()) <= MOST_WORDS and bool(STARTS.match(q)) and not INSIDE.search(body) and not TWO.search(body)


def same(a: str, b: str) -> bool:
    x, y = set(offline.terms(a)), set(offline.terms(b))
    return " ".join(a.lower().split()) == " ".join(b.lower().split()) or bool(x and y and len(x & y) / len(x | y) > 0.7)


def asked_before(q: str, before: list[str]) -> bool:
    return any(same(q, b) for b in before)
