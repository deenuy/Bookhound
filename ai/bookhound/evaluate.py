"""The second pipeline: two models read finished answers, later, when nobody waits for one.

    load -> check_by_code -> run_analyst -> compare
                          -> run_judge   ->

The analyst says where an answer went wrong first, and the judge whether it is right. The judge is another model than the writer. Each is a graph
of its own with an input of its own, so neither can read what the other said. A person decides, and is asked about the answers that `compare` picks.

The queue is a question to Postgres: which finished answers have no evaluation of this version? So Ask knows nothing of this file.
Off until JUDGE_MODEL is set. docs/EVALUATION-PIPELINE-DESIGN.md has the reasons.
"""
import hashlib
import time
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from . import db, errors, lifecycle, log, outbox, prompts, tracing
from .agent.nodes import NOT_FOUND
from .config import settings
from .ingestion.ingest import make_room
from .llm import models

RULES = "2"          # a new number when check_by_code or compare changes, so that older answers are read again
TRIES = 3
DAYS = 30            # older answers are left alone
SHARED = ("acceptable", "right_author")  # what both are asked, in the same words. Without it they could not disagree
Mark = Literal["pass", "fail", "unclear"]
_log = log.get()


class Analysis(BaseModel):
    acceptable: Mark
    right_author: Mark
    step: Literal["none", "library", "plan", "act", "reflect", "write", "verify"] = Field(description="The first step that went wrong, or none")
    failure: Literal["none", "wrong_author", "wrong_search", "missing_evidence", "missing_part", "unsupported_statement", "needless_refusal", "other"]
    why: str = Field(description="One or two short sentences")


class Judgement(BaseModel):
    acceptable: Mark
    right_author: Mark
    supported: Mark
    every_part: Mark
    refusal_justified: Mark
    why: str = Field(description="One or two short sentences")


class Case(TypedDict, total=False):
    """What an evaluator may see. The result of the last check and the reader's thumb are not in it, because either would lead it."""
    question: str
    answer: str
    passages: list[dict]
    refused: bool
    steps: list[dict]  # for the analyst alone
    result: dict


class Evaluation(TypedDict, total=False):
    run: str
    case: Case
    facts: dict
    thumb: int | None
    share: bool
    skip: bool
    analyst: dict | None
    judge: dict | None


class Yielded(tracing.Expected):
    """A question came, or the program is stopping. The answer goes back to the queue and the try is not counted."""


def on() -> bool:
    return bool(settings().judge_model) and not models.is_offline()


def versions() -> dict[str, str]:
    """Prompt and model together. When either changes it is another evaluator, and its verdicts are not mixed with the old ones."""
    s = settings()
    v = {"analyst": f"{prompts.label('analyse')} {s.chat_model}", "judge": f"{prompts.label('judge')} {s.judge_model}"}
    return v | {"code": f"{RULES} {hashlib.sha256(repr(sorted(v.items())).encode()).hexdigest()[:12]}"}


# --- the queue


