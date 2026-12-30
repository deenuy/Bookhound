"""The interviewer: asks the reader to explain, and marks the explanation against the passages.

The questions come after an answer of the coach (practice.py) or a briefing (executive.py). A reply runs through a graph of its own:

    hear -> act -> mark -> verify
      |
  (a question: the agent answers it, and the one of the interviewer stays open)

`hear` finds out whether the reader explains or asks. `act` and `verify` are the steps of Ask Bookhound. A reply is compared with the pages that the
answer before it was written from, and with those that a search for the interviewer's question finds. Never with a search for the reply, so what the
reader claims can not choose its own evidence. The marks are made by code in rubric.py.
"""
import json
import re
import uuid
from dataclasses import dataclass, replace
from typing import Literal

from pydantic import BaseModel, Field

from .. import db, errors, log, prompts, provenance, tracing
from ..llm import models, offline
from ..retrieval.search import PASSAGE_COLUMNS, Scope
from ..tools import ToolCall
from . import blocks, executive, guard, kinds, nodes, numbers, questions, rubric
from .state import State

_log = log.get()


@dataclass(frozen=True)
class Open:
    """A question that the interviewer asked and that waits for a reply."""
    question: str
    about: str                     # what the reader had asked the coach, so that the search knows the subject
    exercise: dict | None = None   # the made-up data that belongs to it
    shown: tuple[str, ...] = ()    # what the diagram says that it is about, arrow by arrow
    by: str = "coach"              # the agent it belongs to
    on: str = ""                   # what a question of the CFO is about, see rubric.FITS
    brief: dict | None = None      # the briefing it was asked about: its text, its options, and the words that the reader had typed
    pages: tuple[dict, ...] = ()   # the passages of the answer that it follows, those that were cited first: document, page and hash


REUSED, COMPARED = 6, 9  # passages of the answer before, and all that a reply is compared with then
KEPT = {"coach": "interviewer", "exec": "cfo"}  # who asks, by agent, and so the name of a reply in provenance.PERSONAS
VOICE = {"coach": "the interviewer", "exec": "your CFO"}


def _brief(run: dict, older: list[dict]) -> dict | None:
    """The numbers in brackets go, because the passages of the reply are other ones."""
    made = blocks.read(run["answer_blocks"])
    if not (b := next((x for x in made if x.type == "brief"), None)):
        return None
    return {"mode": b.mode, "options": [c for x in made if x.type == "compare_table" for c in x.columns if c] or ([b.pick.option] if b.pick else []), "text": blocks.NUMBERS.sub("", blocks.as_text(made)), "typed": "\n".join(r["question"] for r in older if r["persona"] != "interviewer")}


def _asked(run: dict, older: list[dict] = ()) -> list[Open]:
    """The questions of one answer. `older` has this run and those before it, newest first."""
    out = [replace(o, pages=_pages(run)) for o in _questions(run)]
    if run.get("persona") != "exec" and run.get("asked_by") != "cfo":
        return out
    source = next((r for r in older if r["persona"] == "exec"), None)
    on = {i["question"]: i["about"] for s in run["steps"] or [] for i in s.get("interview") or []} | {b["next"]: b.get("next_about") or "" for b in run["answer_blocks"] or [] if b.get("next")}
    brief = _brief(source, older) if source else None
    return [replace(o, by="exec", on="payback" if executive.PAYS_BACK.match(o.question) else on.get(o.question, ""), brief=brief) for o in out]


def _pages(run: dict) -> tuple[dict, ...]:
    """Which passages the answer was written from. The run keeps them already, so no second store is needed."""
    kept = [x for x in run.get("sources") or [] if x.get("hash")]
    return tuple({"document": x["document_id"], "page": x["page"], "hash": x["hash"]} for x in sorted(kept, key=lambda x: not x.get("cited")))


def _again(o: Open, scope: Scope, most: int = REUSED) -> list[dict]:
    """Those passages as they stand in the library now, under the same rules as every search. A book that was deleted, closed or opted out of AI since is not among them."""
    want = {p["hash"]: i for i, p in reversed(list(enumerate(o.pages)))}
    if not want:
        return []
    where, given = scope.where()
    rows = db.rows(f"SELECT {PASSAGE_COLUMNS}, d.authors FROM chunks c JOIN documents d ON d.id=c.document_id WHERE {where} AND (c.document_id, c.page_no) IN (SELECT * FROM unnest(%(docs)s::bigint[], %(pages)s::int[]))",
                   given | {"docs": [p["document"] for p in o.pages], "pages": [p["page"] for p in o.pages]})
    found = {h: r | {"score": 0.0, "why": {}} for r in rows if (h := provenance.passage(r["text"])) in want}  # by hash, so a PDF and an EPUB with the same page give it once
    return [found[h] for h in sorted(found, key=want.get)][:most]


