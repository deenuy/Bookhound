"""The research agent, as a LangGraph state machine.

    guard -> author -> plan -> act -> reflect -> write -> verify -> (saved and shown) -> suggest
      |        |                ^________|         ^________|
  (turned    (asks back)   (at most 2 extra rounds)  (at most 1 revision)
   away)

`guard` turns away what no book can answer, before anything is searched (guard.py).
`author` compares names with the catalogue, without a model. When several people fit, the run ends with a question to the reader.
A greeting ends there too. `write` fills in a form that fits the kind of question (kinds.py), and code makes typed blocks from it (blocks.py).

The answer is saved as soon as it is checked. Follow-up questions come after that, so a reader who leaves, or a model that fails, costs
only the suggestions.

The four patterns from Andrew Ng's agentic AI course map to nodes: planning (plan), tool use (act),
reflection (reflect, verify) and specialised roles (planner, researcher, writer, checker each have their own prompt).
The path is fixed and only the content of each step is up to the model. That keeps cost bounded and lets
every node be evaluated alone.

The interview coach (coach.py) is the same graph with two more steps: `brief` before `write`, and `shorten` after it.

The executive advisor (executive.py) is it once more: `aim` before `plan`, `frame` before `write`, the same `shorten` after it, and `board` at the end.

After its answer comes a question to practise (practice.py), and a reply to that runs through `interview` (interviewer.py).

Inside reflect and verify, a small decision model answers the yes/no questions it is sure about. The LLM handles the rest.
"""
import time
import uuid
from collections.abc import Callable

from langgraph.graph import END, START, StateGraph
from psycopg.types.json import Jsonb

from .. import db, log, measures, provenance, record, tracing
from ..config import settings
from ..llm import models
from ..retrieval.search import Scope
from . import blocks, coach, executive, interviewer, nodes, personal, practice, warmth
from .nodes import sources_of
from .state import State

MAX_ROUNDS = 2      # extra research rounds after the first
MAX_REVISIONS = 1
MAX_SECONDS = 180
_log = log.get()


def _late(s: State) -> bool:
    return time.monotonic() - s["started"] > MAX_SECONDS


def after_guard(s: State) -> str:
    return END if s.get("outside") else "author"


def after_author(s: State) -> str:
    return END if s.get("checks") else "plan"  # a question back to the reader, or a greeting, is finished


def _rounds_left(s: State) -> bool:
    return s["rounds"] <= s.get("most_rounds", MAX_ROUNDS)


def after_act(s: State) -> str:
    enough = s["simple"] and s["evidence"]
    return "write" if enough or not _rounds_left(s) or _late(s) else "reflect"


def after_reflect(s: State) -> str:
    return "act" if s["calls"] and _rounds_left(s) and not _late(s) else "write"


def after_verify(s: State) -> str:
    """Asked twice for each check, by the graph and by `ask`, so it reads the time of the check and never the clock."""
    c, late = s["checks"], s["checked"] - s["started"] > MAX_SECONDS
    if c["unsupported"] and s["revisions"] <= MAX_REVISIONS and not models.is_offline() and not late:
        return "write"
    # Late or not, the answer is on the screen by now, so the suggestions keep nobody waiting.
    return "suggest" if s.get("follow_ups") and c["answered"] and not models.is_offline() else END


def build(before: tuple[Callable, ...] = (), after: tuple[Callable, ...] = (), last: Callable = nodes.suggest, ahead: tuple[Callable, ...] = ()):
    """Ask Bookhound, or a persona of it: with steps ahead of the planner, before and after the writer, and with something else than suggestions at the end.
    Search, writer and check are always the same ones. The words that the `after_` functions return are the ways, and here each gets its step."""
    writing, planning = [*before, nodes.write, *after], [*ahead, nodes.plan]
    g = StateGraph(State)
    for node in (nodes.guard, nodes.author, *planning, nodes.act, nodes.reflect, *writing, nodes.verify, last):
        g.add_node(node.__name__, tracing.step(node))
    first = writing[0].__name__
    g.add_edge(START, "guard")
    g.add_conditional_edges("guard", after_guard, ["author", END])
    g.add_conditional_edges("author", after_author, {"plan": planning[0].__name__, END: END})
    for one, two in zip(planning, planning[1:]):
        g.add_edge(one.__name__, two.__name__)
    g.add_edge("plan", "act")
    g.add_conditional_edges("act", after_act, {"reflect": "reflect", "write": first})
    g.add_conditional_edges("reflect", after_reflect, {"act": "act", "write": first})
    for one, two in zip(writing, [*writing[1:], nodes.verify]):
        g.add_edge(one.__name__, two.__name__)
    g.add_conditional_edges("verify", after_verify, {"write": "write", "suggest": last.__name__, END: END})
    g.add_edge(last.__name__, END)
    return g.compile()