def claim() -> str | None:
    """Takes one answer under a lease: the random share, and those with a reason, such as a thumb down, a refusal or a statement without support. The others
    cost two calls to a model and teach little. A thumb down goes first, then refusals, then the newest. An answer whose worker died is taken again."""
    v = versions()["code"]
    db.rows("""UPDATE evaluations SET status='failed', lease_until=NULL WHERE evaluator='code' AND version=%s AND status='running' AND tries >= %s
               AND (lease_until IS NULL OR lease_until < now())""", (v, TRIES))
    r = db.one(f"""INSERT INTO evaluations (run_id, evaluator, version, status, lease_until)
                   SELECT r.id, 'code', %(v)s, 'running', now() + interval '15 minutes' FROM agent_runs r LEFT JOIN evaluations e ON e.run_id=r.id AND e.evaluator='code' AND e.version=%(v)s
                   WHERE r.answer IS NOT NULL AND r.checks->>'asked_back' IS NULL AND r.checks->>'outside' IS NULL AND r.made_with->>'persona' IS DISTINCT FROM 'interviewer' AND r.user_id <> 'eval' AND r.created_at > now() - interval '{DAYS} days'
                     AND (e.run_id IS NOT NULL OR in_random_share(r.id) OR r.feedback = -1 OR NOT coalesce((r.checks->>'answered')::boolean, true) OR coalesce(jsonb_array_length(r.checks->'unsupported'), 0) > 0)
                     AND (e.run_id IS NULL OR (e.status='running' AND e.tries < {TRIES} AND (e.lease_until IS NULL OR e.lease_until < now())))
                   ORDER BY r.feedback = -1 DESC NULLS LAST, (r.checks->>'answered')::boolean, r.created_at DESC LIMIT 1 FOR UPDATE OF r SKIP LOCKED
                   ON CONFLICT (run_id, evaluator, version) DO UPDATE SET tries = evaluations.tries + 1, lease_until = excluded.lease_until
                   WHERE evaluations.status='running' AND (evaluations.lease_until IS NULL OR evaluations.lease_until < now())
                   RETURNING run_id::text AS run""", {"v": v})
    return r["run"] if r else None


def _release(run: str) -> None:
    db.rows("UPDATE evaluations SET lease_until=NULL, tries=greatest(tries - 1, 0) WHERE run_id=%s AND evaluator='code' AND version=%s AND status='running'", (run, versions()["code"]))


def _store(run: str, name: str, model: str, status: str, verdicts: dict | None = None, started: float | None = None, **more) -> None:
    db.rows("""INSERT INTO evaluations (run_id, evaluator, version, model, status, verdicts, step, failure, why, latency_ms) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (run_id, evaluator, version) DO UPDATE SET status=excluded.status, verdicts=excluded.verdicts, step=excluded.step, failure=excluded.failure, why=excluded.why,
                 latency_ms=excluded.latency_ms, tries=evaluations.tries + 1""",
            (run, name, versions()[name], model, status, Jsonb(verdicts or {}), more.get("step"), more.get("failure"), more.get("why", "")[:1000], int((time.monotonic() - started) * 1000) if started else None))


# --- the steps

def load(s: Evaluation) -> Evaluation:
    """From Postgres and not from Langfuse, where the text is withheld. Left out when a passage comes from a book that no model, or not this reader, may see now."""
    r = db.one("SELECT user_id, question, answer, answer_blocks, sources, steps, checks, feedback, in_random_share(id) AS share FROM agent_runs WHERE id=%s", (s["run"],))
    ids = list({p["document_id"] for p in r["sources"]} | {b["document_id"] for x in r["answer_blocks"] or [] if x["type"] == "book_list" for b in x["items"]})  # a listed book may have no passage
    open_ = {d["id"]: d["authors"] for d in db.rows("""SELECT d.id, d.authors FROM documents d JOIN collections c ON c.name=d.collection
                                                        WHERE d.id = ANY(%s) AND c.ai_enabled AND (c.members='{}' OR %s = ANY(c.members))""", (ids, r["user_id"]))}
    if set(ids) - set(open_):
        return {"skip": True}
    # The answer keeps the first 1,200 characters of a passage, and the writer saw more. A verdict on less than it saw would be unfair.
    whole = lambda p: next((c["text"] for c in db.rows("SELECT text FROM chunks WHERE document_id=%s AND page_no=%s AND left(text, 1200)=%s LIMIT 1", (p["document_id"], p["page"], p["text"]))), p["text"])  # noqa: E731
    passages = [{"n": p["n"], "title": p["title"], "page": p["page"], "authors": open_[p["document_id"]] or [], "text": whole(p)[:2400]} for p in r["sources"]]
    return {"skip": False, "thumb": r["feedback"], "share": r["share"], "facts": r["checks"],
            "case": {"question": r["question"], "answer": r["answer"], "passages": passages, "refused": r["answer"].startswith(NOT_FOUND), "steps": r["steps"]}}