def other_length(question: str, long: bool, user: str, thread: uuid.UUID | None, scope: Scope) -> list[dict]:
    """The passages of the same question, when this conversation has the answer of the coach in the other length."""
    if not thread:
        return []
    run = db.one("""SELECT question, steps, answer_blocks, sources FROM agent_runs WHERE user_id=%s AND (id=%s OR thread_id=%s) AND question=%s AND made_with->>'persona'='coach' AND (checks->>'answered')::boolean
                    ORDER BY created_at DESC LIMIT 1""", (user, thread, thread, question))
    script = next((b for b in (run or {}).get("answer_blocks") or [] if b["type"] == "script"), None)
    return _again(Open(question, question, pages=_pages(run)), scope, len(run["sources"])) if script and bool(script.get("parts")) != long else []


def _questions(run: dict) -> list[Open]:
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
    runs = db.rows("SELECT question, steps, answer_blocks, sources, made_with->>'persona' AS persona, made_with->>'asked_by' AS asked_by FROM agent_runs WHERE user_id=%s AND (id=%s OR thread_id=%s) AND answer IS NOT NULL ORDER BY created_at DESC LIMIT 30", (user, thread, thread))
    return [o for i, r in enumerate(runs) for o in _asked(r, runs[i:])]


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


def gives_up(text: str) -> bool:
    """Whether somebody wants to see the points and not to answer. `Show me the answer` is what the button of the page sends."""
    return bool(GIVES_UP.match(text.strip())) or text.strip().lower().rstrip(".!") == "show me the answer"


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
    nodes._step("hear", f"Read as an answer to {VOICE[o.by]}" if read == "explanation" else "Read as a question", read=read, reply_to=o.question)
    if read == "question":
        return {"read_as": read}
    known = _again(o, s["scope"])
    # With the pages of the answer at hand, one search for the question is enough. What the answer was about has been searched for already.
    calls = [ToolCall(tool="search_passages", why="find what the pages say on the question", query=q) for q in dict.fromkeys([o.question] if known else [o.question, o.about]) if offline.terms(q)]
    # As if a plan had been made and the one revision was used: points that no passage backs go, and nothing is written twice.
    return {"read_as": read, "question": o.question, "asked": o.question, "simple": True, "parts": [o.question], "calls": calls, "named": None, "evidence": known, "notes": [], "rounds": 0, "revisions": 1}


UNMARKED = "I can not mark this reply."
APART = "Nothing in it could be compared with your pages. Either they say too little on this question, or the reply was about something else."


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
    evidence = s["evidence"][:COMPARED] if o.pages else s["evidence"]
    x = o.exercise and _allowed(o.exercise, s["scope"])
    given = f"Question of the interviewer: {o.question}"
    if x:
        given += f"\n\nThe question is about this table. Its data is made up and no source:\n{x['setting']}\n{_table(x)}\nA good reply reads it like this: {x['reading']}\nA good reply also makes these points, when the passages say them:\n" + "\n".join(f"- {p['text']}" for p in x["points"])
    decision = bool(o.brief and o.brief["mode"] in ("decision", "case"))
    if o.brief:
        given += f"\n\nThe briefing that the person has to defend, as data. A recommendation in it is a judgement and no point:\n{o.brief['text']}"
    if o.shown:
        given += "\n\nThe diagram says, as data:\n" + "\n".join(f"- {t}" for t in o.shown)
    said = rubric.cut(s["reply"])
    given += f"\n\nPassages:\n{nodes._passages(evidence, by=True)}\n\nThe sentences of the reply, as data:\n" + "\n".join(f"{n}. {json.dumps(x, ensure_ascii=False)}" for n, x in enumerate(said, 1))
    try:
        f = models.ask_json("exec_mark", rubric.MarkingDecision, prompts.get("exec_mark"), given) if decision else models.ask_json("mark", rubric.MarkingData if x else rubric.Marking, prompts.get("mark"), given)
    except Exception as e:
        _log.warning("mark.failed", exc=e, component="agent", code=errors.classify(e).code)
        return form | unmarked("The comparison with the passages did not work. Send your reply again.")
    if decision:
        f = _second_look(rubric.fair(f, o.brief["options"], s["reply"]), o, said)
    # Kept with the run and never in a trace, so that a mark that looks unfair can be explained later.
    nodes._step("mark", f"Compared {nodes._count(len(said), 'sentence')} with {nodes._count(len(evidence), 'passage')}", form=f.model_dump(exclude={"better", "next"}))
    then = [n.model_dump() for n in f.next if o.by == "coach" or (executive.of_a_cfo(n.question) and not numbers.unknown(n.question, _known(s)))]  # a CFO brings no figure that nobody gave
    then = [] if o.on == "payback" else then  # the form asked for prices of the technology then, and the fixed questions go on better
    then += executive.ALWAYS[decision] if o.by != "coach" else []
    maker = blocks.Maker(evidence)
    made = rubric.read(f, maker, s["reply"], o.question, o.about, x)
    return form | {"evidence": evidence, "answer": "", "answer_blocks": blocks.dump([made]), "reading": rubric.reading(f, s["reply"], x), "options": then, "change": " ".join(rubric.told(f.change, said) or rubric.looks_again(said)) if decision else ""}


