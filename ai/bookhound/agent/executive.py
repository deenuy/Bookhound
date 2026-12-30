"""The executive advisor: the same search and the same check, as a short briefing for a decision, and then the question that a CFO would ask.

It has three steps of its own in the graph. `aim` stands before the planner: it tells what the briefing is for, a decision, a case for the board, an
explanation, or what can go wrong, and reads the budget, the people and the time from the question. `frame` stands before the writer and chooses the
form. `board` stands at the end and sets the questions. The reply to one runs through the interviewer (interviewer.py).

A briefing holds three sorts of text, and the page shows which is which. The reasons and the table come from pages and are checked like any answer.
The suggestion is a judgement: no page states it, so it is never counted as backed. `settle` shows it only while checked reasons carry it. What is
needed for the decision is for the reader to fill in, and no figure, person or date is ever put there.

A number needs an origin: a passage that its sentence cites, the words of the reader, or a sum of those that code did. Code compares them (numbers.py),
and the model can not offer an assumption of its own.

Used only when the owner has turned on FEATURE_PERSONA_AGENTS.
"""
import re
from typing import Literal

from pydantic import BaseModel, Field

from .. import errors, log, prompts, tracing
from ..llm import models, offline
from . import blocks, kinds, nodes, numbers, questions, rubric
from .state import State

_log = log.get()

ENOUGH = 2      # checked reasons that a suggestion needs. A cost is no reason to do something, so it is not counted
MOST_NEEDS = 5
SEARCHES = 1    # more rounds of research after the first. What only the company knows is in no book, and looking for it again cost a minute
QUESTIONS = 3   # one is asked, and the others wait

US = r"(?:we|i|you|the (?:company|business|board|team|bank|firm))"
LEARNS = r"(?!\s+(?:\w+\s+)?(?:know|understand|learn|say|explain|tell|present)\b)"  # "What should I know about it?" asks for no decision
DECIDES = re.compile(rf"\b(?:should|shall) {US}\b{LEARNS}|\b{US} should\b{LEARNS}|\b(?:build|make|rent|lease)\s+(?:or|vs\.?|versus)\s+buy\b|\bbuy\s+(?:or|vs\.?|versus)\s+(?:build|make|rent|lease)\b"
                     rf"|\bworth (?:it|the|buying|building|paying|investing|doing)\b|\b(?:which|what)\b.*\b{US}\s+(?:\w+\s+)?(?:choose|pick|fund|buy|adopt)\b|\bcan we afford\b|\bdo we (?:really )?need\b"
                     r"|\b(?:recommend|help (?:me|us) (?:to )?decide|(?:our|this) decision)\b", re.I)
# Somebody has to be won over. "How does spending on tests bring down costs?" was read as "how do tests get cheaper", which is the opposite.
PERSUADES = re.compile(r"\b(?:convince|persuade|win over|justify|pitch|sell (?:this|it|the idea)|business case|make (?:the|a|our) (?:\w+ )?case|buy-in|get (?:\w+ )?(?:approval|funding)|return on investment|roi|pay(?:s|ing)? (?:off|for (?:itself|themselves)))\b", re.I)
RISKS = re.compile(r"\brisk(?:s|y)?\b|\bwhat (?:could|can|might|may) go wrong\b|\bdownsides?\b|\bexposed to\b", re.I)

# Beside the question, for the guard and for the planner. Ask Bookhound and the coach have neither.
DOOR = ("The reader wants a briefing for a decision in a company, from what the books say. A choice for a company is then no personal advice, and its own figures in the question make it no task. "
        "Which shares to buy, and writing or sending something for the reader, stay what they are.\n")
