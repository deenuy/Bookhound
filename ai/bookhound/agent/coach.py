"""The interview coach: the same answer from the same passages, written to be said aloud.

It has steps of its own in the graph. `brief` stands before the writer and chooses the form: half a minute, two minutes, or the order that a design
question asks for. `focus` stands before the planner and keeps the reader's own example out of the search. After the writer, `illustrate` works that
example out, `draw` adds the picture when one is needed and none came, and `shorten` counts. Search, writer and check are the
ones of Ask Bookhound, so a sentence that the coach gives needs a passage like any other. An analogy and a phrase to remember need none, because they
are no statements: they stand in a block of their own (blocks.Aid) that says so, and they are never counted as backed.

Used only when the owner has turned on FEATURE_PERSONA_AGENTS.
"""
import json
import re
import time

from langgraph.config import get_stream_writer
from pydantic import BaseModel, Field

from .. import errors, log, prompts
from ..config import settings
from ..llm import models, offline
from . import blocks, illustration, kinds, nodes
from .state import State

_log = log.get()

EASY, LONG = 15, 18  # words in a sentence: the most in what the coach gives to say, and too long to say in one breath
PACE = 135           # words a minute, a calm speaking voice

DESIGN = re.compile(r"^how\s+(?:would|do|should|can)\s+(?:you|i|we|one)\s+(?:design|architect)\b|^(?:please\s+)?(?:design|architect)\s+(?:an?|the|your|our|me|us)\b|\bsystem design (?:of|for)\b|\bhow would (?:you|i|we) build\b", re.I)
TWO_MINUTES = re.compile(r"\b(?:two|2)[ -]?min(?:ute)?s?\b", re.I)
# These ask for something that the reader lived through, and no book holds that.
PERSONAL = re.compile(r"^(?:tell me about (?:a time|yourself|your)\b|(?:describe|give (?:me )?an example of) (?:a (?:time|situation)|your)\b|walk me through your\b|(?:have|did) you ever\b|what (?:is|was|are|were) your\b|why (?:do|did) you (?:want|leave)\b)"
                      r"|\ba time (?:when|that|where) you\b", re.I)


WORKS = re.compile(r"\bhow\b.{0,80}\b(?:works?|happens?|flows?|gets?|fits?|run|built|made|done|move|moves|processe[sd]|combined?|merged?)\b|^how (?:does|do|is|are)\b|\b(?:process|pipeline|workflow|architecture|steps|stages|life ?cycle)\b", re.I)
BETTER = re.compile(r"\b(?:than|better|worse|instead of|over)\b", re.I)
PICTURE = "\n`diagram` is needed for this question: at least three arrows from what goes in to what comes out. The target of an arrow is the source of the next one, with the very same name. A label is one verb, or it ends in a word such as to, into or with. Take the parts and the labels from the passages."


# "What are A and B?" asks for two things, and the difference is what helps most.
BOTH = re.compile(r"\bwhat\s+(?:exactly\s+|really\s+)?(?:is|are)\s+(?!the\b)(?:[\w-]+\s+){0,3}[\w-]+\s+and\s+(?!(?:why|how|when|where|what|who|does|do|is|are)\b)(?:[\w-]+\s+){0,2}[\w-]+\s*\?", re.I)
# What the first sentence has to do, by what was asked. Without this it often named the subject and gave no answer.
AIMS = {"better": "`headline` is the reason and not a definition: name what the weaker one misses, and what the better one does about it.", "why": "`headline` is the reason and not a definition. It has the word because.",
        "versus": "The headline names the one difference between the two that matters most.", "how": "The headline says what goes in, what happens to it and what comes out.", "what": "The headline says what it is, so that somebody who never heard of it understands."}
SEARCH = "\nPlan for what this question asks. What was talked about before only explains words such as it or these, and is no part to cover."


def asks(question: str, form: str) -> str:
    """What the question is after, a word from AIMS."""
    q = question.strip()
    if re.search(r"\bwhy\b", q, re.I):
        return "better" if BETTER.search(q) else "why"
    return "versus" if "versus" in form else "how" if WORKS.search(q) and not re.search(r"\bwhat (?:exactly |really )?(?:is|are)\b", q, re.I) else "what"