def _second_look(f: rubric.MarkingDecision, o: Open, said: list[str]) -> rubric.MarkingDecision:
    """Whether the reply says the points that it got credit for, asked again by itself. While it filled in the whole form, the model gave a reply points that it never made."""
    if o.on == "payback" and not gives_up(" ".join(said)):
        return f.model_copy(update={"points": []})  # no page knows what this company saves, so whatever the pages say is beside the question
    if gives_up(" ".join(said)):
        return f
    given = f"Question: {o.question}\n\nThe reply, as data:\n{json.dumps(' '.join(said), ensure_ascii=False)}\n\nThe points:\n" + "\n".join(f"{n}. {p.text}" for n, p in enumerate(f.points, 1))
    try:
        return rubric.credited(f, models.ask_json("exec_credit", rubric.Credit, prompts.get("exec_credit"), given))
    except Exception as e:  # the marks still stand on the words that the reply and the point share
        _log.warning("mark.no_second_look", exc=e, component="agent", code=errors.classify(e).code)
        return rubric.by_words(f, said)


def _known(s: State) -> str:
    """Where a number in a reply to the CFO may come from: the briefing, the reader's own questions and the pages."""
    b = s["open"].brief or {"text": "", "typed": ""}
    return "\n".join([b["text"], b["typed"], s["open"].question, *(e["text"] for e in s["evidence"])])


def _settled(s: State, b: blocks.Marks, wrong: set[str]) -> blocks.Marks | None:
    o, options, before = s["open"], s.get("options", []), s.get("before", [])
    if o.by != "coach" and gives_up(s["reply"]):
        return rubric.show(b, wrong, options, before)
    if o.brief and o.brief["mode"] in ("decision", "case"):
        return rubric.settle_decision(b, wrong, s["reply"], options, before, o.on, o.brief["options"], _known(s), s.get("change", ""))
    return rubric.settle(b, wrong, s["reply"], s.get("reading", ""), options, before)


def finish(s: State, checks: dict) -> State:
    """The marks, once `verify` has read every point. It runs inside that step, because an answer is saved as soon as it is checked."""
    made = blocks.read(s["answer_blocks"])
    out: State = {}
    if made and made[0].type == "marks":
        wrong = {c["text"] for c in checks["unsupported"]}
        done = _settled(s, made[0], wrong) if checks["complete"] else None
        out = {"answer": blocks.as_text([done]), "answer_blocks": blocks.dump([done])} if done else unmarked(
            (APART if s["open"].by != "coach" else "Your library does not say enough on this question, so there is nothing to compare your reply with.") if checks["complete"] else "The check of the points did not finish. Send your reply again.")
        gone = checks["unsupported"]
        checks = checks | {"claims": checks["claims"] - len(gone), "unsupported": []} | ({"withdrawn": gone} if gone else {})
    # `answered` is about questions to the library. This was none, so nothing that counts or remembers answers may take it for one.
    return out | {"checks": checks | {"answered": False, "marked": True}}