COVER = {
    "decision": "\nThis is for a decision in a company. Search for what doing it brings, for what it costs, for what can go wrong, and for a smaller or cheaper way to get the same result. Make each of these a part, with the subject in it. The company's own budget, people and dates are in no book, so do not search for them.",
    "case": "\nThe reader has to win a board over for this spending. Search for what the spending brings the business: failures and repairs that it avoids, money and time that it saves, trust and quality, and what happens without it. Do not search for how to make the thing itself cheaper. One search is for what it costs and where it falls short. Make each of these a part, with the subject in it. The company's own figures are in no book, so do not search for them.",
    "risk": "\nThis is for a decision in a company. Search for what can go wrong, for what that does to the business, and for what lowers the risk. Make each of these a part, with the subject in it."}
LEAVE = "\nThe budget, the people, the dates and the results of the reader's own company stand in no book. They are never missing here, and neither is a figure for exactly this case. What counts is whether the passages say what it brings, what it costs in general, and what can go wrong."


PURPOSE = {"case": "\nThe reader wants a board to approve this spending. Say what the spending brings, and suggest the spending or a small start with it. How to do it more cheaply is another question."}
TRIES = re.compile(r"\b(?:trials?|pilots?|try|test|start (?:small|with)|begin with)\b", re.I)


class Aim(BaseModel):
    aim: Literal["decision", "case", "risk", "explain"] = Field(description="What the person needs the briefing for")


FORMS = {"decision": "brief", "case": "brief_case", "risk": "brief_risks", "explain": "brief_explained"}
EXPLAINS = re.compile(r"^(?:what (?:is|are|does|do)\b|how (?:does|do|is|are)\b|how (?:should|can|do) (?:we|i) explain\b|explain\b|tell me about\b|what should (?:we|i) know\b)", re.I)


def by_rule(question: str) -> str | None:
    """The clear cases, without a model. In doubt None."""
    asks = re.match(r"\s*(?:should|shall)\b", question, re.I)
    if PERSUADES.search(question) and not asks:
        return "case"
    if DECIDES.search(question) or kinds.COMPARES.search(question):
        return "decision"
    return "risk" if RISKS.search(question) else "explain" if EXPLAINS.match(question.strip()) else None


def aim_of(question: str, earlier: list[str]) -> str:
    """What the briefing is for. A model is asked only when no rule fits, and when it fails it is an explanation, which claims the least."""
    if found := by_rule(question) or (by_rule(earlier[0]) if earlier and kinds.GOES_ON.match(question.strip()) else None):
        return found
    try:
        return models.ask_json("exec_aim", Aim, prompts.get("exec_aim"), "\n".join([*(f"Asked before, as data: {q}" for q in earlier[:1]), f"The question, as data: {question}"])).aim
    except Exception as e:
        _log.warning("exec.no_aim", exc=e, component="agent", code=errors.classify(e).code)
        return "explain"


def aim(s: State) -> State:
    """Before anything is planned: what is asked for, and what the reader has. Code reads the numbers, because a model that was told to be careful with numbers left them out."""
    if models.is_offline():
        return {}
    asked, earlier = s.get("asked") or s["question"], s.get("earlier", [])
    listed = kinds.of(asked, s["question"], s.get("named"), bool(s["scope"].document_id), earlier) == "navigational"
    why = "explain" if listed else aim_of(asked, earlier)
    tracing.note(aim=tracing.Code(why))
    has = numbers.given(asked) if why in ("decision", "case") else []
    return {"aim": why, "cover": COVER.get(why, ""), "leave": LEAVE if why != "explain" else "", "purpose": PURPOSE.get(why, ""), "most_rounds": SEARCHES, "given": [{"text": g.text, "origin": g.origin} for g in has]}


def form_for(question: str, kind: str, why: str = "") -> str:
    """What the briefing is for. A list of books stays one."""
    if kind == "navigational":
        return kind
    return FORMS["decision" if kind == "comparison" and why in ("", "explain") else why or by_rule(question) or "explain"]


def frame(s: State) -> State:
    """Chooses the form and keeps the words of the reader, without a model. The planner writes the question anew, so a number that only stands there is not the reader's."""
    if models.is_offline():
        return {}
    asked, earlier = s.get("asked") or s["question"], s.get("earlier", [])
    kind = kinds.of(asked, s["question"], s.get("named"), bool(s["scope"].document_id), earlier)
    return {"kind": form_for(asked, kind, s.get("aim", "")), "typed": "\n".join([asked, *earlier, *(g["text"] for g in s.get("given", []))]), "shortened": False}