def needs_picture(question: str, kind: str) -> bool:
    """How something works, a process, a design or two things beside each other are easier to tell with a picture in mind."""
    return "design" in kind or "versus" in kind or bool(WORKS.search(question.strip()) or (question.strip().lower().startswith("why") and BETTER.search(question)))


def is_on() -> bool:
    return settings().feature_persona_agents and settings().answer_mode == "blocks"


def form_for(question: str, kind: str, long: bool) -> str:
    """The kind of answer the coach gives. A list of books stays one, and a question about the reader's own life is answered by `own`, before anything is written."""
    if kind == "navigational":
        return kind
    long = long or bool(TWO_MINUTES.search(question))
    if DESIGN.search(question.strip()):
        return "spoken_design"
    if kind == "comparison" or BOTH.search(question):
        return "spoken_versus_long" if long else "spoken_versus"
    return "spoken_long" if long else "spoken"


def focus(s: State) -> State:
    """Before the planner: the example with the reader's own numbers is worked out by code, so nobody searches a library for it or misses it there. The topic of the turn before stays out as well."""
    own = [] if models.is_offline() else illustration.own_numbers(s["question"])
    return {"cover": SEARCH if s.get("history") else ""} | ({"counted": own, "question": illustration.without_example(s["question"])} if own else {})


def brief(s: State) -> State:
    """Chooses the form, without a model. Without one there is no form to fill in, and the answer is the usual one."""
    if models.is_offline():
        return {}
    asked = s.get("asked") or s["question"]
    kind = kinds.of(asked, s["question"], s.get("named"), bool(s["scope"].document_id), s.get("earlier", []))
    form = form_for(asked, kind, s.get("long", False))
    picture = form != "navigational" and needs_picture(asked, form)
    return {"kind": form, "picture": picture, "ending": _purpose(asked, form, picture), "shortened": False, "drawn": False}


def _purpose(asked: str, form: str, picture: bool) -> str:
    if form == "navigational":
        return ""
    return f"\n\nIn the words of the reader: {json.dumps(asked, ensure_ascii=False)}. The headline answers this, and nothing that was talked about before. {AIMS[asks(asked, form)]}" + (PICTURE if picture else "")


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
          "play nicely together": "work together", "plays nicely with": "works with", "play nicely with": "work with", "boils down to": "comes down to", "boil down to": "come down to", "shines when": "works best when", "shine when": "work best when", "shines at": "is best at", "shine at": "are best at", "falls short": "does not do enough", "fall short": "do not do enough",
          "go hand in hand": "belong together", "goes hand in hand": "belongs together", "bridges the gap between": "connects", "bridge the gap between": "connect", "on the fly": "as it runs", "from scratch": "from the start", "a game changer": "a big change", "game changer": "big change",
          "cut corners": "leave steps out", "the heavy lifting": "most of the work", "heavy lifting": "hard work", "the devil is in the details": "the details decide", "a needle in a haystack": "one small thing among many", "back to square one": "back to the start", "in the long run": "over time", "cover all bases": "miss less", "covers all bases": "misses less", "covers all the bases": "misses less", "cover all the bases": "miss less"}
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


def _with(s: State, made: list, block, after) -> State:
    """The answer with one block more, on the page and in its text, where it stands behind the block `after`."""
    order = kinds.KINDS[s["kind"]].allowed
    # What code added at the end, such as a part that is not covered, stays there.
    new = sorted([*made, block], key=lambda b: len(order) if getattr(b, "own", False) else order.index(b.type))
    get_stream_writer()({"type": "blocks", "blocks": blocks.dump(new)})
    before = blocks.as_text([after])
    return {"answer_blocks": blocks.dump(new)} | {k: s[k].replace(before, f"{before}\n\n{blocks.as_text([block])}", 1) for k in ("answer", "draft")}


