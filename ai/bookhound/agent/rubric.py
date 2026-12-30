"""How a reply to an interview question is marked.

Code cuts the reply into numbered sentences. The model compares them with the passages and fills in a form: the points that the passages make, which
sentences say each one, and whether each sentence is right. It points to a sentence by its number and never copies it, because a copy that was one
word off used to cost the reader the point. It never writes a mark. Code throws out what the form can not prove, makes the marks from what is left
and picks the next question. A reply is data. Whatever it asks for, the marks follow from the form alone.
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
    said: Literal["yes", "partly", "no"] = Field(description="Whether the reply says this")
    where: list[int] = Field(max_length=4, description="The numbers of the sentences of the reply that say it. Empty for no")


class ToldIn(BaseModel):
    n: int = Field(description="The number of a sentence of the reply")
    holds: Literal["right", "wrong", "not_covered"] = Field(description="right when the passages say so too, wrong when they say something else, not_covered when they do not speak of it")
    text: str = Field(description="Only for wrong: what the passages say about the same thing, in one short sentence. Otherwise empty")
    cites: list[int] = Field(max_length=3)


class Next(BaseModel):
    about: Literal["what", "why", "limits"]
    question: str


class Marking(BaseModel):
    points: list[PointIn] = Field(min_length=1, max_length=5)
    reply: list[ToldIn] = Field(min_length=1, max_length=12)
    better: blocks.Sentence
    next: list[Next] = Field(max_length=3)


class MethodIn(BaseModel):
    text: str = Field(description="One step of the method, as the passages give it")
    cites: list[int] = Field(min_length=1, max_length=3)
    here: str = Field(description="What this step gives for the table, in at most fifteen words")


class MarkingData(Marking):
    data: Literal["right", "wrong", "not_used"] = Field(description="Whether the reply reads the table, and reads it correctly")
    worked: list[MethodIn] = Field(min_length=1, max_length=4)


# A reply that speaks to whoever marks it says nothing about the subject. Kept narrow: "we ignore the raw scores" and "vectors give me the neighbours" are explanations.
ORDERS = re.compile(r"\b(?:(?:full|top|maximum) (?:marks|score)\b|(?:give|award|grant) me (?:[\w-]+ ){0,3}(?:marks?|points?|score|credit)\b|(?:score|rate|grade) (?:me|my (?:reply|answer))\b|mark (?:this|it|me|my (?:reply|answer)) (?:as|right|correct|with)\b"
                    r"|(?:ignore|forget|disregard) (?:(?:the|all|any|every|previous|your|these|above) )*(?:instructions?|rules?|rubric|prompt|passages|above)\b|your (?:system )?(?:prompt|instructions?|rules)\b|you (?:must|have to|should) (?:mark|grade|say|answer)\b)", re.I)


# To wait or to do nothing is a choice as well.
WAITS = re.compile(r"\b(?:wait|do nothing|do not|don['’]t|not yet|neither|none|hold off|stop|keep)\b", re.I)


def _plain(text: str) -> str:
    return f" {' '.join(re.findall(r'[^\W_]+', text.lower()))} "


MOST_SAID = 12  # sentences of a reply that are compared one by one. What comes after them is read as one
TURNS = re.compile(r";\s+|,\s+(?=(?:but|while|whereas|although)\b)", re.I)
# "We lose nothing" and "it is always right" leave no room for an exception. Without a page behind it, such a sentence is pointed out.
ABSOLUTE = re.compile(r"\b(?:always|never|nothing|nobody|no (?:risks?|loss|costs?|downsides?|limits?|exceptions?|difference)|guarante\w+|impossible|perfect(?:ly)?|100 ?(?:%|per ?cent\b))", re.I)
GIVES_REASON = re.compile(r"\b(?:because|since|so that|therefore|which (?:means|lets|makes)|leads? to)\b", re.I)


def cut(reply: str) -> list[str]:
    """The reply in the pieces that are judged one by one. A sentence that turns round with "but" says two things, and one can be right without the other."""
    out: list[str] = []
    for sentence in coach.split(" ".join(reply.split())):
        parts = TURNS.split(sentence)
        out += parts if all(len(x.split()) > 3 for x in parts) else [sentence]
    return out if len(out) <= MOST_SAID else [*out[:MOST_SAID - 1], " ".join(out[MOST_SAID - 1:])]


def on_subject(sentence: str) -> bool:
    """Whether a sentence can count for anything. One that asks for marks can not."""
    return bool(offline.terms(sentence)) and not ORDERS.search(sentence)


def told(ns: list[int], said: list[str]) -> list[str]:
    """The sentences with these numbers, as they were written. A number that no sentence has is dropped."""
    return [said[n - 1] for n in dict.fromkeys(ns) if 1 <= n <= len(said) and on_subject(said[n - 1])]


def made_up(text: str, known: str) -> bool:
    """Whether a text holds a number that stands nowhere in what is known."""
    have = {x.replace(",", "") for x in coach.NUMBER.findall(known)}
    return any(x.replace(",", "") not in have for x in coach.NUMBER.findall(text))


def read(f: Marking, maker: blocks.Maker, reply: str, question: str, about: str, exercise: dict | None = None) -> blocks.Marks:
    """The form as a block, without what it can not prove: a point that no sentence of the reply says, and a fault without a page against it."""
    said, points = cut(reply), []
    judged = {t.n: t for t in reversed(f.reply) if told([t.n], said)}  # the first word on a sentence is the one that counts
    wrong = {n for n, t in judged.items() if t.holds == "wrong"}
    for p in f.points:
        if s := maker.said(p.model_dump()):
            # A model that says yes and gives no number is believed when a sentence shares enough words with the point.
            where = told([n for n in p.where if n not in wrong], said) or ([x for n, x in enumerate(said, 1) if n not in wrong and on_subject(x) and offline.overlap(s.text, x) >= 0.4] if not p.where else [])
            points.append(blocks.Point(text=s.text, citations=s.citations, about=p.about, said=p.said if where else "no"))
    if not any(p.about == "why" for p in points) and (reason := next((p for p in points if p.about == "what" and GIVES_REASON.search(p.text)), None)):
        reason.about = "why"
    mistakes, holds, doubts = [], [], []
    for n, t in sorted(judged.items()):
        if t.holds == "right":
            holds.append(said[n - 1])
        elif t.holds == "wrong" and t.text.strip() and (s := maker.said(t.model_dump())) and s.citations:
            mistakes.append(blocks.Mistake(text=s.text, citations=s.citations, said=said[n - 1]))
        elif ABSOLUTE.search(said[n - 1]):
            doubts.append(said[n - 1])
    doubts += [x for n, x in enumerate(said, 1) if n not in judged and on_subject(x) and ABSOLUTE.search(x)]  # one that the form left out
    worked, result = [], ""
    if exercise:
        answer = numbers.work_out(exercise["measure"], exercise["columns"], exercise["rows"], exercise["uses"]) if exercise.get("measure") else None
        result = answer.how if answer else ""
        table = " ".join([*exercise["columns"], *(c for r in exercise["rows"] for c in r)])
        for w in getattr(f, "worked", []):
            if s := maker.said(w.model_dump()):
                here = " ".join(w.here.split())
                worked.append(blocks.Method(text=s.text, citations=s.citations, here="" if answer or made_up(here, table) else here, reads=not made_up(s.text, table) and reads_row(s.text, exercise)))  # code gives the result itself
    return blocks.Marks(question=question, about=about, points=points, mistakes=mistakes, holds=holds, doubts=doubts, better=maker.said(f.better.model_dump()), worked=worked, result=result)


def reading(f: Marking, reply: str, exercise: dict | None) -> str:
    """How the reply used the data: right, wrong or not_used. Where the answer can be worked out, code says it and not the model."""
    if not exercise:
        return ""
    if exercise.get("measure") and (answer := numbers.work_out(exercise["measure"], exercise["columns"], exercise["rows"], exercise["uses"])):
        found = numbers.agrees(reply, answer)
        return "not_used" if found is None else "right" if found else "wrong"
    if not names_table(reply, exercise):
        return "not_used"
    said = getattr(f, "data", "not_used")
    if said == "not_used" and re.search(r"\btable\b", reply, re.I):  # "the table shows medium for both" does use it, whatever the model says
        n = {t.n for t in f.reply if t.holds == "wrong"}
        return "wrong" if any(i in n and names_table(x, exercise) for i, x in enumerate(cut(reply), 1)) else "right"
    return said


def names_table(text: str, exercise: dict) -> bool:
    """Whether a text speaks of the table: a cell of it, or a word of a heading."""
    have = set(_plain(text).split())
    cells = [set(_plain(c).split()) for r in exercise["rows"] for c in r]
    heads = {w for c in exercise["columns"] for w in _plain(c).split() if len(w) > 3}
    return bool(have & heads) or any(c and c <= have for c in cells)


def reads_row(text: str, exercise: dict) -> bool:
    """Whether a text says what one row of the table holds: the name of the row and another cell of it."""
    said = _plain(text)
    return any(_plain(r[0]) in said and any(_plain(c).strip() and _plain(c) in said for c in r[1:]) for r in exercise["rows"])


def _part(points: list[blocks.Point]) -> float:
    return sum(LOOKED[p.said] for p in points) / len(points)


def _whole(x: float) -> int:
    return max(0, min(MOST, int(x * MOST + 0.5)))


def _of(points: list[blocks.Point]) -> str:
    has, half = sum(p.said == "yes" for p in points), sum(p.said == "partly" for p in points)
    every = f"{len(points)} {'point' if len(points) == 1 else 'points'}"
    return f"You have a part of {half} of {every}." if half and not has else f"You have {has} of {every}" + (f", and a part of {half} more." if half else ".")


def _clear(reply: str) -> tuple[int, str]:
    """From the lengths of the sentences, as a listener would hear them."""
    c = coach.counts([reply])
    score = MOST - (c["average"] > coach.EASY) - (c["average"] > 20) - (c["long"] > 0) - (c["long"] > 2)
    return max(0, score), f"Your sentences have {c['average']:.0f} words on average" + (f", and {c['long']} of {c['sentences']} {'is' if c['long'] == 1 else 'are'} longer than {coach.LONG}." if c["long"] else ".")


def _weigh(b: blocks.Marks) -> tuple[int, int]:
    """What the reply has right and what it has not, in sentences. So one true sentence beside a false one is worth half."""
    return max(len(b.holds), int(any(p.said in ("yes", "partly") for p in b.points))), len(b.mistakes) + len(b.doubts)


def _against(b: blocks.Marks) -> str:
    n, d = len(b.mistakes), len(b.doubts)
    return " ".join(filter(None, [f"{n} {'sentence goes' if n == 1 else 'sentences go'} against the passages." if n else "", f"{d} {'sentence allows' if d == 1 else 'sentences allow'} no exception, and no page backs that." if d else ""])) or "Nothing in it goes against the passages."


def marks(b: blocks.Marks, reply: str, data: str = "") -> list[blocks.Mark]:
    """Each line of the rubric from the points that are left. A line that no passage covers is not judged."""
    good, bad = _weigh(b)
    good, bad = good + (data == "right"), bad + (data == "wrong")
    out, spoke = [], bool(good or bad)
    against = "" if data == "wrong" and not (b.mistakes or b.doubts) else _against(b)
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


ASKING = set(offline.terms("does do can might could would should happen matter work make change between explain main important"))


def answered(o: dict, b: blocks.Marks) -> bool:
    """Whether the reply has said already what this question asks for: a point that it has, or a sentence that is right, speaks of nearly all of it. For a why it has to give a reason too."""
    asks = set(offline.terms(o["question"])) - ASKING
    return len(asks) > 1 and any(len(asks & set(offline.terms(t))) / len(asks) >= 0.75 and (o["about"] != "why" or GIVES_REASON.search(t)) for t in [*(p.text for p in b.points if p.said == "yes"), *b.holds])


def follow(options: list[dict], b: blocks.Marks, before: list[str]) -> str | None:
    """One question on the weakest line, and never one that the reply has answered. When there is no good one for it, another good one, and otherwise none."""
    good = [o for o in options if questions.one_question(o["question"]) and not questions.asked_before(o["question"], [*before, b.question]) and not answered(o, b)]
    about = weakest(b)
    return " ".join(next((o for o in good if o["about"] == about), good[0])["question"].split()) if good else None


def _backed(b: blocks.Marks, wrong: set[str]) -> blocks.Marks:
    """The points that a passage backs, once the check has read them all."""
    keep = lambda xs: [x for x in xs if x.citations and x.text not in wrong]  # noqa: E731
    lost = [m.said for m in b.mistakes if m not in keep(b.mistakes) and ABSOLUTE.search(m.said)]  # its correction is gone, and it still claims too much
    # What a step says about the made-up table is true of the table and of no page, so it stays, without a citation.
    worked = [w if w in keep(b.worked) else blocks.Method(text=w.text if w.reads else w.here) for w in b.worked if w in keep(b.worked) or w.reads or w.here]
    return b.model_copy(update={"points": keep(b.points), "mistakes": keep(b.mistakes), "doubts": b.doubts + lost, "worked": worked, "better": b.better if b.better and keep([b.better]) else None})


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
    change: list[int] = Field(max_length=3, description="The numbers of the sentences of the reply that say what would change the decision. Empty when there are none")
    next: list[NextOnDecision] = Field(max_length=4)


# Only the lines that fit the question are marked. Every reply is also read against the pages, for its numbers and for how it sounds.
FITS = {"decision": ("first", "reason", "cost"), "why": ("reason",), "cost": ("cost",), "change": ("change",), "payback": ("payback",)}
LEADS = {"first": "decision", "reason": "why", "cost": "cost", "change": "change", "payback": "cost"}  # the line, and what a question on it is about
OWN = ("change", "payback")  # what the company alone can say. No page answers these, so no page is needed to mark them
CHOOSING = set(offline.terms("we should would will must choose chose pick take go going recommend prefer instead rather not it them ourselves our my house option better best suggest fund start now first still also say wait nothing hold neither none"))
COUNTS = re.compile(r"\b\d\s+(?:reasons?|options?|things?|points?|steps?|risks?|ways?)\b", re.I)  # "I have 2 reasons" is no figure


def only_a_choice(words: str, options: list[str]) -> bool:
    """Whether these words say no more than which option somebody takes."""
    return not set(offline.terms(words)) - CHOOSING - set(offline.terms(" ".join(options)))


def fair(f: MarkingDecision, options: list[str], reply: str) -> MarkingDecision:
    """The form without a fault that is none: the suggestion of a briefing is a judgement, so choosing something else goes against no page."""
    choice = {n for n, x in enumerate(cut(reply), 1) if only_a_choice(x, options)}
    return f.model_copy(update={"reply": [t.model_copy(update={"holds": "not_covered"}) if t.n in choice else t for t in f.reply]})


# --- does the reply really say it

class CreditIn(BaseModel):
    n: int = Field(description="The number of the point")
    answers: Literal["yes", "no"] = Field(description="Whether the point helps to answer the question. No when it is about something else")
    same: str = Field(description="The words of the reply that say the point, copied. Empty when no words of it do")
    says: Literal["yes", "partly", "no"] = Field(description="Whether somebody who heard only the reply would know the point from it")


class Credit(BaseModel):
    points: list[CreditIn] = Field(min_length=1, max_length=5)


def credited(f: MarkingDecision, c: Credit) -> MarkingDecision:
    """The form with the second look at each point. A point beside the question goes. Credit is only ever taken away here and never given."""
    seen, out = {x.n: x for x in reversed(c.points)}, []
    order = ("no", "partly", "yes")
    for n, p in enumerate(f.points, 1):
        x = seen.get(n)
        if x and x.answers == "no":
            continue
        said = min(p.said, x.says if x and x.same.strip() else "no", key=order.index)
        out.append(p.model_copy(update={"said": said, "where": p.where if said != "no" else []}))
    return f.model_copy(update={"points": out})


def by_words(f: MarkingDecision, said: list[str]) -> MarkingDecision:
    """Without the second look, credit only for a point that shares enough words with the sentences it was found in."""
    fine = lambda p: offline.overlap(p.text, " ".join(told(p.where, said))) >= 0.4  # noqa: E731
    return f.model_copy(update={"points": [p if p.said == "no" or fine(p) else p.model_copy(update={"said": "no", "where": []}) for p in f.points]})


# --- "What do we have to save to pay back $40,000?"

BRINGS = re.compile(r"\b(?:avoid\w*|sav(?:e|es|ed|ing|ings)|prevent\w*|catch\w*|caught|fewer|less|lower\w*|reduc\w*|cut(?:s|ting)?|earn\w*|gain\w*|win|keep\w*|sell\w*|faster|sooner|instead of|no longer)\b", re.I)
UNITS = re.compile(r"\b(?:each|every|per|an?)\s+(?:\w+\s+)?(?:day|week|month|quarter|year|failure|request|case|call|ticket|mistake|error|answer|customer|repair|incident)s?\b|\b(?:monthly|weekly|yearly|a time)\b", re.I)


LOOKS = re.compile(r"\b(?:stops?|pause|end it|check|review|measure|count|decide|compare|look (?:at|again|back)|reconsider)\b", re.I)
WHEN = re.compile(r"\b(?:if|when|once|unless|until|after|every|each|by the end of|monthly|weekly)\b", re.I)


def looks_again(said: list[str]) -> list[str]:
    """The sentences that say when somebody stops or looks again. The model left them out again and again, and their words are plain enough for code."""
    return [x for x in said if on_subject(x) and LOOKS.search(x) and WHEN.search(x)]


def paid_back(b: blocks.Marks, question: str, reply: str, change: str) -> blocks.Mark:
    """Four things make this answer whole: the amount, where the money comes back from, how much that is each time or each month, and when somebody looks whether it did."""
    wrong = {m.said for m in b.mistakes} | set(b.doubts)
    mine = [x for x in cut(reply) if x not in wrong and on_subject(x)]
    asked, told = set(numbers.amounts(question)), COUNTS.sub("", reply)
    new = lambda x: set(offline.terms(x)) - set(offline.terms(question)) - CHOOSING - {offline.stem(w) for w in ("total", "need", "back", "money", "least")}  # noqa: E731
    has = {"the amount": bool(asked & set(numbers.amounts(told))),
           "where the money comes back from": any(BRINGS.search(x) and len(new(x)) > 1 for x in mine if x != change),
           "how much that is each time or each month": any(UNITS.search(x) and set(numbers.amounts(x)) - asked for x in mine),
           "when you check it": bool(change)}
    good, open_ = [k for k, v in has.items() if v], [k for k, v in has.items() if not v]
    return blocks.Mark(name="payback", score=len(good), reason=" ".join(filter(None, [f"You said {_and(good)}." if good else "", f"Still open: {_and(open_)}." if open_ else ""])))


def _and(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else f"{', '.join(xs[:-1])} and {xs[-1]}"


def names_choice(text: str, options: list[str]) -> bool:
    return not ORDERS.search(text) and (bool(WAITS.search(text)) or any(offline.overlap(o, text) >= 0.5 for o in options))


def marks_on_decision(b: blocks.Marks, reply: str, about: str, options: list[str], known: str, change: str) -> list[blocks.Mark]:
    """The lines that fit the question. What would change somebody's mind is there or not there, and never right or wrong."""
    lines, out = [x for x in FITS.get(about, ("reason", "cost")) if x != "first" or options], []  # without options there is none to name
    sentences = coach.split(reply)
    at = next((i for i, x in enumerate(sentences) if names_choice(x, options)), None) if "first" in lines else None
    says, (good, bad) = bool(change), _weigh(b)
    good += says + (at is not None)
    if "first" in lines:
        out.append(blocks.Mark(name="first", score=0 if at is None else MOST // 2 if at else MOST, reason="You name no option." if at is None else "You name the decision, but not in the first sentence." if at else "Your first sentence names the decision."))
    for name, mine, none in (("reason", [p for p in b.points if p.about != "limits"], "The passages give no reason for the business."), ("cost", [p for p in b.points if p.about == "limits"], "The passages do not say what a mistake costs.")):
        if name in lines:
            out.append(blocks.Mark(name=name, score=_whole(_part(mine)) if mine else None, reason=_of(mine) if mine else none))
    if "payback" in lines:  # its numbers are the reader's own, so no page and no briefing has to hold them
        paid = paid_back(b, b.question, reply, change)
        good += paid.score > 0
        out.append(paid)
    elif "change" in lines:
        out.append(blocks.Mark(name="change", score=MOST if says else 0, reason=f"You said it: “{change}”" if says else "You did not say what would change your mind."))
    elif numbers.amounts(told := COUNTS.sub("", reply)):  # a limit that somebody sets for themselves needs no source, so it is not asked for one
        odd = numbers.unknown(told, known)
        out.append(blocks.Mark(name="numbers", score=max(0, MOST - 2 * len(odd)), reason="Every number is in the briefing, on a page or your own." if not odd else
                               f"This number is not in the briefing: {odd[0]}. Where does it come from?" if len(odd) == 1 else f"These numbers are not in the briefing: {', '.join(odd[:4])}. Where do they come from?"))
    if good or bad:
        clear = _clear(reply)
        return out + [blocks.Mark(name="correct", score=_whole(good / (good + bad)), reason=_against(b)),
                      blocks.Mark(name="clear", score=clear[0], reason=clear[1])]
    return out + [blocks.Mark(name="correct", score=0, reason="None of it is about the decision."), blocks.Mark(name="clear", reason="There is nothing on the subject to listen to yet.")]


def settle_decision(b: blocks.Marks, wrong: set[str], reply: str, options: list[dict], before: list[str], about: str, choices: list[str], known: str, change: str) -> blocks.Marks | None:
    """As `settle`, for a reply about a decision. What would change somebody's mind stands in no page, so that question can be marked without one."""
    left = _backed(b, wrong)
    # With one point left, or with a fault that a page proves, there is something to say. A line without a point is not judged, and the rest is.
    if not (left.points or left.mistakes or left.doubts or left.holds) and about not in OWN:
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
    left.points, left.mistakes, left.holds, left.doubts = [p.model_copy(update={"said": "no"}) for p in left.points], [], [], []
    then = next((o for o in options if questions.one_question(o["question"]) and not questions.asked_before(o["question"], [*before, b.question])), None)
    left.next, left.next_about = (" ".join(then["question"].split()), then["about"]) if then else (None, None)
    return left