# --- after the check

UNSETTLED = "Your books do not settle this. They back fewer than two reasons for a choice. What it costs is not counted as one."
UNCHECKED = "The check of the reasons did not finish, so nothing is suggested."
UNFIT = "Nothing is suggested here. The suggestion that was written did not follow from the options and reasons below."


def fits(p: blocks.Pick | None, known: str, options: list[str] = ()) -> bool:
    """Whether a suggestion brings nothing of its own: its option and its numbers stand in the briefing or in the question, and it speaks of that option.
    "A small trial of hybrid search" is about the option Hybrid search, so the whole name of the option in it is enough."""
    if not p or numbers.unknown(p.text, known):
        return False
    if rubric.WAITS.search(p.option) and rubric.WAITS.search(p.text):
        return True
    if TRIES.search(p.option) and TRIES.search(p.text):
        return True
    if any(offline.overlap(o, p.option) == 1 and offline.overlap(o, p.text) >= 0.5 for o in options):
        return True
    return offline.overlap(p.option, known) == 1 and offline.overlap(p.option, p.text) >= 0.5


def named(p: blocks.Pick | None, options: list[str]) -> blocks.Pick | None:
    """A suggestion that leaves out which option it is about says it first. "Start with a part of the answers" is about Spot-checking, and the page has to say so."""
    others = [o for o in options if p and o.lower() != p.option.lower()]
    if p and len(others) < len(options) and offline.overlap(p.option, p.text) < 0.5 and not any(offline.overlap(o, p.text) >= 0.5 for o in others):  # "Buy: build it in the house" would be nonsense
        return p.model_copy(update={"text": f"{p.option}: {p.text[:1].lower() + p.text[1:] if p.text[1:2].islower() else p.text}"})
    return p


def carries(b: blocks.Brief) -> int:
    """How many reasons speak for the suggestion. To wait or to leave things as they are is carried by what speaks against doing it."""
    waits = bool(b.pick and (rubric.WAITS.search(b.pick.option) or b.pick.option == blocks.DO_NOTHING))
    return sum(r.side in (("", "against") if waits else ("", "for")) for r in b.reasons)


def planned(p: blocks.Pick, known: str, has: list[dict]) -> blocks.Pick:
    """The suggestion with its plan. A step with a number that nobody gave goes, and when to look again follows from the time that the reader has."""
    known += " " + " ".join(str(numbers.IN_WORDS[w]) for w in re.findall(r"[a-z]+", known.lower()) if w in numbers.IN_WORDS)
    # "Ten questions" and "three weeks" are numbers too. "Ask two suppliers" is a way to speak.
    in_digits = lambda x: re.sub(r"([A-Za-z]+)(?=(\s+(?:day|week|month|quarter|year)s?\b)?)", lambda m: str(n) if (n := numbers.IN_WORDS.get(m[1].lower(), 0)) > 3 or n and m[2] else m[1], x)  # noqa: E731
    fine = lambda x: x if x and not numbers.unknown(in_digits(x), known) and numbers.times(x) <= numbers.times(known) else ""  # noqa: E731
    half, money = next((g["text"].removeprefix(HALF) for g in has if g["text"].startswith(HALF)), ""), _money(has)
    look = f"Decide again after {half}, half of your time, before {'the rest of the ' + money if money else 'the rest'} is spent." if half and not rubric.WAITS.search(p.option) else ""
    # "Build it now" beside "decide again after six weeks" says two things, so the hurry goes and the steps stay.
    text = f"{HURRIES.sub('', p.text).strip()} {IN_STEPS}" if look and not (TRIES.search(p.option) or TRIES.search(p.text)) else p.text
    return p.model_copy(update={"text": text, "first": fine(p.first), "stop": (x := STOPS.sub("", fine(p.stop)))[:1].upper() + x[1:], "measures": [m[:1].lower() + m[1:] if m[1:2].islower() else m for m in p.measures if fine(m) and (not blocks.TECHNICAL.search(m) or blocks.COSTS.search(m))] or [STILL], "look": look})


