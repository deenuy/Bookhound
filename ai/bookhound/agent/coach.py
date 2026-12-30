"""The interview coach: the same answer from the same passages, written to be said aloud.

It has two steps of its own in the graph. `brief` stands before the writer and chooses the form: half a minute, two minutes, or the order that a
design question asks for. `shorten` stands after it and counts. Search, writer and check are the ones of Ask Bookhound, so a sentence that
the coach gives needs a passage like any other. What no passage backs, such as an analogy, is not offered.

Used only when the owner has turned on FEATURE_PERSONA_AGENTS.
"""
import re
import time

from langgraph.config import get_stream_writer
from pydantic import BaseModel, Field

from .. import errors, log, prompts
from ..config import settings
from ..llm import models, offline
from . import blocks, kinds, nodes
from .state import State

_log = log.get()

EASY, LONG = 15, 18  # words in a sentence: the most in what the coach gives to say, and too long to say in one breath
PACE = 135           # words a minute, a calm speaking voice

DESIGN = re.compile(r"^how\s+(?:would|do|should|can)\s+(?:you|i|we|one)\s+(?:design|architect)\b|^(?:please\s+)?(?:design|architect)\s+(?:an?|the|your|our|me|us)\b|\bsystem design (?:of|for)\b|\bhow would (?:you|i|we) build\b", re.I)
TWO_MINUTES = re.compile(r"\b(?:two|2)[ -]?min(?:ute)?s?\b", re.I)
# These ask for something that the reader lived through, and no book holds that.
PERSONAL = re.compile(r"^(?:tell me about (?:a time|yourself|your)\b|(?:describe|give (?:me )?an example of) (?:a (?:time|situation)|your)\b|walk me through your\b|(?:have|did) you ever\b|what (?:is|was|are|were) your\b|why (?:do|did) you (?:want|leave)\b)"
                      r"|\ba time (?:when|that|where) you\b", re.I)


def is_on() -> bool:
    return settings().feature_persona_agents and settings().answer_mode == "blocks"


def form_for(question: str, kind: str, long: bool) -> str:
    """The kind of answer the coach gives. A list of books stays one, and a question about the reader's own life is answered by `own`, before anything is written."""
    if kind == "navigational":
        return kind
    long = long or bool(TWO_MINUTES.search(question))
    if DESIGN.search(question.strip()):
        return "spoken_design"
    if kind == "comparison":
        return "spoken_versus_long" if long else "spoken_versus"
    return "spoken_long" if long else "spoken"


def brief(s: State) -> State:
    """Chooses the form, without a model. Without one there is no form to fill in, and the answer is the usual one."""
    if models.is_offline():
        return {}
    asked = s.get("asked") or s["question"]
    kind = kinds.of(asked, s["question"], s.get("named"), bool(s["scope"].document_id), s.get("earlier", []))
    return {"kind": form_for(asked, kind, s.get("long", False)), "shortened": False}


def own(s: State) -> State:
    """A question on what the reader lived through. No book holds that, so nothing is searched and no model is asked: the page offers the reader's own stories.
    They are not read here, and never reach a prompt, a trace or the saved answer. To the rest of the program it is a question back to the reader."""
    nodes._step("stories", "A question about you, and not about your library")
    out = nodes._answered(s, "unanswerable", [blocks.Abstain(reason="This question is about you.", library_boundary="Your library can not answer it, and nothing is made up. Tell it with a story of your own.")])
    return out | {"evidence": [], "named": None, "revisions": 0, "checked": time.monotonic(), "checks": {"answered": False, "asked_back": True, "claims": 0, "unsupported": []}}


def split(text: str) -> list[str]:
    return [x for x in re.split(r"(?<=[.!?])\s+", text.strip()) if x]


def words(text: str) -> int:
    return len(re.findall(r"[^\W_]+(?:[-'’.][^\W_]+)*", text))


def counts(texts: list[str], most: int = LONG) -> dict[str, float]:
    """What code can say about how a text sounds: its length, and how long its sentences are. `long` counts those with more than `most` words."""
    each = [n for t in texts for x in split(t) if (n := words(x))]
    total = sum(each)
    return {"words": total, "seconds": round(total * 60 / PACE), "sentences": len(each), "average": round(total / len(each), 1) if each else 0,
            "easy": round(sum(n <= EASY for n in each) / len(each), 2) if each else 0, "long": sum(n > most for n in each)}


# Pictures and set phrases that somebody who learned English later may not know, and what to say in their place. Code puts them right, so no model is asked.
IDIOMS = {"under the hood": "inside", "the best of both worlds": "the strengths of both", "best of both worlds": "strengths of both", "a silver bullet": "an answer to everything", "silver bullet": "answer to everything",
          "a double-edged sword": "good and bad at once", "double-edged sword": "choice with a price", "the sweet spot": "the best point", "sweet spot": "best point", "rules of thumb": "simple rules", "rule of thumb": "simple rule", "low-hanging fruit": "easy gains",
          "out of the box": "without any setup", "at the end of the day": "in the end", "in a nutshell": "in short", "the bottom line is": "the result is", "by and large": "mostly", "a ton of": "a lot of", "tons of": "many", "a piece of cake": "easy",
          "boils down to": "comes down to", "boil down to": "come down to", "shines when": "works best when", "shine when": "work best when", "shines at": "is best at", "shine at": "are best at", "falls short": "does not do enough", "fall short": "do not do enough",
          "go hand in hand": "belong together", "goes hand in hand": "belongs together", "bridges the gap between": "connects", "bridge the gap between": "connect", "on the fly": "as it runs", "from scratch": "from the start", "a game changer": "a big change", "game changer": "big change",
          "cut corners": "leave steps out", "the heavy lifting": "most of the work", "heavy lifting": "hard work", "the devil is in the details": "the details decide", "a needle in a haystack": "one small thing among many", "back to square one": "back to the start", "in the long run": "over time"}
