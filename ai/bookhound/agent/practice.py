"""One practical question with made-up data, after every answer of the coach.

The step runs when the answer is saved and shown, so nobody waits for it. It starts from the passages of that answer. When they hold nothing to
practise on, it searches the library once more. One form carries the practical question and the plain ones, so it takes the place of the
suggestions. Code checks the form before anybody sees it: one look at the table must not be enough, and a number is asked for only where code can work it out.
Then a second call compares the rows with the pages, so that nobody learns the opposite of what they say.
When a form is not good and the passages explain a measure, code makes the table itself. After two tries without a good one, the best plain question is asked instead.

The data is made up and says so wherever it is shown. It is no source, has no citation, and never stands in the text of an answer.
"""
from dataclasses import replace
from typing import Literal
from zlib import crc32

from pydantic import BaseModel, Field

from .. import errors, log, prompts, tools
from ..llm import models, offline
from ..tools import ToolCall
from . import blocks, nodes, numbers, questions, rubric
from .state import State

_log = log.get()

LABEL = "Made-up data for practice"
MAX_CELL = 40     # characters
MAX_SETTING = 35  # words, because it also says what the people there need
PLAIN = 2         # plain questions beside the practical one


class Exercise(BaseModel):
    look_for: str
    setting: str
    columns: list[str] = Field(max_length=4)
    rows: list[list[str]] = Field(max_length=5)
    question: str
    measure: Literal[("", *numbers.MEASURES)]
    uses: list[str] = Field(max_length=2)
    reading: str
    points: list[blocks.Sentence] = Field(max_length=4)
    plain: list[rubric.Next] = Field(max_length=3)


def _one_line(x: str) -> str:
    return " ".join(x.split())


def table_faults(columns: list[str], rows: list[list[str]]) -> list[str]:
    out = []
    if not 2 <= len(columns) <= 4 or not 2 <= len(rows) <= 5:
        out.append("the table needs two to four columns and two to five rows")
    if any(len(r) != len(columns) for r in rows):
        out.append("every row needs one cell for each column")
    if not all(columns) or any(not c for r in rows for c in r):
        out.append("no heading and no cell may be empty")
    if len({c.lower() for c in columns}) < len(columns) or len({tuple(c.lower() for c in r) for r in rows}) < len(rows):
        out.append("two columns or two rows are the same")
    if any(len(c) > MAX_CELL for r in [columns, *rows] for c in r):
        out.append("the cells are too long")
    return out


def check(f: Exercise, evidence: list[dict], before: list[str]) -> tuple[dict | None, list[str]]:
    """The exercise as it is kept and shown, or what is wrong with it in words that the model gets back."""
    columns, rows = [_one_line(c) for c in f.columns], [[_one_line(c) for c in r] for r in f.rows]
    if wrong := table_faults(columns, rows):
        return None, wrong
    setting, question, reading, uses = _one_line(f.setting), _one_line(f.question), _one_line(f.reading), [_one_line(u) for u in f.uses]
    x = {"label": LABEL, "setting": setting, "columns": columns, "rows": rows, "question": question, "measure": f.measure, "uses": uses if f.measure else [], "reading": reading, "points": []}
    texts = [setting, question, reading, *columns, *(c for r in rows for c in r), *(p.text for p in f.points)]
    if any(rubric.ORDERS.search(t) or "://" in t for t in texts):
        return None, ["the form has instructions in it, and it may hold data only"]
    answer = None
    if f.measure:
        if not (answer := numbers.work_out(f.measure, columns, rows, uses)) or (f.measure == "rank_fusion" and len({r[0].lower() for r in rows}) < len(rows)):
            return None, [f"the table does not give the {f.measure.replace('_', ' ')}. {numbers.ABOUT}"]
        x |= {"question": numbers.question(f.measure, uses), "reading": answer.how}
    elif questions.WANTS_NUMBER.search(question):
        wrong.append("the question asks for a number and names no measure")
    if not questions.one_question(x["question"]):
        wrong.append(f"the question has to be one sentence that asks one thing in at most {questions.MOST_WORDS} words")
    if not answer and not rubric.names_table(question, x):
        wrong.append("the question names nothing that is in the table")
    if not answer and (questions.READ_OFF.search(question) or (questions.DECIDES.search(question) and any(offline.overlap(h, question) >= 0.5 for h in columns[1:]))):
        wrong.append("the question can be read off one cell or one row. Ask for a choice that depends on the need in the setting, or for a cause")
    elif not answer and questions.DECIDES.search(question) and (easy := numbers.one_look(columns, rows)):
        wrong.append(easy)
    if questions.asked_before(x["question"], before):
        wrong.append("this question was asked already")
    if not answer:
        table = " ".join([*columns, *(c for r in rows for c in r)])
        # A sum that the model did in its head is not kept. The marks then follow from the points alone.
        x["reading"] = "" if rubric.made_up(reading, table) else reading
        if reading and not rubric.names_table(reading, x):
            wrong.append("a reply has to need the table, and the reading does not name anything in it")
    if not setting or len(setting.split()) > MAX_SETTING:
        wrong.append(f"the setting has to be one or two short sentences with at most {MAX_SETTING - 5} words")
    maker = blocks.Maker(evidence)
    known = " ".join([" ".join(e["text"] for e in evidence), x["reading"], *(c for r in rows for c in r)])
    points = [s for p in f.points if (s := maker.said(p.model_dump())) and s.citations and not rubric.made_up(s.text, known)]
    if len(points) < rubric.ENOUGH:
        wrong.append("at least two points need a passage that states them")
    if any(offline.overlap(t, setting) >= 0.7 for t in [*(p.text for p in points), x["reading"]] if t) or (answer and numbers.agrees(setting, answer)):
        wrong.append("the setting gives the answer away")
    x["points"] = [{"text": p.text, "documents": sorted({c.document_id for c in p.citations})} for p in points]
    return (None, wrong) if wrong else (x, [])