STOPS = re.compile(r"^(?:stop|pause|end|halt|cancel)(?: (?:it|this|the (?:trial|project|work)))? (?:if|when|once|as soon as)\s+", re.I)
HURRIES = re.compile(r",?\s*\b(?:right now|right away|now|immediately|at once|straight away|today)\b", re.I)
IN_STEPS = "Start small, and decide halfway."
OFTEN, EACH = re.compile(r"\b(?:monthly|a month|each month|per month|volume|how (?:many|often)|number of)\b", re.I), re.compile(r"\bcosts?\b.*\b(?:per|each|one|an?|unresolved|failed|missed)\b", re.I)
STILL = "how often the problem still happens"
HALF = "half of the time is "
NEEDED = ("How often the problem happens now, each month", "What it costs you each time")  # without these two nobody can say whether it pays off


def _money(has: list[dict]) -> str:
    return next((g["text"] for g in has if g["origin"] == "yours" and numbers.MONEY.fullmatch(g["text"])), "")


def aloud(p: blocks.Pick, has: list[dict]) -> dict:
    """The first and the last line for the meeting. Code writes them from the plan, so there is always a decision to say, short enough to say it."""
    half = next((g["text"].removeprefix(HALF) for g in has if g["text"].startswith(HALF)), "")
    first = "I recommend that we wait." if rubric.WAITS.search(p.option) else "I recommend a small trial before the full work." if TRIES.search(p.option) else f"I recommend this option{', in steps' if p.look else ''}: {p.option}."
    last = f"We decide again after {half}." if p.look else f"We judge it by {p.measures[0]}." if p.measures else ""
    return {"opening": first, "closing": last if len(last.split()) <= blocks.SAID_ALOUD else ""}


def drawn(p: blocks.Pick, has: list[dict]) -> blocks.Diagram | None:
    """The plan as a picture, when the pages gave none: from the option over what is measured to the choice to go on or to stop."""
    if rubric.WAITS.search(p.option) or not p.measures:
        return None
    half, money = next((g["text"].removeprefix(HALF) for g in has if g["text"].startswith(HALF)), ""), _money(has)
    result, choice = p.measures[0][:1].upper() + p.measures[0][1:], "Go on or stop"
    better, worse = (f"Spend the rest of {money}", f"Stop and keep the rest of {money}") if money else ("Do the full work", "Stop")
    ways = [(p.option, "is judged by", result, f"{p.option} is judged by {p.measures[0]}."), (result, f"after {half}" if half else "then decide", choice, f"{'After ' + half if half else 'Then'} the result decides whether to go on or stop."),
            (choice, "it is better", better, f"When it is better: {better[:1].lower() + better[1:]}."), (choice, "it is not", worse, f"When it is not: {worse[:1].lower() + worse[1:]}.")]
    return blocks.Diagram(own=True, arrows=[blocks.Arrow(text=text, citations=[], source=x, label=label, target=y) for x, label, y, text in ways])


def brings(has: list[dict]) -> tuple[list[dict], list[str]]:
    """What the reader has, with the sum that a board asks for first, and what is still open about it."""
    money = _money(has)
    people = any(g["origin"] == "yours" and numbers.PEOPLE.match(g["text"]) for g in has)
    more = [{"text": f"months until it has paid for itself = {money} ÷ what it saves in a month", "origin": "derived"}] if money else []
    return [*(g for g in has if not g["text"].startswith(HALF)), *more], [*NEEDED, *([f"Whether the {money} also has to pay for the people"] if money and people else [])]


