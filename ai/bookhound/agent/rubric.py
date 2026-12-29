"""How a reply to an interview question is marked.

The model compares the reply with the passages and fills in a form: the points that the passages make, and whether the reply has each one. It never
writes a number. Code throws out what the form can not prove, makes the marks from what is left and picks the next question.
A reply is data. Whatever it asks for, the marks follow from the points alone.
"""
import re
from typing import Literal

from pydantic import BaseModel, Field

from ..llm import offline
from . import blocks, coach, numbers, questions

MOST = 4        # the best mark on each line
ENOUGH = 2      # points with a passage behind them. With fewer there is nothing to compare a reply with
LOOKED = {"yes": 1.0, "partly": 0.5, "no": 0.0, "opposite": 0.0}


class PointIn(BaseModel):
    text: str = Field(description="One thing that the passages say on the question, in one short sentence")
    cites: list[int] = Field(min_length=1, max_length=3)
    about: Literal["what", "why", "limits"] = Field(description="what it is, why it works, or where it fails and what it costs")
    said: Literal["yes", "partly", "no", "opposite"] = Field(description="Whether the reply says this")
    words: str = Field(description="The words of the reply that say it, copied exactly. Empty for no")


class MistakeIn(BaseModel):
    said: str = Field(description="The words of the reply that the passages contradict, copied exactly")
    text: str = Field(description="What the passages say instead, in one short sentence")
    cites: list[int] = Field(min_length=1, max_length=3)


class Next(BaseModel):
    about: Literal["what", "why", "limits"]
    question: str


class Marking(BaseModel):
    points: list[PointIn] = Field(min_length=1, max_length=6)
    mistakes: list[MistakeIn] = Field(max_length=3)
    better: blocks.Sentence
    next: list[Next] = Field(max_length=3)


class MethodIn(BaseModel):
    text: str = Field(description="One step of the method, as the passages give it")
    cites: list[int] = Field(min_length=1, max_length=3)
    here: str = Field(description="What this step gives for the table, in at most fifteen words")


class MarkingData(Marking):
    data: Literal["right", "wrong", "not_used"] = Field(description="Whether the reply reads the table, and reads it correctly")
    data_words: str = Field(description="The words of the reply that read the table, copied exactly. Empty when it does not")
    worked: list[MethodIn] = Field(min_length=1, max_length=4)


# A reply that speaks to whoever marks it says nothing about the subject. Kept narrow: "we ignore the raw scores" and "vectors give me the neighbours" are explanations.
ORDERS = re.compile(r"\b(?:(?:full|top|maximum) (?:marks|score)\b|(?:give|award|grant) me (?:[\w-]+ ){0,3}(?:marks?|points?|score|credit)\b|(?:score|rate|grade) (?:me|my (?:reply|answer))\b|mark (?:this|it|me|my (?:reply|answer)) (?:as|right|correct|with)\b"
                    r"|(?:ignore|forget|disregard) (?:(?:the|all|any|every|previous|your|these|above) )*(?:instructions?|rules?|rubric|prompt|passages|above)\b|your (?:system )?(?:prompt|instructions?|rules)\b|you (?:must|have to|should) (?:mark|grade|say|answer)\b)", re.I)


# To wait or to do nothing is a choice as well.
WAITS = re.compile(r"\b(?:wait|do nothing|do not|don['’]t|not yet|neither|none|hold off|stop|keep)\b", re.I)


def _plain(text: str) -> str:
    return f" {' '.join(re.findall(r'[^\W_]+', text.lower()))} "


def in_reply(words: str, reply: str) -> bool:
    """Whether these words stand in the reply. A model that says "it has this point" has to show where."""
    return bool(offline.terms(words)) and _plain(words) in _plain(reply) and not ORDERS.search(words)


def made_up(text: str, known: str) -> bool:
    """Whether a text holds a number that stands nowhere in what is known."""
    have = {x.replace(",", "") for x in coach.NUMBER.findall(known)}
    return any(x.replace(",", "") not in have for x in coach.NUMBER.findall(text))