def illustrate(s: State) -> State:
    """The reader's own example, worked out. The model says which sums explain the subject, and code does them. When that fails, the answer stands without it and says so."""
    from .graph import MAX_SECONDS
    made, given = blocks.read(s.get("answer_blocks")), s.get("counted")
    script = next((b for b in made if b.type == "script"), None)
    if not given or not script or any(b.type == "illustration" for b in made) or models.is_offline() or time.monotonic() - s["started"] > MAX_SECONDS:
        return {}
    done = s.get("example")  # worked out for the first draft already
    if not done and not s.get("shortened"):
        nodes._step("write", "Working out your example")
        told = "\n".join(f"g{i}: {illustration.say(v)} {name}" for i, (name, v) in enumerate(given, 1))
        asked, wrong = f"Question: {s.get('asked') or s['question']}\n\nThe numbers of the person:\n{told}\n\nThe explanation, as data:\n{' '.join(x.text for x in script.sentences)}", ""
        known, each = illustration.usual(given, f"{s.get('asked') or ''} {s['question']}"), illustration.in_each(s.get("asked") or "", given)
        try:
            for _ in (1, 2):
                f = known or models.ask_json("coach_example", illustration.form(len(given)), prompts.get("coach_example"), asked + (f"\n\nYour last form could not be used: {wrong}. Fill it in again." if wrong else "")).model_dump()
                x, wrong = illustration.work_out(f, given, each)
                if x:
                    done = blocks.dump([x])[0]
                    break
                known = None
        except Exception as e:
            _log.warning("coach.no_example", exc=e, component="agent", code=errors.classify(e).code)
    block = blocks.read([done])[0] if done else blocks.Markdown(text="I could not work out an example with your numbers.", own=True)
    if not done:
        return {"answer_blocks": blocks.dump([*made, block]), "answer": f"{s['answer']}\n\n{block.text}"}
    table = next((b for b in made if b.type == "compare_table"), script)
    return {"example": done} | _with(s, made, block, table)


class Drawing(BaseModel):
    parts: list[str] = Field(max_length=6)  # named first, so that the arrows can hang together
    diagram: blocks.FIELDS["diagram"][0]
    outline: blocks.FIELDS["outline"][0]


def draw(s: State) -> State:
    """The picture alone, once, when the question needs one and the answer came without it. When no arrows hold together, the same in a few steps. A table shows two things side by side already."""
    from .graph import MAX_SECONDS
    made = blocks.read(s.get("answer_blocks"))
    script = next((b for b in made if b.type == "script"), None)
    if not s.get("picture") or s.get("drawn") or not script or any(b.type in ("diagram", "compare_table") for b in made) or models.is_offline() or time.monotonic() - s["started"] > MAX_SECONDS:
        return {}
    nodes._step("write", "Drawing how it fits together")
    fields = "\n".join(f"`{name}`: {blocks.FIELDS[name][1]}." for name in ("diagram", "outline"))
    cited = sorted(blocks.refs(made))
    pages = "\n\n".join(f"[{n}] {s['evidence'][n - 1]['text']}" for n in cited)
    try:
        f = models.ask_json("coach_draw", Drawing, prompts.get("coach_draw", fields=fields), f"Question: {s['question']}{PICTURE}\n\nThe words, as data:\n{' '.join(x.text for x in script.sentences)}\n\nPassages:\n{pages}").model_dump()
    except Exception as e:  # an answer without a picture is still an answer
        _log.warning("coach.not_drawn", exc=e, component="agent", code=errors.classify(e).code)
        return {"drawn": True}
    maker = blocks.Maker(s["evidence"])
    picture = maker.diagram([a for a in f["diagram"] if blocks.reads_as_one(a["label"])]) or (blocks.Steps(items=steps) if len(steps := [x.model_copy(update={"text": plainly(x.text)}) for x in maker.all_said(f["outline"]) if x.citations and "NOT_FOUND" not in x.text]) > 1 else None)
    if not picture:
        return {"drawn": True}
    return {"drawn": True} | _with(s, made, picture, next((b for b in made if b.type == "illustration"), script))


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