IDIOM = re.compile(rf"\b(?:{'|'.join(re.escape(x) for x in sorted(IDIOMS, key=len, reverse=True))})\b", re.I)


def plainly(text: str) -> str:
    """The same sentence without set phrases."""
    return IDIOM.sub(lambda m: IDIOMS[m[0].lower()] if m[0][0].islower() else IDIOMS[m[0].lower()].capitalize(), text)


HALVES = re.compile(r";\s+|,\s+(?=(?:but|so|yet)\s)", re.I)  # both sides of one of these are sentences by themselves


def in_two(text: str, most: int = EASY) -> str:
    """A long sentence as two short ones, where the words allow it without a change. What is left too long goes to the model."""
    out = []
    for x in split(text):
        halves = HALVES.split(x)
        if words(x) > most and len(halves) == 2 and all(words(h) >= 4 for h in halves):
            x = f"{halves[0]}. {halves[1][:1].upper()}{halves[1][1:]}"
        out.append(x)
    return " ".join(out)


class Shorter(BaseModel):
    n: int
    text: str


class Shorten(BaseModel):
    sentences: list[Shorter] = Field(max_length=18)


NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


def same_thing(new: str, old: str) -> bool:
    """A shorter sentence may leave words out. It may not bring a number, or mostly other words, because its citation is the old one."""
    longest = lambda t: max((words(x) for x in split(t)), default=0)  # noqa: E731
    return 0 < longest(new) < longest(old) and set(NUMBER.findall(new)) <= set(NUMBER.findall(old)) and offline.overlap(new, old) >= 0.6


def _aloud(made: list) -> list:
    """What is said aloud: the first sentence and the script, or the lines of a briefing (executive.py)."""
    if script := next((b for b in made if b.type == "script"), None):
        return [*(x for b in made if b.type == "summary" and not b.own for x in b.sentences), *script.sentences]
    return [x for b in made if b.type == "brief" for x in (b.so_what, *b.reasons, *b.say, b.pick) if x]


def _said_anew(s: State, made: list, new: list) -> State:
    """The answer with the new words, on the page and in its text."""
    get_stream_writer()({"type": "blocks", "blocks": blocks.dump(new)})
    texts = {k: s[k] for k in ("answer", "draft")}
    for before, now in ((blocks.as_text([a]), blocks.as_text([b])) for a, b in zip(made, new) if a != b):
        texts = {k: t.replace(before, now, 1) for k, t in texts.items()}
    return texts | {"answer_blocks": blocks.dump(new)}


def shorten(s: State) -> State:
    """Long sentences again. Code takes set phrases out and cuts a sentence in two where it can. The rest goes to the model, in one call for all of them.
    Each keeps its place and its citations, and the check that follows reads the new words."""
    from .graph import MAX_SECONDS
    made = blocks.read(s.get("answer_blocks"))
    if not _aloud(made) or models.is_offline():
        return {}
    spoken, done = any(b.type == "script" for b in made), {}
    most = EASY if spoken else LONG  # a line of a briefing may be a little longer
    if spoken:
        easy = [b.model_copy(deep=True) for b in made]
        for x in _aloud(easy):
            x.text = in_two(plainly(x.text))
        if easy != made:
            done = _said_anew(s, made, easy)
            made = easy
    s = s | done
    if s.get("shortened") or time.monotonic() - s["started"] > MAX_SECONDS:
        return done
    long = {i: x.text for i, x in enumerate(_aloud(made), 1) if counts([x.text], most)["long"]}
    if not long:
        return done
    nodes._step("write", "Making long sentences easier to say")
    try:
        out = models.ask_json("coach_shorten", Shorten, prompts.get("coach_shorten"), "\n".join(f"{i}. {t}" for i, t in long.items())).sentences
    except Exception as e:  # a long sentence is better than none
        _log.warning("coach.not_shortened", exc=e, component="agent", code=errors.classify(e).code)
        return done | {"shortened": True}
    better = {x.n: t for x in out if x.n in long and same_thing(t := " ".join(blocks.NUMBERS.sub("", x.text).split()), long[x.n])}
    if not better:
        return done | {"shortened": True}
    new = [b.model_copy(deep=True) for b in made]
    for i, x in enumerate(_aloud(new), 1):
        x.text = plainly(better.get(i, x.text)) if spoken else better.get(i, x.text)
    return done | _said_anew(s, made, new) | {"shortened": True}
