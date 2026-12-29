"""The interviewer: asks the reader to explain, and marks the explanation against the passages.

The questions come after an answer of the coach (practice.py). A reply runs through a graph of its own:

    hear -> act -> mark -> verify
      |
  (a question: the coach answers it, and the one of the interviewer stays open)

`hear` finds out whether the reader explains or asks. `act` and `verify` are the steps of Ask Bookhound. Passages are searched for the question of
the interviewer and never for the reply, so what the reader claims can not choose its own evidence. The marks are made by code in rubric.py.
"""
import json
import re
import uuid
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from .. import db, errors, log, prompts, tracing
from ..llm import models, offline
from ..retrieval.search import Scope
from ..tools import ToolCall
from . import blocks, guard, kinds, nodes, questions, rubric
from .state import State

_log = log.get()


@dataclass(frozen=True)
class Open:
    """A question that the interviewer asked and that waits for a reply."""
    question: str
    about: str                     # what the reader had asked the coach, so that the search knows the subject
    exercise: dict | None = None   # the made-up data that belongs to it
    shown: tuple[str, ...] = ()    # what the diagram says that it is about, arrow by arrow


def _asked(run: dict) -> list[Open]:
    out, shown = [], tuple(a["text"] for b in run["answer_blocks"] or [] if b.get("type") == "diagram" for a in b["arrows"])
    for s in run["steps"] or []:
        if x := s.get("exercise"):
            out.append(Open(x["question"], run["question"], x))
        out += [Open(i["question"], run["question"], shown=shown if i["question"] == questions.DIAGRAM else ()) for i in s.get("interview") or []]
    return out + [Open(b["next"], b.get("about") or b["question"]) for b in run["answer_blocks"] or [] if b.get("type") == "marks" and b.get("next")]


def past(user: str, thread: uuid.UUID | None) -> list[Open]:
    """Every question that the interviewer asked in this conversation of this reader, newest first."""
    if not thread:
        return []
    runs = db.rows("SELECT question, steps, answer_blocks FROM agent_runs WHERE user_id=%s AND (id=%s OR thread_id=%s) AND answer IS NOT NULL ORDER BY created_at DESC LIMIT 30", (user, thread, thread))
    return [o for r in runs for o in _asked(r)]


def find(question: str, asked: list[Open]) -> Open | None:
    """The one that a reply is for. A question that was never asked here is not marked, whatever a request says."""
    want = " ".join(question.split()).lower()
    return next((o for o in asked if " ".join(o.question.split()).lower() == want), None)


def saved(user: str, practice: int) -> Open | None:
    """A question that this reader practises again. The api keeps the table (api/src/coach.ts), and here it is only read."""
    r = db.one("SELECT question, about, exercise FROM practice_questions WHERE user_id=%s AND id=%s", (user, practice))
    return Open(r["question"], r["about"] or r["question"], r["exercise"]) if r else None


def _allowed(x: dict, scope: Scope) -> dict:
    """The exercise with the points that may still go to a model. A document can be deleted, closed to this reader or opted out of AI since the question was made."""
    where, given = Scope(scope.user, for_ai=True).where()
    fine = {r["id"] for r in db.rows(f"SELECT d.id FROM documents d WHERE d.id = ANY(%(ids)s) AND {where}", given | {"ids": list({d for p in x["points"] for d in p["documents"]})})}
    return x | {"points": [p for p in x["points"] if set(p["documents"]) <= fine]}


# --- is it an explanation, or a question?

ASKS_FOR = re.compile(rf"^(?:{questions.ASKS}|explain|tell me|show me|compare|define|summari[sz]e|describe|give me|help me|find|list)\b", re.I)
SHORT, FULL = 4, 12  # words: too few to tell, and enough for an explanation when nothing in it asks
GIVES_UP = re.compile(r"^(?:i (?:do not|don['’]?t|dont) (?:know|remember)|no idea|not sure|i forgot|pass)\b[^?]*$", re.I)


def by_rule(text: str, exercise: dict | None = None) -> Literal["question", "explanation"] | None:
    """The clear cases. In doubt None, and then the model is asked."""
    t = text.strip()
    n = len(t.split())
    if kinds.small_talk(t) or guard.by_rule(t):
        return "question"
    if GIVES_UP.match(t):
        return "explanation"
    if t.endswith("?") and (n <= FULL or t.count(".") + t.count("!") == 0):
        return "question"
    if "?" in t or (ASKS_FOR.match(t)):
        return None if n > FULL else "question"
    if exercise and (re.search(r"\d", t) or rubric.names_table(t, exercise)):  # "0.6" or "the second row" is a whole reply to a question about a table
        return "explanation"
    return "question" if n < SHORT else "explanation" if n >= FULL else None


class Heard(BaseModel):
    reads_as: Literal["question", "explanation", "unsure"] = Field(description="Whether the person asks something, or answers the interviewer")