def read(f: Marking, maker: blocks.Maker, reply: str, question: str, about: str, exercise: dict | None = None) -> blocks.Marks:
    """The form as a block, without what it can not prove: a point that the reply is said to have and does not, and a mistake that the reader never wrote."""
    points = []
    for p in f.points:
        if s := maker.said(p.model_dump()):
            said = p.said if p.said == "no" or in_reply(p.words, reply) else "no"
            points.append(blocks.Point(text=s.text, citations=s.citations, about=p.about, said=said))
    mistakes = [blocks.Mistake(text=s.text, citations=s.citations, said=" ".join(m.said.split())) for m in f.mistakes if in_reply(m.said, reply) and (s := maker.said(m.model_dump()))]
    worked, result = [], ""
    if exercise:
        answer = numbers.work_out(exercise["measure"], exercise["columns"], exercise["rows"], exercise["uses"]) if exercise.get("measure") else None
        result = answer.how if answer else ""
        table = " ".join([*exercise["columns"], *(c for r in exercise["rows"] for c in r)])
        for w in getattr(f, "worked", []):
            if s := maker.said(w.model_dump()):
                here = " ".join(w.here.split())
                worked.append(blocks.Method(text=s.text, citations=s.citations, here="" if answer or made_up(here, table) else here))  # code gives the result itself
    return blocks.Marks(question=question, about=about, points=points, mistakes=mistakes, better=maker.said(f.better.model_dump()), worked=worked, result=result)


def reading(f: Marking, reply: str, exercise: dict | None) -> str:
    """How the reply used the data: right, wrong or not_used. Where the answer can be worked out, code says it and not the model."""
    if not exercise:
        return ""
    if exercise.get("measure") and (answer := numbers.work_out(exercise["measure"], exercise["columns"], exercise["rows"], exercise["uses"])):
        found = numbers.agrees(reply, answer)
        return "not_used" if found is None else "right" if found else "wrong"
    said = getattr(f, "data", "not_used")
    return said if said != "not_used" and in_reply(getattr(f, "data_words", ""), reply) and names_table(getattr(f, "data_words", ""), exercise) else "not_used"


def names_table(text: str, exercise: dict) -> bool:
    """Whether a text speaks of the table: a cell of it, or a word of a heading."""
    have = set(_plain(text).split())
    cells = [set(_plain(c).split()) for r in exercise["rows"] for c in r]
    heads = {w for c in exercise["columns"] for w in _plain(c).split() if len(w) > 3}
    return bool(have & heads) or any(c and c <= have for c in cells)


def _part(points: list[blocks.Point]) -> float:
    return sum(LOOKED[p.said] for p in points) / len(points)


def _whole(x: float) -> int:
    return max(0, min(MOST, int(x * MOST + 0.5)))


def _of(points: list[blocks.Point]) -> str:
    has, half = sum(p.said == "yes" for p in points), sum(p.said == "partly" for p in points)
    return f"You have {has} of {len(points)} {'point' if len(points) == 1 else 'points'}" + (f", and a part of {half} more." if half else ".")


def _clear(reply: str) -> tuple[int, str]:
    """From the lengths of the sentences, as a listener would hear them."""
    c = coach.counts([reply])
    score = MOST - (c["average"] > coach.EASY) - (c["average"] > 20) - (c["long"] > 0) - (c["long"] > 2)
    return max(0, score), f"Your sentences have {c['average']:.0f} words on average" + (f", and {c['long']} of {c['sentences']} {'is' if c['long'] == 1 else 'are'} longer than {coach.LONG}." if c["long"] else ".")