def check_by_code(s: Evaluation) -> Evaluation:
    """What needs no opinion: does every statement cite a passage that exists, and is every person who is named in a cited book?"""
    reasons = [c.get("reason", "") for c in s["facts"].get("unsupported", [])]
    return {"facts": {"cited": "fail" if any(r in ("has no citation", "cites a passage that does not exist") for r in reasons) else "pass",
                      "right_author": "fail" if any(r.startswith("the cited passage is not by") for r in reasons) else "pass",
                      **({"format": "pass" if form else "fail"} if (form := s["facts"].get("measured", {}).get("format_compliance")) is not None else {})}}


def _text(c: Case) -> str:
    listing = "\n\n".join(f"[{p['n']}] {p['title']}, page {p['page']}, by {', '.join(p['authors']) or 'an unknown author'}\n{p['text']}" for p in c["passages"])
    return f"Question: {c['question']}\n\nPassages:\n{listing or 'None were found.'}\n\nAnswer:\n{c['answer']}"


def analyse(c: Case) -> Case:
    steps = "\n".join(" ".join(filter(None, (f"{x['name']}: {x['text']}", x.get("tool"), x.get("query") and f"“{x['query']}”", f"{x['found']} new passages" if "found" in x else ""))) for x in c["steps"])
    a = models.ask_json("analyse", Analysis, prompts.get("analyse"), f"Steps taken:\n{steps}\n\n{_text(c)}")
    fine = a.acceptable == "pass" or a.step == "none"  # an accepted answer has no first mistake
    return {"result": {"verdicts": {k: getattr(a, k) for k in SHARED}, "step": None if fine else a.step, "failure": None if fine or a.failure == "none" else a.failure, "why": a.why}}


def judge(c: Case) -> Case:
    j = models.ask_json("judge", Judgement, prompts.get("judge"), _text(c), model=settings().judge_model)
    asked = (*SHARED, "refusal_justified") if c["refused"] else (*SHARED, "supported", "every_part")
    return {"result": {"verdicts": {k: getattr(j, k) for k in asked}, "why": j.why}}


def _alone(node):
    g = StateGraph(Case)
    g.add_node(node.__name__, tracing.step(node))
    g.add_edge(START, node.__name__)
    g.add_edge(node.__name__, END)
    return g.compile()


ANALYST, JUDGE = _alone(analyse), _alone(judge)


def _run(s: Evaluation, name: str, graph, case: Case, model: str) -> dict | None:
    """One evaluator. What it said before is kept, a failure of the model is stored as a failure, and the other evaluator goes on."""
    if r := db.one("SELECT verdicts, step, failure FROM evaluations WHERE run_id=%s AND evaluator=%s AND version=%s AND status='done'", (s["run"], name, versions()[name])):
        return r
    if lifecycle.stopping() or make_room():
        raise Yielded
    started = time.monotonic()
    try:
        r = graph.invoke(case)["result"]
    except Exception as e:
        _log.warning("evaluation.failed", error=type(e).__name__, evaluator=name, code=errors.classify(e).code)  # without the message: it can quote the model's reply
        _store(s["run"], name, model, "failed", started=started)
        return None
    _store(s["run"], name, model, "done", started=started, **r)
    return r


def run_analyst(s: Evaluation) -> Evaluation:
    return {"analyst": _run(s, "analyst", ANALYST, s["case"], settings().chat_model)}


def run_judge(s: Evaluation) -> Evaluation:
    return {"judge": _run(s, "judge", JUDGE, {k: v for k, v in s["case"].items() if k != "steps"}, settings().judge_model)}