GRAPH = build()
COACH = build(ahead=(coach.focus,), before=(coach.brief,), after=(coach.illustrate, coach.draw, coach.shorten), last=practice.exercise)
EXECUTIVE = build(ahead=(executive.aim,), before=(executive.frame,), after=(coach.shorten,), last=executive.board)
GRAPHS = {"coach": COACH, "exec": EXECUTIVE}  # by the id in personal.AGENTS


def after_hear(s: State) -> str:
    return "act" if s["read_as"] == "explanation" else END


def interview():
    """A reply to the interviewer: one way through, with the search and the check of Ask Bookhound. A question leaves at once, and the coach answers it."""
    g = StateGraph(State)
    for node in (interviewer.hear, nodes.act, interviewer.mark, nodes.verify):
        g.add_node(node.__name__, tracing.step(node))
    g.add_edge(START, "hear")
    g.add_conditional_edges("hear", after_hear, ["act", END])
    g.add_edge("act", "mark")
    g.add_edge("mark", "verify")
    g.add_edge("verify", END)
    return g.compile()


INTERVIEW = interview()


def own_story():
    """A question on the reader's own experience: one step, without a search and without a model."""
    g = StateGraph(State)
    g.add_node("own", tracing.step(coach.own))
    g.add_edge(START, "own")
    g.add_edge("own", END)
    return g.compile()


OWN = own_story()


def _run(rid: str, given: State, persona: str, reply: State | None, keep: bool):
    """The events of the graph that fits. A reply that turns out to be a question goes on to the agent that was asked, as the same answer."""
    how = {"stream_mode": ["custom", "values", "updates"], "config": {"recursion_limit": 20}}
    if reply:
        state = {}
        for kind, data in INTERVIEW.stream(given | reply, **how):
            state = data if kind == "values" else state
            yield kind, data
        if state.get("read_as") == "explanation":
            return
        if keep:  # from here on it is an answer like any other
            db.rows("UPDATE agent_runs SET made_with=%s WHERE id=%s", (Jsonb(_made_with(persona, given["personal"].mark)), rid))
    yield from (OWN if persona == "coach" and coach.PERSONAL.search(given["question"].strip()) else GRAPHS[persona] if persona else GRAPH).stream(given, **how)


