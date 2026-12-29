"""The executive advisor: the same search and the same check, as a short briefing for a decision, and then the question that a CFO would ask.

It has two steps of its own in the graph. `frame` stands before the writer and chooses what the briefing is for: a decision, an explanation, or what can
go wrong. `board` stands at the end and sets the questions. The reply to one runs through the interviewer (interviewer.py).

A briefing holds three sorts of text, and the page shows which is which. The reasons and the table come from pages and are checked like any answer.
The suggestion is a judgement: no page states it, so it is never counted as backed. `settle` shows it only while checked reasons carry it. What is
needed for the decision is for the reader to fill in, and no figure, person or date is ever put there.

A number needs an origin: a passage that its sentence cites, or the words of the reader. Code compares them (numbers.py), and the model can not offer an
assumption of its own.

Used only when the owner has turned on FEATURE_PERSONA_AGENTS.
"""
import re
from typing import Literal

from pydantic import BaseModel, Field

from .. import errors, log, prompts
from ..llm import models, offline
from . import blocks, kinds, nodes, numbers, questions, rubric
from .state import State

_log = log.get()

ENOUGH = 2      # checked reasons that a suggestion needs
MOST_NEEDS = 5
QUESTIONS = 3   # one is asked, and the others wait

US = r"(?:we|i|you|the (?:company|business|board|team|bank|firm))"
LEARNS = r"(?!\s+(?:\w+\s+)?(?:know|understand|learn|say|explain|tell|present)\b)"  # "What should I know about it?" asks for no decision
DECIDES = re.compile(rf"\b(?:should|shall) {US}\b{LEARNS}|\b{US} should\b{LEARNS}|\b(?:build|make|rent|lease)\s+(?:or|vs\.?|versus)\s+buy\b|\bbuy\s+(?:or|vs\.?|versus)\s+(?:build|make|rent|lease)\b"
                     rf"|\bworth (?:it|the|buying|building|paying|investing|doing)\b|\b(?:which|what)\b.*\b{US}\s+(?:\w+\s+)?(?:choose|pick|fund|buy|adopt)\b|\bcan we afford\b|\bdo we (?:really )?need\b|\bbusiness case\b"
                     r"|\b(?:recommend|help (?:me|us) (?:to )?decide|(?:our|this) decision)\b", re.I)
RISKS = re.compile(r"\brisk(?:s|y)?\b|\bwhat (?:could|can|might|may) go wrong\b|\bdownsides?\b|\bexposed to\b", re.I)

# Beside the question, for the guard and for the planner. Ask Bookhound and the coach have neither.
DOOR = ("The reader wants a briefing for a decision in a company, from what the books say. A choice for a company is then no personal advice, and its own figures in the question make it no task. "
        "Which shares to buy, and writing or sending something for the reader, stay what they are.\n")
COVER = "\nThis is for a decision in a company. Search for what the options bring, for what they cost and for what can go wrong. Make each of these a part, with the subject in it."


def decides(question: str) -> bool:
    return bool(DECIDES.search(question) or kinds.COMPARES.search(question))


def lines(question: str) -> State:
    """What this persona adds before anything is searched. How much may be searched stays the same."""
    return {"door": DOOR, "cover": COVER if decides(question) else ""}


def form_for(question: str, kind: str) -> str:
    """What the briefing is for. A list of books stays one."""
    if kind == "navigational":
        return kind
    return "brief" if kind == "comparison" or decides(question) else "brief_risks" if RISKS.search(question) else "brief_explained"


def frame(s: State) -> State:
    """Chooses the form and keeps the words of the reader, without a model. The planner writes the question anew, so a number that only stands there is not the reader's."""
    if models.is_offline():
        return {}
    asked, earlier = s.get("asked") or s["question"], s.get("earlier", [])
    kind = kinds.of(asked, s["question"], s.get("named"), bool(s["scope"].document_id), earlier)
    return {"kind": form_for(asked, kind), "typed": "\n".join([asked, *earlier]), "shortened": False}


# --- after the check

UNSETTLED = "Your books do not settle this. They back fewer than two reasons for a choice."
UNCHECKED = "The check of the reasons did not finish, so nothing is suggested."
UNFIT = "Nothing is suggested here. The suggestion that was written did not follow from the options and reasons below."


def fits(p: blocks.Pick | None, known: str) -> bool:
    """Whether a suggestion brings nothing of its own: its option and its numbers stand in the briefing or in the question, and it speaks of that option."""
    if not p or numbers.unknown(p.text, known):
        return False
    if rubric.WAITS.search(p.option) and rubric.WAITS.search(p.text):
        return True
    return offline.overlap(p.option, known) == 1 and offline.overlap(p.option, p.text) >= 0.5


def origins(said: list[blocks.Said], evidence: list[dict]) -> list[blocks.Number]:
    """Each number of the briefing with the page that states it. One that no cited page has came from the reader, because the check let no other pass."""
    out: dict[float | str, blocks.Number] = {}
    for x in said:
        for worth, written in numbers.amounts(x.text).items():
            pages = [c for c in x.citations if not numbers.unknown(written, evidence[c.n - 1]["text"])][:1]
            if worth not in out or (pages and out[worth].origin == "yours"):
                out[worth] = blocks.Number(text=written, citations=pages, origin="page" if pages else "yours")
    return list(out.values())