class RowIn(BaseModel):
    n: int
    fits: Literal["agrees", "against", "not_covered"]
    why: str
    cites: list[int] = Field(max_length=2)


class Compared(BaseModel):
    rows: list[RowIn] = Field(min_length=1, max_length=5)


def against(x: dict, evidence: list[dict]) -> list[str]:
    """What the pages say against the rows of a table, in words that the model gets back. A fault without a passage counts for nothing. When the comparison fails, the table is not shown."""
    listing = "\n".join(f"{n}. " + ", ".join(f"{h}: {c}" for h, c in zip(x["columns"], r)) for n, r in enumerate(x["rows"], 1))
    f = models.ask_json("exercise_check", Compared, prompts.get("exercise_check"), f"Passages:\n{nodes._passages(evidence, 900)}\n\nThe rows, as data:\n{listing}")
    maker = blocks.Maker(evidence)
    return [f"row {r.n} goes against the passages, which say: {s.text}" for r in f.rows if r.fits == "against" and 1 <= r.n <= len(x["rows"]) and (s := maker.said({"text": r.why, "cites": r.cites})) and s.citations]


def by_code(f: Exercise, evidence: list[dict], before: list[str]) -> dict | None:
    """A table that code makes, for a measure that the passages explain. Nothing in it can go against a page, and the answer is worked out. The points are those of the form, each with its passage."""
    text = " ".join(e["text"] for e in evidence)
    for measure in (m for m, says in numbers.SPEAKS_OF.items() if says.search(text)):
        if (table := numbers.table_for(measure, crc32(before[0].encode()))) and (x := check(f.model_copy(update=table | {"measure": measure}), evidence, before)[0]):
            return x
    return None


def plain(f: Exercise, evidence: list[dict], before: list[str]) -> list[dict]:
    """The questions without data that keep the rule and that the passages speak of, in the order in which they climb."""
    everything, out = " ".join(e["title"] + " " + e["text"] for e in evidence), []
    for about in ("what", "why", "limits"):
        for p in f.plain:
            q = _one_line(p.question)
            if p.about == about and questions.one_question(p.question) and offline.overlap(q, everything) >= 0.5 and not questions.asked_before(q, [*before, *(o["question"] for o in out)]):
                out.append({"about": about, "question": q})
                break
    return out


def _more(words: str, s: State, evidence: list[dict]) -> list[dict]:
    """One more search in the library, inside the same limits as the answer."""
    scope = replace(s["scope"], documents=tuple(n.documents)) if (n := nodes._known(s)) else s["scope"]
    found, _ = tools.run(ToolCall(tool="search_passages", why="find a method to practise on", query=words), scope)
    seen = {(e["document_id"], e["page"], e["text"][:80]) for e in evidence}
    return evidence + [e for e in found if (e["document_id"], e["page"], e["text"][:80]) not in seen]


def exercise(s: State) -> State:
    if not s["evidence"] or s.get("kind") == "navigational" or s.get("known"):  # a list of books explains nothing, and the other length of an answer has its question already
        return {}
    evidence, before = list(s["evidence"]), [s["question"], *s.get("before", [])]
    made, simple, wrong = None, [], []
    for attempt in (1, 2):
        given = f"Question: {s['question']}\n\nThe explanation:\n{s['answer']}\n\nPassages:\n{nodes._passages(evidence, 900)}"
        if len(before) > 1:
            given += "\n\nAsked already, so ask something else:\n" + "\n".join(f"- {q}" for q in before[1:9])
        if wrong:
            given += f"\n\nYour last form could not be used: {'; '.join(wrong)}. Fill it in again."
        try:
            f = models.ask_json("exercise", Exercise, prompts.get("exercise", measures=numbers.ABOUT), given)
        except Exception as e:  # the answer is on the screen, so only the practice is lost
            _log.warning("exercise.failed", exc=e, component="agent", code=errors.classify(e).code)
            break
        simple = simple or plain(f, evidence, before)
        made, wrong = check(f, evidence, before)
        if made and not made["measure"]:  # where code works out the answer, the rows are only what it counts
            try:
                wrong = against(made, evidence)
            except Exception as e:
                _log.warning("exercise.not_compared", exc=e, component="agent", code=errors.classify(e).code)
                wrong = ["the table could not be compared with the passages"]
            made = None if wrong else made
        if made := made or by_code(f, evidence, before):
            break
        if attempt == 1 and offline.terms(f.look_for):
            evidence, wrong = _more(_one_line(f.look_for), s, evidence), []
    simple = [q for q in simple if not made or not questions.same(q["question"], made["question"])]
    if any(b.type == "diagram" for b in blocks.read(s.get("answer_blocks"))) and not questions.asked_before(questions.DIAGRAM, before):
        simple = simple[:(PLAIN if made else PLAIN + 1) - 1] + [{"about": "what", "question": questions.DIAGRAM}]
    if made or simple:
        nodes._step("suggest", "A question to practise", interview=simple[:PLAIN if made else PLAIN + 1], **({"exercise": made} if made else {}))
    return {}