def ask(question: str, scope: Scope, page: int | None = None, history: list[dict] = (), emit: Callable[[dict], None] = lambda _: None,
        thread_id: uuid.UUID | None = None, follow_ups: bool = False, notes: personal.Notes = personal.Notes(), keep: bool = True,
        warm: warmth.Warmth = warmth.OFF, persona: str = "", long: bool = False,
        reply_to: str = "", read_as: str = "", practised: interviewer.Open | None = None) -> dict:
    """Runs the graph, streams progress through `emit`, stores the run and returns it. Without `keep` it is a trial: only its cost is counted.
    `persona` is "" or the id of an agent, and `long` asks the coach for two minutes.
    `reply_to` is the question of the interviewer that is open. `read_as` is what the reader says the text is, a question or an explanation, when it was read the wrong way.
    `practised` is a question that comes back on another day, and takes the place of `reply_to`."""
    rid = str(uuid.uuid4())
    tracing.run_id.set(rid)
    scope.for_ai = True  # the agent never sees a collection that opted out
    start, steps, state, result = time.monotonic(), [], {}, None
    asked = interviewer.past(scope.user, thread_id) if persona or reply_to else []
    waits = practised or (interviewer.find(reply_to, asked) if reply_to else None)
    reply = {"open": waits, "reply": question, "read_as": read_as} if waits else None
    persona = persona or (waits.by if waits else "")
    replied = interviewer.KEPT[waits.by] if waits else ""  # the name under which a reply is kept
    if keep:
        _begin(rid, question, scope, thread_id, notes.mark, replied or persona)
    # The friendly lines go out with the events and are no part of what is saved, checked or returned.
    # Marks are no answer and get none. A question does, also while the interviewer waits: at once when its words show that it is one.
    asks = not reply or (read_as or interviewer.by_rule(question, waits.exercise)) == "question"
    lines = warmth.wrap(question, scope, warm, rid, keep, persona) if asks else None
    opening = lines and lines.opening()
    emit({"type": "started", "id": rid} | ({"opening": opening} if opening else {}))
    given = {"question": question, "scope": scope, "page": page, "history": list(history), "started": start, "follow_ups": follow_ups, "personal": notes, "earlier": _earlier(rid, scope, thread_id), "long": long, "before": [o.question for o in ([practised] if practised else asked)]} | ({"door": executive.DOOR} if persona == "exec" else {})
    if persona == "coach" and not reply and (known := interviewer.other_length(question, long, scope.user, thread_id, scope)):
        given["known"] = known
    with record.turn(rid, scope.user, keep), tracing.withheld(bool(reply)), tracing.trace("ask_bookhound" if keep else "try_preferences", "agent", id=rid, user=scope.user, session=str(thread_id or rid), input=question) as root:
        if notes.mark:
            record.memory("read", "preferences")
        shown = False
        for kind, data in _run(rid, given, persona, reply, keep):
            if kind == "updates":
                for node, out in data.items():
                    record.step(node, out)
                continue
            if kind == "values":
                state = data
                if result is None and state.get("checks") and after_verify(state) != "write":
                    if not asks and not state["checks"].get("marked"):  # the model read it as a question, so the last line can still come
                        lines = warmth.wrap(question, scope, warm, rid, keep, persona)
                    result = _save(rid, question, scope, state, steps, start, keep)
                    record.answered(lambda state=state: _cited(state))
                    closing = lines and lines.closing(state["checks"], state.get("gaps") or [])
                    root.update(output=state["answer"], metadata={"checks": state["checks"]} | ({"reader": tracing.Code(notes.mark)} if notes.mark else {}) | warmth.codes(warm, opening, closing))  # to compare answers by it
                    result |= {"persona": (replied if state["checks"].get("marked") else persona) or None}
                    emit({"type": "done", **result} | ({"closing": closing} if closing else {}))
                continue
            if data["type"] in ("token", "blocks") and not shown:
                shown = True
                record.first_words(int((time.monotonic() - start) * 1000))
            if data["type"] == "step":
                data["ms"] = int((time.monotonic() - start) * 1000)
                if result and keep:  # the run is stored already, so what comes later is added to it
                    db.rows("UPDATE agent_runs SET steps = steps || %s WHERE id = %s", (Jsonb([data]), rid))
                elif not result:
                    steps.append(data)
            emit(data)
        if keep:
            if not any(state["checks"].get(k) for k in ("asked_back", "outside", "marked")):  # neither an answer nor a gap in the library
                tracing.score("answered", bool(state["checks"]["answered"]))
            if state["checks"].get("claims") and not state["checks"].get("marked"):
                tracing.score("statements supported", state["checks"].get("supported", 0) / state["checks"]["claims"])
            for name, value in (state["checks"]["measured"] | state["checks"]["labels"]).items():
                tracing.score(name, value)
    return result


def _cited(state: State) -> dict:
    """For the record: which passage stands behind which statement."""
    checks, wrong = state["checks"], {c["text"] for c in state["checks"].get("unsupported", [])}
    claims = nodes.cited_statements(state) if state.get("answer_blocks") and checks.get("claims") else []
    return {"claims": [c | {"ok": c["text"] not in wrong} for c in claims], "evidence": state["evidence"],
            "cited": blocks.refs(blocks.read(state.get("answer_blocks"))), "complete": checks.get("complete") is not False}