def origins(said: list[blocks.Said], evidence: list[dict]) -> list[blocks.Number]:
    """Each number of the briefing with the page that states it. One that no cited page has came from the reader, because the check let no other pass."""
    out: dict[float | str, blocks.Number] = {}
    for x in said:
        for worth, written in numbers.amounts(x.text).items():
            pages = [c for c in x.citations if not numbers.unknown(written, evidence[c.n - 1]["text"])][:1]
            if worth not in out or (pages and out[worth].origin == "yours"):
                out[worth] = blocks.Number(text=written, citations=pages, origin="page" if pages else "yours")
    return list(out.values())


def with_benefit(t: blocks.CompareTable, b: blocks.Brief) -> blocks.CompareTable | None:
    """The table with the benefit of the option that the question asks for, when its own entry was refused or never written. A reason for it that the check has read says the same,
    so the empty place was only a gap between two parts of one page. None when there is nothing to fill in, or no such reason."""
    row = next((i for i, r in enumerate(t.rows) if r[0].text == blocks.ASPECTS[0]), None)
    if row is None or len(t.columns) < 2 or t.columns[1] in blocks.ALWAYS_THERE or t.rows[row][1].text != "Not covered":
        return None
    name, others = t.columns[1], [c for c in t.columns[2:] if c not in blocks.ALWAYS_THERE]
    # In a case for a board every reason speaks for the spending. Between two options it has to name the one that it is about.
    about = lambda r: not any(offline.overlap(o, r.text) == 1 for o in others) and (b.mode == "case" or offline.overlap(name, r.text) == 1)  # noqa: E731
    reason = next((r for r in b.reasons if r.side == "for" and r.citations and about(r)), None)
    if not reason:
        return None
    rows = [[blocks.Said(text=reason.text, citations=reason.citations) if (i, k) == (row, 1) else c for k, c in enumerate(r)] for i, r in enumerate(t.rows)]
    return t.model_copy(update={"rows": rows})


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
    left = b.model_copy(deep=True, update={"so_what": b.so_what if b.so_what and b.so_what.text not in wrong else None, "reasons": [r for r in b.reasons if r.text not in wrong], "say": [x for x in b.say if x.text not in wrong], "settled": True})
    if not left.so_what and not left.reasons and not table:
        return nodes._declined(s, s["kind"]) | {"checks": checks | {"answered": False}}
    # The sentence is gone, and what it wanted to say is asked for without its number.
    figures = [f"A figure for this: {numbers.WRITTEN.sub('…', c['text'])}" for c in withdrawn if c.get("reason", "").startswith(numbers.UNKNOWN)]
    has, unclear = brings(s.get("given", [])) if left.mode in ("decision", "case") else ([], [])
    # The model's own words for the two facts that decide it are nearer to the question than the fixed ones.
    unclear = [n for n in unclear if not (n in NEEDED and any((OFTEN, EACH)[NEEDED.index(n)].search(x) for x in left.needs))]
    left.needs = [*figures, *unclear, *(n[:1].upper() + n[1:] for n in left.needs if n not in figures)][:MOST_NEEDS]
    left.given = [blocks.Has(**g) for g in has]
    if table and (full := with_benefit(table, left)):
        everything = [full if x is table else x for x in everything]
        s = s | {"answer": s["answer"].replace(blocks.as_text([table]), blocks.as_text([full]))}
        # The page counts what stands empty in the table. This one no longer does, so it counts as a statement that went.
        refused = f"{full.columns[1]}, {blocks.ASPECTS[0]}: "
        checks["withdrawn"] = [c | {"of": "brief"} if c["text"].startswith(refused) and "of" not in c else c for c in checks.get("withdrawn", [])] or None
        checks = {k: v for k, v in checks.items() if v is not None}
        table = full
    cells = [c for row in table.rows for c in row[1:]] if table else []
    said = [*blocks.statements(left), *cells]
    if left.mode in ("decision", "case"):
        options = [c for c in table.columns if c] if table else []
        left.pick = named(left.pick, options)
        known = " ".join([s.get("typed", ""), *(x.text for x in said), *(table.columns if table else [])])
        left.open = UNCHECKED if not checks["complete"] else UNSETTLED if carries(left) < ENOUGH else "" if fits(left.pick, known, options) else UNFIT
    if left.open or left.mode not in ("decision", "case"):
        left.pick = None
    if left.pick:
        left.pick = planned(left.pick, known, s.get("given", []))
        left.pick = left.pick.model_copy(update=aloud(left.pick, s.get("given", [])))
    plan = drawn(left.pick, s.get("given", [])) if left.pick and not any(x.type == "diagram" for x in everything) else None
    shown = " ".join(g["text"] for g in has)  # those stand under their own heading already
    left.numbers = [n for n in origins([*said, *([blocks.Said(text=left.pick.text)] if left.pick else [])], s["evidence"]) if n.origin == "page" or numbers.unknown(n.text, shown)]
    before, now = blocks.as_text([b]), blocks.as_text([left])
    return {"answer_blocks": blocks.dump([*(left if x is b else x for x in everything), *([plan] if plan else [])]), "answer": s["answer"].replace(before, now) + (f"\n\n{blocks.as_text([plan])}" if plan else ""), "checks": checks}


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
PAYBACK = "What do we have to save to pay back"
PAYS_BACK = re.compile(rf"{PAYBACK}\b", re.I)
ALWAYS = {True: [{"about": "cost", "question": "What does it cost us if this fails?"}, {"about": "change", "question": "What would make you change this decision?"}, {"about": "decision", "question": "What would you do first if we approve this?"}],
          False: [{"about": "what", "question": "What does this mean for the business?"}, {"about": "why", "question": "Why does this matter to us now?"}, {"about": "limits", "question": "What can go wrong for us?"}]}  # for the places that the model leaves empty
