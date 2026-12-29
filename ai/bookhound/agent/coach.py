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

EASY, LONG = 15, 18  # words in a sentence: easy to say, and too long to say in one breath
PACE = 135           # words a minute, a calm speaking voice

HANDLE = re.compile(r"^\s*@coach\b[\s,:]*", re.I)
DESIGN = re.compile(r"^how\s+(?:would|do|should|can)\s+(?:you|i|we|one)\s+(?:design|architect)\b|^(?:please\s+)?(?:design|architect)\s+(?:an?|the|your|our|me|us)\b|\bsystem design (?:of|for)\b|\bhow would (?:you|i|we) build\b", re.I)
TWO_MINUTES = re.compile(r"\b(?:two|2)[ -]?min(?:ute)?s?\b", re.I)
# These ask for something that the reader lived through, and no book holds that.
PERSONAL = re.compile(r"^(?:tell me about (?:a time|yourself|your)\b|(?:describe|give (?:me )?an example of) (?:a (?:time|situation)|your)\b|walk me through your\b|(?:have|did) you ever\b|what (?:is|was|are|were) your\b|why (?:do|did) you (?:want|leave)\b)"
                      r"|\ba time (?:when|that|where) you\b", re.I)


def is_on() -> bool:
    return settings().feature_persona_agents and settings().answer_mode == "blocks"


def called(question: str) -> tuple[str, bool]:
    """The question without a typed `@coach`, and whether it stood there."""
    rest = HANDLE.sub("", question).strip()
    return (rest, True) if rest != question.strip() and len(rest) > 1 else (question, False)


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


def counts(texts: list[str]) -> dict[str, float]:
    """What code can say about how a text sounds: its length, and how long its sentences are."""
    each = [n for t in texts for x in split(t) if (n := words(x))]
    total = sum(each)
    return {"words": total, "seconds": round(total * 60 / PACE), "sentences": len(each), "average": round(total / len(each), 1) if each else 0,
            "easy": round(sum(n <= EASY for n in each) / len(each), 2) if each else 0, "long": sum(n > LONG for n in each)}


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


def shorten(s: State) -> State:
    """Long sentences again, in one call for all of them. Each keeps its place and its citations, and the check that follows reads the new words."""
    from .graph import MAX_SECONDS
    made = blocks.read(s.get("answer_blocks"))
    script = next((b for b in made if b.type == "script"), None)
    if not script or s.get("shortened") or models.is_offline() or time.monotonic() - s["started"] > MAX_SECONDS:
        return {}
    long = {i: x.text for i, x in enumerate(script.sentences, 1) if counts([x.text])["long"]}
    if not long:
        return {}
    nodes._step("write", "Making long sentences easier to say")
    try:
        out = models.ask_json("coach_shorten", Shorten, prompts.get("coach_shorten"), "\n".join(f"{i}. {t}" for i, t in long.items())).sentences
    except Exception as e:  # a long sentence is better than none
        _log.warning("coach.not_shortened", exc=e, component="agent", code=errors.classify(e).code)
        return {"shortened": True}
    better = {x.n: t for x in out if x.n in long and same_thing(t := " ".join(blocks.NUMBERS.sub("", x.text).split()), long[x.n])}
    if not better:
        return {"shortened": True}
    new = blocks.Script(sentences=[x.model_copy(update={"text": better.get(i, x.text)}) for i, x in enumerate(script.sentences, 1)], parts=script.parts)
    after, before, now = [new if b is script else b for b in made], blocks.as_text([script]), blocks.as_text([new])
    get_stream_writer()({"type": "blocks", "blocks": blocks.dump(after)})
    return {"shortened": True, "answer_blocks": blocks.dump(after), "answer": s["answer"].replace(before, now), "draft": s["draft"].replace(before, now)}
