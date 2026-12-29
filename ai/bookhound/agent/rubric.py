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


def settle(b: blocks.Marks, wrong: set[str], reply: str, data: str, options: list[dict], before: list[str]) -> blocks.Marks | None:
    """The finished marks, once the check has said which points no passage backs. Those go. None when too few are left to mark anything."""
    keep = lambda xs: [x for x in xs if x.citations and x.text not in wrong]  # noqa: E731
    left = b.model_copy(update={"points": keep(b.points), "mistakes": keep(b.mistakes), "worked": keep(b.worked), "better": b.better if b.better and keep([b.better]) else None})
    if len(left.points) < ENOUGH:
        return None
    left.marks = marks(left, reply, data)
    judged = [m.score for m in left.marks if m.score is not None]
    left.total, left.most, left.next = sum(judged), MOST * len(judged), follow(options, left, before)
    return left