def settle(s: State) -> State:
    """The finished briefing, once `verify` has read every reason and no second draft is left. It runs inside that step, because an answer is saved as soon as it is checked.
    What no page backs goes, and a figure that was missing is asked for. Then code decides whether anything may be suggested."""
    everything, checks = blocks.read(s["answer_blocks"]), s["checks"]
    if not (b := next((x for x in everything if x.type == "brief"), None)):
        return {}  # the form could not be filled in, and the answer is running text
    mine = {x.text for x in blocks.statements(b)}
    gone = [c | {"of": "brief"} for c in checks["unsupported"] if c["text"] in mine]
    stay, wrong = [c for c in checks["unsupported"] if c["text"] not in mine], {c["text"] for c in gone}
    table, withdrawn = next((x for x in everything if x.type == "compare_table"), None), checks.get("withdrawn", []) + gone
    checks = checks | {"claims": checks["claims"] - len(gone), "unsupported": stay} | ({"withdrawn": withdrawn} if withdrawn else {})
    left = b.model_copy(deep=True, update={"so_what": b.so_what if b.so_what and b.so_what.text not in wrong else None, "reasons": [r for r in b.reasons if r.text not in wrong], "settled": True})
    if not left.so_what and not left.reasons and not table:
        return nodes._declined(s, s["kind"]) | {"checks": checks | {"answered": False}}
    # The sentence is gone, and what it wanted to say is asked for without its number.
    figures = [f"A figure for this: {numbers.WRITTEN.sub('…', c['text'])}" for c in withdrawn if c.get("reason", "").startswith(numbers.UNKNOWN)]
    left.needs = [*figures, *(n for n in left.needs if n not in figures)][:MOST_NEEDS]
    cells = [c for row in table.rows for c in row[1:]] if table else []
    said = [*blocks.statements(left), *cells]
    if left.mode == "decision":
        known = " ".join([s.get("typed", ""), *(x.text for x in said), *(table.columns if table else [])])
        left.open = UNCHECKED if not checks["complete"] else UNSETTLED if len(left.reasons) < ENOUGH else "" if fits(left.pick, known) else UNFIT
    if left.open or left.mode != "decision":
        left.pick = None
    left.numbers = origins([*said, *([blocks.Said(text=left.pick.text)] if left.pick else [])], s["evidence"])
    before, now = blocks.as_text([b]), blocks.as_text([left])
    return {"answer_blocks": blocks.dump([left if x is b else x for x in everything]), "answer": s["answer"].replace(before, now), "checks": checks}


# --- the questions of the CFO

class Asks(BaseModel):
    about: Literal["decision", "why", "cost", "change"]
    question: str


class Board(BaseModel):
    questions: list[Asks] = Field(min_length=1, max_length=5)


class BoardPlain(BaseModel):
    questions: list[rubric.Next] = Field(min_length=1, max_length=5)


ABOUT = {
    True: "`about`: `decision` asks which option they choose and what they do first, `why` asks for the business reason, `cost` asks what a mistake would cost, and `change` asks what would change their mind. Take three different ones.",
    False: "`about`: `what` asks to say it simply for the business, `why` asks why it matters, and `limits` asks where it fails or what it costs. Take each one once.",
}
ALWAYS = {True: {"about": "change", "question": "What would make you change this decision?"}, False: {"about": "what", "question": "What does this mean for the business?"}}  # when the model gives none


def choose(found: list[dict], before: list[str], known: str) -> list[dict]:
    """The questions that keep the rule, were not asked yet and bring no number of their own."""
    out: list[dict] = []
    for x in found:
        q = " ".join(x["question"].split())
        if questions.one_question(x["question"]) and not numbers.unknown(q, known) and not rubric.ORDERS.search(q) and not questions.asked_before(q, [*before, *(o["question"] for o in out)]):
            out.append({"about": x["about"], "question": q})
    return out[:QUESTIONS]


def board(s: State) -> State:
    """Three questions, in one call and in place of the suggestions. No answers stand beside them: this runs after the check, so they would be unchecked, and reading an answer is no practice."""
    if not s["evidence"] or s.get("kind") == "navigational":
        return {}
    decision = any(b["type"] == "brief" and b["mode"] == "decision" for b in s.get("answer_blocks") or [])
    before = [s["question"], *s.get("before", [])]
    given = f"Their question: {s.get('typed') or s['question']}\n\nThe briefing:\n{s['answer']}\n\nPassages:\n{nodes._passages(s['evidence'], 700)}"
    if len(before) > 1:
        given += "\n\nAsked already, so ask something else:\n" + "\n".join(f"- {q}" for q in before[1:9])
    found: list[dict] = []
    try:
        f = models.ask_json("exec_board", Board if decision else BoardPlain, prompts.get("exec_board", about=ABOUT[decision]), given)
        found = [q.model_dump() for q in f.questions]
    except Exception as e:  # the briefing is on the screen, and one question needs no model
        _log.warning("exec.no_questions", exc=e, component="agent", code=errors.classify(e).code)
    if asked := choose(found, before, f"{s.get('typed', '')} {blocks.NUMBERS.sub('', s['answer'])}") or choose([ALWAYS[decision]], before, ""):
        nodes._step("suggest", "A question to practise", interview=asked)
    return {}