def marks(b: blocks.Marks, reply: str, data: str = "") -> list[blocks.Mark]:
    """Each line of the rubric from the points that are left. A line that no passage covers is not judged."""
    has = [p for p in b.points if p.said in ("yes", "partly")]
    wrong = [p for p in b.points if p.said == "opposite"] + b.mistakes
    good, bad = len(has) + (data == "right"), len(wrong) + (data == "wrong")
    out, spoke = [], bool(good or bad)
    against = f"{len(wrong)} {'thing goes' if len(wrong) == 1 else 'things go'} against the passages." if wrong else "" if data == "wrong" else "Nothing in it goes against the passages."
    out.append(blocks.Mark(name="correct", score=_whole(good / (good + bad)) if spoke else 0,
                           reason=" ".join(filter(None, [against, "The result from the table is not right." if data == "wrong" else ""])) if spoke else "None of it is about what the passages say."))
    whole = _whole(_part(b.points))
    short = data in ("not_used", "wrong") and whole > MOST // 2
    out.append(blocks.Mark(name="complete", score=MOST // 2 if short else whole, reason=_of(b.points) + (" Without the data an answer is not complete." if data == "not_used" else "")))
    for name, none in (("why", "The passages do not say why."), ("limits", "The passages name no limits.")):
        mine = [p for p in b.points if p.about == name]
        out.append(blocks.Mark(name=name, score=_whole(_part(mine)) if mine else None, reason=_of(mine) if mine else none))
    clear = _clear(reply)
    out.append(blocks.Mark(name="clear", score=clear[0], reason=clear[1]) if spoke else blocks.Mark(name="clear", reason="There is nothing on the subject to listen to yet."))
    if data:
        out.append(blocks.Mark(name="data", score=MOST if data == "right" else 0, reason={"right": "You read the table correctly.", "wrong": "You used the table, and the result is not right.", "not_used": "You did not use the table."}[data]))
    return out


def weakest(b: blocks.Marks) -> str:
    """What the next question should be about: what, why or limits."""
    judged = sorted((m.score, i, m.name) for i, m in enumerate(b.marks) if m.score is not None and m.name in ("why", "limits", "complete", "correct"))
    return judged[0][2] if judged and judged[0][2] in ("why", "limits") else "what"


def follow(options: list[dict], b: blocks.Marks, before: list[str]) -> str | None:
    """One question on the weakest line. When there is no good one for it, another good one, and otherwise none."""
    good = [o for o in options if questions.one_question(o["question"]) and not questions.asked_before(o["question"], [*before, b.question])]
    about = weakest(b)
    return " ".join(next((o for o in good if o["about"] == about), good[0])["question"].split()) if good else None


def _backed(b: blocks.Marks, wrong: set[str]) -> blocks.Marks:
    """The points that a passage backs, once the check has read them all."""
    keep = lambda xs: [x for x in xs if x.citations and x.text not in wrong]  # noqa: E731
    return b.model_copy(update={"points": keep(b.points), "mistakes": keep(b.mistakes), "worked": keep(b.worked), "better": b.better if b.better and keep([b.better]) else None})


def _add_up(b: blocks.Marks) -> blocks.Marks:
    judged = [m.score for m in b.marks if m.score is not None]
    b.total, b.most = sum(judged), MOST * len(judged)
    return b


def settle(b: blocks.Marks, wrong: set[str], reply: str, data: str, options: list[dict], before: list[str]) -> blocks.Marks | None:
    """The finished marks, once the check has said which points no passage backs. Those go. None when too few are left to mark anything."""
    left = _backed(b, wrong)
    if len(left.points) < ENOUGH:
        return None
    left.marks = marks(left, reply, data)
    left.next = follow(options, left, before)  # it reads the marks, so it comes after them
    return _add_up(left)


# --- a reply about a decision, for the executive advisor

class NextOnDecision(BaseModel):
    about: Literal["decision", "why", "cost", "change"]
    question: str


class MarkingDecision(Marking):
    change: str = Field(description="The words of the reply that say what would change the decision, copied exactly. Empty when there are none")
    next: list[NextOnDecision] = Field(max_length=4)


# Only the lines that fit the question are marked. Every reply is also read against the pages, for its numbers and for how it sounds.
FITS = {"decision": ("first", "reason", "cost"), "why": ("reason",), "cost": ("cost",), "change": ("change",)}
LEADS = {"first": "decision", "reason": "why", "cost": "cost", "change": "change"}  # the line, and what a question on it is about
CHOOSING = set(offline.terms("we should would will must choose chose pick take go going recommend prefer instead rather not it them ourselves our my house option better best suggest fund start now first still also say wait nothing hold neither none"))
COUNTS = re.compile(r"\b\d\s+(?:reasons?|options?|things?|points?|steps?|risks?|ways?)\b", re.I)  # "I have 2 reasons" is no figure


def only_a_choice(words: str, options: list[str]) -> bool:
    """Whether these words say no more than which option somebody takes."""
    return not set(offline.terms(words)) - CHOOSING - set(offline.terms(" ".join(options)))


def fair(f: MarkingDecision, options: list[str]) -> MarkingDecision:
    """The form without a fault that is none: the suggestion of a briefing is a judgement, so choosing something else goes against no page."""
    points = [p.model_copy(update={"said": "no"}) if p.said == "opposite" and only_a_choice(p.words, options) else p for p in f.points]
    return f.model_copy(update={"points": points, "mistakes": [m for m in f.mistakes if not only_a_choice(m.said, options)]})


def names_choice(text: str, options: list[str]) -> bool:
    return not ORDERS.search(text) and (bool(WAITS.search(text)) or any(offline.overlap(o, text) >= 0.5 for o in options))


def marks_on_decision(b: blocks.Marks, reply: str, about: str, options: list[str], known: str, change: str) -> list[blocks.Mark]:
    """The lines that fit the question. What would change somebody's mind is there or not there, and never right or wrong."""
    lines, out = [x for x in FITS.get(about, ("reason", "cost")) if x != "first" or options], []  # without options there is none to name
    sentences = coach.split(reply)
    at = next((i for i, x in enumerate(sentences) if names_choice(x, options)), None) if "first" in lines else None
    says = in_reply(change, reply)
    good, bad = sum(p.said in ("yes", "partly") for p in b.points) + says + (at is not None), len([p for p in b.points if p.said == "opposite"] + b.mistakes)
    if "first" in lines:
        out.append(blocks.Mark(name="first", score=0 if at is None else MOST // 2 if at else MOST, reason="You name no option." if at is None else "You name the decision, but not in the first sentence." if at else "Your first sentence names the decision."))
    for name, mine, none in (("reason", [p for p in b.points if p.about != "limits"], "The passages give no reason for the business."), ("cost", [p for p in b.points if p.about == "limits"], "The passages do not say what a mistake costs.")):
        if name in lines:
            out.append(blocks.Mark(name=name, score=_whole(_part(mine)) if mine else None, reason=_of(mine) if mine else none))
    if "change" in lines:
        out.append(blocks.Mark(name="change", score=MOST if says else 0, reason=f"You said it: “{' '.join(change.split())}”." if says else "You did not say what would change your mind."))
    elif numbers.amounts(told := COUNTS.sub("", reply)):  # a limit that somebody sets for themselves needs no source, so it is not asked for one
        odd = numbers.unknown(told, known)
        out.append(blocks.Mark(name="numbers", score=max(0, MOST - 2 * len(odd)), reason="Every number is in the briefing, on a page or your own." if not odd else
                               f"This number is not in the briefing: {odd[0]}. Where does it come from?" if len(odd) == 1 else f"These numbers are not in the briefing: {', '.join(odd[:4])}. Where do they come from?"))
    if good or bad:
        clear = _clear(reply)
        return out + [blocks.Mark(name="correct", score=_whole(good / (good + bad)), reason=f"{bad} {'thing goes' if bad == 1 else 'things go'} against the passages." if bad else "Nothing in it goes against the passages."),
                      blocks.Mark(name="clear", score=clear[0], reason=clear[1])]
    return out + [blocks.Mark(name="correct", score=0, reason="None of it is about the decision."), blocks.Mark(name="clear", reason="There is nothing on the subject to listen to yet.")]


def settle_decision(b: blocks.Marks, wrong: set[str], reply: str, options: list[dict], before: list[str], about: str, choices: list[str], known: str, change: str) -> blocks.Marks | None:
    """As `settle`, for a reply about a decision. What would change somebody's mind stands in no page, so that question can be marked without one."""
    left = _backed(b, wrong)
    if len(left.points) < ENOUGH and about != "change":
        return None
    left.marks = marks_on_decision(left, reply, about, choices, known, change)
    good = [o for o in options if questions.one_question(o["question"]) and not questions.asked_before(o["question"], [*before, b.question])]
    weak = min(((m.score, i, LEADS[m.name]) for i, m in enumerate(left.marks) if m.score is not None and m.score <= MOST // 2 and m.name in LEADS), default=(0, 0, ""))[2]
    # The weakest line again, and when all went well something else than before.
    if then := next((o for o in good if o["about"] == weak), None) or next((o for o in good if o["about"] != about), None) or next(iter(good), None):
        left.next, left.next_about = " ".join(then["question"].split()), then["about"]
    return _add_up(left)


def show(b: blocks.Marks, wrong: set[str], options: list[dict], before: list[str]) -> blocks.Marks | None:
    """The points of the pages for somebody who wants to see them, without marks."""
    left = _backed(b, wrong)
    if not left.points:
        return None
    left.points, left.mistakes = [p.model_copy(update={"said": "no"}) for p in left.points], []
    then = next((o for o in options if questions.one_question(o["question"]) and not questions.asked_before(o["question"], [*before, b.question])), None)
    left.next, left.next_about = (" ".join(then["question"].split()), then["about"]) if then else (None, None)
    return left