def _earlier(rid: str, scope: Scope, thread_id: uuid.UUID | None) -> list[str]:
    """The questions of this conversation, newest first, so that a choice of author made once holds until another one is named. A reply to the interviewer is none."""
    return [r["question"] for r in db.rows("SELECT question FROM agent_runs WHERE user_id=%s AND (id=%s OR thread_id=%s) AND id<>%s AND made_with->>'persona' IS DISTINCT FROM 'interviewer' ORDER BY created_at DESC LIMIT 20",
                                           (scope.user, thread_id, thread_id, rid))] if thread_id else []


def _made_with(persona: str, reader: str) -> dict:
    return provenance.made_with(persona) | ({"reader": reader} if reader else {})


def _begin(rid: str, question: str, scope: Scope, thread_id: uuid.UUID | None, reader: str = "", persona: str = ""):
    """The question is kept from the start, without an answer, so that leaving the page or a restart never loses it."""
    db.rows("""INSERT INTO agent_runs (id,user_id,question,scope_document_id,made_with,thread_id,notebook_id)
               VALUES (%s,%s,%s,%s,%s,(SELECT coalesce(thread_id,id) FROM agent_runs WHERE id=%s AND user_id=%s),(SELECT id FROM notebooks WHERE id=%s AND user_id=%s))""",
            (rid, scope.user, question, scope.document_id, Jsonb(_made_with(persona, reader)), thread_id, scope.user, scope.notebook_id, scope.user))


def _save(rid: str, question: str, scope: Scope, state: State, steps: list[dict], start: float, keep: bool = True) -> dict:
    """Stores the checked answer with everything that led to it."""
    ms = int((time.monotonic() - start) * 1000)
    made = state.get("answer_blocks") if settings().answer_mode == "blocks" else None
    if made and (form := state.get("format")):
        state["checks"]["format"] = {"fallback": form["fallback"], "invalid": form["invalid"]}
    state["checks"]["measured"] = measures.of_run(state, measures.plans(rid))
    cited = blocks.refs(blocks.read(state.get("answer_blocks")))
    sources = [x | {"cited": x["n"] in cited} for x in sources_of(state["evidence"])]
    books = {d["id"]: d for d in db.rows("SELECT id, sha256, topics FROM documents WHERE id = ANY(%s)", (list({x["document_id"] for x in sources}),))}
    state["checks"]["labels"] = measures.labels(state, [books[i]["topics"] for i in {x["document_id"] for x in sources if x["cited"]} & books.keys()], ms)
    if (named := state.get("named")) and named.status == "known":
        state["checks"] |= {"authors": named.people} if named.people else {"books": named.titles}
    # The Langfuse trace of this run has the same id, without dashes.
    _log.info("ask.finished", run_id=rid, trace_id=uuid.UUID(rid).hex, ms=ms, steps=len(steps), outcome="answered" if state["checks"]["answered"] else "declined")
    # Kept beside the text: the file and a hash of the passage, which survive a new reading when the ids do not, and where each search had it.
    kept = [x | {"file": books.get(x["document_id"], {}).get("sha256"), "hash": provenance.passage(e["text"]), "ranks": {k: e["why"][k] for k in ("keyword_rank", "meaning_rank") if k in (e.get("why") or {})}}
            for x, e in zip(sources, state["evidence"])]
    done = {"id": rid, "question": question, "answer": state["answer"], "answer_blocks": made, "sources": sources, "steps": steps, "checks": state["checks"], "latency_ms": ms}
    if not keep:
        return done
    db.rows("UPDATE agent_runs SET answer=%s, answer_blocks=%s, sources=%s, steps=%s, checks=%s, latency_ms=%s WHERE id=%s",
            (state["answer"], made and Jsonb(made), Jsonb(kept), Jsonb(steps), Jsonb(state["checks"]), ms, rid))
    for doc in {x["document_id"] for x in sources if x["cited"]}:
        db.rows("INSERT INTO events (user_id, document_id, kind, source) VALUES (%s,%s,'cited','answer')", (scope.user, doc))
    return done