def reason_to_ask(share: bool, thumb: int | None, facts: dict, analyst: dict | None, judge_: dict | None) -> str | None:
    """Why a person should read this answer, or None. The random share comes first, so that it stays a fair sample of all answers."""
    if share:
        return "random"
    if thumb == -1:
        return "thumb"
    said = [x["verdicts"] for x in (analyst, judge_) if x]
    if facts["right_author"] == "fail" or any(v["right_author"] == "fail" for v in said):
        return "author"
    if len(said) == 2 and any(said[0][k] != said[1][k] for k in SHARED):
        return "disagreement"
    return "unclear" if any("unclear" in v.values() for v in said) else None


def compare(s: Evaluation) -> Evaluation:
    """Waits for both and runs once. An evaluator that failed is tried again later, and until then the answer is not finished."""
    run, a, j, v = s["run"], s.get("analyst"), s.get("judge"), versions()["code"]
    if a is None or j is None:
        left = db.one("""UPDATE evaluations SET lease_until = now() + interval '10 minutes' WHERE run_id=%s AND evaluator='code' AND version=%s AND tries < %s RETURNING 1 AS x""", (run, v, TRIES))
        if left:
            return {}
    if a or j:
        outbox.put(run, scores(a, j))
    db.rows("UPDATE evaluations SET status='done', verdicts=%s, chosen=%s, lease_until=NULL WHERE run_id=%s AND evaluator='code' AND version=%s",
            (Jsonb(s["facts"]), reason_to_ask(s["share"], s["thumb"], s["facts"], a, j), run, v))
    return {}


def scores(analyst: dict | None, judge_: dict | None) -> dict[str, bool | str]:
    """The verdicts for Langfuse, by the names in measures.SCORES. "Unclear" is no score, and nothing is said about a step after the first mistake."""
    out: dict[str, bool | str] = {}
    yes = {"pass": True, "fail": False}
    if judge_:
        named = {"correctness": "acceptable", "completeness": "every_part", "faithfulness": "supported"}
        out |= {name: yes[v] for name, k in named.items() if (v := judge_["verdicts"].get(k)) in yes}
    if analyst and analyst["verdicts"]["acceptable"] in yes:
        out |= {"intent_correct": analyst["step"] != "plan", "analyst: failed first": analyst["step"] or "nothing"}
        if analyst["step"] not in ("library", "plan"):
            out["tool_correct"] = analyst["step"] != "act"
    return out


def after_load(s: Evaluation) -> str:
    return END if s["skip"] else "check_by_code"


def build():
    g = StateGraph(Evaluation)
    for node in (load, check_by_code, run_analyst, run_judge, compare):
        g.add_node(node.__name__, tracing.step(node))
    g.add_edge(START, "load")
    g.add_conditional_edges("load", after_load, ["check_by_code", END])
    g.add_edge("check_by_code", "run_analyst")
    g.add_edge("check_by_code", "run_judge")
    g.add_edge(["run_analyst", "run_judge"], "compare")
    g.add_edge("compare", END)
    return g.compile()


GRAPH = build()
_loaded = False  # whether the judge's model may be in memory


def next_one() -> bool:
    """Evaluates one answer. False when there is nothing to do, or no room for it now. Called by the worker when no book waits."""
    global _loaded
    if not on() or make_room():
        rest()
        return False
    if (run := claim()) is None:
        rest()
        return False
    _loaded = True
    try:
        with tracing.trace("evaluate", "evaluator", metadata={"answer": run}):  # its own trace. The name keeps it out of the figures for readers
            state = GRAPH.invoke({"run": run}, {"max_concurrency": 1})  # one model at a time, because two do not fit in memory beside the rest
        if state["skip"]:
            db.rows("UPDATE evaluations SET status='skipped', lease_until=NULL WHERE run_id=%s AND evaluator='code' AND version=%s", (run, versions()["code"]))
    except Yielded:
        _release(run)
        rest()
        return False
    return True


def rest() -> None:
    """Takes the judge's model out of memory, so that the next question finds room."""
    global _loaded
    if _loaded and settings().judge_model != settings().chat_model:
        models.unload(settings().judge_model)
    _loaded = False