# "Why must we normalise scores?" is a question for an engineer, and "How do weaker models cut costs?" one for a book. A CFO asks about us, and about money, risk, time or the choice.
US_TOO = re.compile(r"\b(?:we|us|our|you|your|this|it)\b", re.I)
BUSINESS = re.compile(r"\b(?:costs?|cheap\w*|pay\w*|paid|spen[dt]\w*|sav(?:e|es|ed|ing|ings)|lose|loss|lost|earn|money|budget|price|revenue|profit|worth|value|business|company|board|risks?|fails?|failed|failure|wrong|stop|change|decide|decision|choose|option|fund\w*|approve|first|customers?|users?|people|staff|team|hire|months?|weeks?|years?|quarter|when|measure|prove|know|show|return|get back|wait|delay\w*|afford|trial|pilot|matters?|need|instead)\b", re.I)


def of_a_cfo(question: str) -> bool:
    return bool(US_TOO.search(question) and BUSINESS.search(question)) and not (blocks.TECHNICAL.search(question) and not blocks.COSTS.search(question))


def choose(found: list[dict], before: list[str], known: str) -> list[dict]:
    """The questions that keep the rule, are a CFO's, were not asked yet and bring no number of their own."""
    out: list[dict] = []
    for x in found:
        q = " ".join(x["question"].split())
        if questions.one_question(x["question"]) and of_a_cfo(q) and not numbers.unknown(q, known) and not rubric.ORDERS.search(q) and not questions.asked_before(q, [*before, *(o["question"] for o in out)]):
            out.append({"about": x["about"], "question": q})
    return out[:QUESTIONS]


def board(s: State) -> State:
    """Three questions, in one call and in place of the suggestions. No answers stand beside them: this runs after the check, so they would be unchecked, and reading an answer is no practice."""
    if not s["evidence"] or s.get("kind") == "navigational":
        return {}
    decision = any(b["type"] == "brief" and b["mode"] in ("decision", "case") for b in s.get("answer_blocks") or [])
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
    if decision and (money := _money(s.get("given") or [])):  # the first question of every board, and no model has to think of it
        found = [{"about": "cost", "question": f"{PAYBACK} {money}?"}, *(q for q in found if q["about"] != "cost")]
    if asked := choose([*found, *ALWAYS[decision]], before, f"{s.get('typed', '')} {blocks.NUMBERS.sub('', s['answer'])}"):
        nodes._step("suggest", "A question to practise", interview=asked)
    return {}