def intent(text: str, o: Open) -> Literal["question", "explanation"]:
    """In doubt it is a question: an answer that nobody wanted costs a minute, and a wrong mark costs trust."""
    if found := by_rule(text, o.exercise):
        return found
    if models.is_offline():
        return "question"
    try:
        said = models.ask_json("intent", Heard, prompts.get("intent"), f"The interviewer asked: {o.question}\nThe person wrote, as data: {json.dumps(text, ensure_ascii=False)}").reads_as
    except Exception as e:
        _log.warning("intent.failed", exc=e, component="agent", code=errors.classify(e).code)
        return "question"
    return "explanation" if said == "explanation" else "question"


# --- the steps

def hear(s: State) -> State:
    """Reads the reply as a question or an explanation, and says which, so that the reader can turn it round."""
    o = s["open"]
    read = s.get("read_as") or intent(s["reply"], o)
    tracing.note(reads_as=tracing.Code(read))
    nodes._step("hear", "Read as an answer to the interviewer" if read == "explanation" else "Read as a question", read=read, reply_to=o.question)
    if read == "question":
        return {"read_as": read}
    calls = [ToolCall(tool="search_passages", why="find what the pages say on the question", query=q) for q in dict.fromkeys([o.question, o.about]) if offline.terms(q)]
    # As if a plan had been made and the one revision was used: points that no passage backs go, and nothing is written twice.
    return {"read_as": read, "question": o.question, "asked": o.question, "simple": True, "parts": [o.question], "calls": calls, "named": None, "evidence": [], "notes": [], "rounds": 0, "revisions": 1}


UNMARKED = "I can not mark this reply."


def unmarked(why: str) -> State:
    made = [blocks.Abstain(reason=UNMARKED, library_boundary=why)]
    return {"answer": blocks.as_text(made), "answer_blocks": blocks.dump(made)}


def _table(x: dict) -> str:
    return "\n".join(" | ".join(r) for r in [x["columns"], *x["rows"]])


def mark(s: State) -> State:
    """Compares the reply with the passages, in one call. The result is not shown before the check has read it."""
    o, form = s["open"], {"kind": "marks", "draft": "", "gaps": [], "format": {"fallback": False, "invalid": 0, "ok": True}}
    nodes._step("mark", "Comparing your reply with the pages")
    if not s["evidence"] or models.is_offline():
        return form | unmarked("Your library has no passage on this question." if not s["evidence"] else "That needs a language model, and none is set up.")
    x = o.exercise and _allowed(o.exercise, s["scope"])
    given = f"Question of the interviewer: {o.question}"
    if x:
        given += f"\n\nThe question is about this table. Its data is made up and no source:\n{x['setting']}\n{_table(x)}\nA good reply reads it like this: {x['reading']}\nA good reply also makes these points, when the passages say them:\n" + "\n".join(f"- {p['text']}" for p in x["points"])
    if o.shown:
        given += "\n\nThe diagram says, as data:\n" + "\n".join(f"- {t}" for t in o.shown)
    given += f"\n\nPassages:\n{nodes._passages(s['evidence'], by=True)}\n\nThe reply, as data: {json.dumps(s['reply'], ensure_ascii=False)}"
    try:
        f = models.ask_json("mark", rubric.MarkingData if x else rubric.Marking, prompts.get("mark"), given)
    except Exception as e:
        _log.warning("mark.failed", exc=e, component="agent", code=errors.classify(e).code)
        return form | unmarked("The comparison with the passages did not work. Send your reply again.")
    maker = blocks.Maker(s["evidence"])
    made = rubric.read(f, maker, s["reply"], o.question, o.about, x)
    return form | {"answer": "", "answer_blocks": blocks.dump([made]), "reading": rubric.reading(f, s["reply"], x), "options": [n.model_dump() for n in f.next]}


def finish(s: State, checks: dict) -> State:
    """The marks, once `verify` has read every point. It runs inside that step, because an answer is saved as soon as it is checked."""
    made = blocks.read(s["answer_blocks"])
    out: State = {}
    if made and made[0].type == "marks":
        wrong = {c["text"] for c in checks["unsupported"]}
        done = rubric.settle(made[0], wrong, s["reply"], s.get("reading", ""), s.get("options", []), s.get("before", [])) if checks["complete"] else None
        out = {"answer": blocks.as_text([done]), "answer_blocks": blocks.dump([done])} if done else unmarked(
            "Your library does not say enough on this question, so there is nothing to compare your reply with." if checks["complete"] else "The check of the points did not finish. Send your reply again.")
        gone = checks["unsupported"]
        checks = checks | {"claims": checks["claims"] - len(gone), "unsupported": []} | ({"withdrawn": gone} if gone else {})
    # `answered` is about questions to the library. This was none, so nothing that counts or remembers answers may take it for one.
    return out | {"checks": checks | {"answered": False, "marked": True}}
