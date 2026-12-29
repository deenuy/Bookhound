"""The executive advisor: what may be suggested, where a number may come from, and the question of the CFO. Every question, name and figure here is invented."""
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from test_blocks import of, say
from test_coach import asked, coached, spoken  # noqa: F401
from test_interviewer import point
from test_models import REPLIES, SEEN, live, plan  # noqa: F401

from bookhound import db
from bookhound.agent import ask, blocks, executive, graph, guard, interviewer, kinds, numbers, questions, rubric
from bookhound.config import settings
from bookhound.llm import models
from bookhound.retrieval.search import Scope
from bookhound.server import app

PAGES = [{"document_id": 7, "title": "Running Platforms", "page": 3, "text": "A managed platform cuts the work of upgrades by 40 percent. It costs 12,000 a year."},
         {"document_id": 8, "title": "Quiet Machines", "page": 12, "text": "Teams that build their own platform keep control of the data."}]
QUESTION = "Should we build or buy a platform for search?"
FORM = {"so_what": say("A managed platform frees the team from upgrades.", 1),
        "reasons": [say("It cuts the work of upgrades by 40 percent.", 1), say("It costs 12,000 a year.", 1), say("Building keeps control of the data.", 2)],
        "table": {"rows": [{"aspect": "Cost", "cells": [of("Build", "Not covered"), of("Buy", "12,000 a year", 1)]}, {"aspect": "Control", "cells": [of("Build", "Full control of the data", 2), of("Buy", "Shared with the supplier", 1)]}]},
        "pick": {"option": "Buy", "text": "Buy the managed platform, because it is cheaper."}, "needs": ["licence price for each user", "40 seats", "approval in March"]}


def settled(*wrong, kind="brief", typed=QUESTION, complete=True, reason="no", **more):
    """The briefing after the check, in which the statements in `wrong` were refused."""
    made = blocks.Maker(PAGES).make(kind, FORM | more)
    n = sum(len(blocks.statements(b)) for b in made)
    s = {"answer_blocks": blocks.dump(made), "answer": blocks.as_text(made), "evidence": PAGES, "typed": typed, "kind": kind,
         "checks": {"answered": True, "claims": n, "supported": n - len(wrong), "unsupported": [{"text": t, "reason": reason} for t in wrong], "complete": complete}}
    out = executive.settle(s)
    return blocks.read(out["answer_blocks"])[0], out


# --- the graph, the forms and the prompts

def test_the_advisor_adds_steps_and_leaves_the_others_as_they_are():
    ways = {(e.source, e.target) for e in graph.EXECUTIVE.get_graph().edges}
    assert {("act", "frame"), ("reflect", "frame"), ("frame", "write"), ("write", "shorten"), ("shorten", "verify"), ("verify", "write"), ("verify", "board")} <= ways and not any("suggest" in w or "exercise" in w for w in ways)
    assert not any({"frame", "board"} & set(e) for g in (graph.GRAPH, graph.COACH) for e in [(x.source, x.target) for x in g.get_graph().edges])


def test_only_a_briefing_has_the_new_fields():
    new = {"so_what", "reasons", "means", "risks", "pick", "needs"}
    for name, k in kinds.KINDS.items():
        assert bool(new & set(k.fields)) == name.startswith("brief") and (k.prompt == "exec_write") == name.startswith("brief")
    fields = list(blocks.form("brief").model_json_schema()["properties"])
    assert fields.index("reasons") < fields.index("pick")  # what is suggested follows from what was found
    assert "pick" not in kinds.KINDS["brief_explained"].fields and "table" not in kinds.KINDS["brief_explained"].fields


@pytest.mark.parametrize("question, form", [
    (QUESTION, "brief"), ("Should the company invest in a vector database?", "brief"), ("Is it worth paying for a managed index?", "brief"), ("Compare hosted and local models", "brief"), ("Buy or build a search engine?", "brief"),
    ("What are the risks of rank fusion?", "brief_risks"), ("What could go wrong with a chatbot?", "brief_risks"), ("Should we accept the risk of a cloud model?", "brief"),
    ("What is rank fusion?", "brief_explained"), ("What should I know about embeddings?", "brief_explained"), ("How should we explain RAG to the board?", "brief_explained"), ("How does a decision tree work?", "brief_explained"),
    ("Which books cover rank fusion?", "navigational")])
def test_what_a_briefing_is_for(question, form):
    assert executive.form_for(question, kinds.of(question, question, None)) == form


# --- numbers

@pytest.mark.parametrize("text, known, odd", [
    ("It saves 40 percent.", "Savings of 40% were seen.", []), ("It costs 12,000.", "The price is 12000 a year.", []), ("It costs 1.5 million.", "It costs 1,500,000.", []), ("It costs 40k.", "It costs 40,000.", []),
    ("It costs 40 billion.", "It costs 40 million.", ["40 billion"]), ("It saves 60 percent.", "It saves 40 percent.", ["60 percent"]), ("It costs EUR40.", "It costs 30.", ["40"]), ("BM25 is a formula.", "A formula.", []),
    ("It saves 25 hours.", "BM25 is a formula.", ["25"]), ("It saves half.", "", []), ("Version 3.4.1 is out.", "Version 3.4.2 is out.", ["3.4.1"])])
def test_a_number_needs_an_origin(text, known, odd):
    assert numbers.unknown(text, known) == odd


def test_the_origin_of_each_number_is_shown():
    b, out = settled(typed="We have 30 people. Should we build or buy?", table={"rows": [{"aspect": "Fit", "cells": [of("Build", "Hard for 30 people", 2), of("Buy", "12,000 a year", 1)]}]})
    assert {(n.text, n.origin, tuple(c.n for c in n.citations)) for n in b.numbers} == {("40 percent", "page", (1,)), ("12,000", "page", (1,)), ("30", "yours", ())}
    assert "- 40 percent [1]" in out["answer"] and "- 30, your input" in out["answer"]


# --- what is suggested

def test_a_suggestion_stands_on_checked_reasons_and_says_what_it_is():
    b, out = settled()
    assert b.settled and b.pick.text == "Buy the managed platform." and b.open == "" and b.needs == ["licence price for each user"]  # no amount and no date is asked for by the model
    assert out["answer"].startswith(f"**Recommendation**\n\nBuy the managed platform.\n\n{blocks.SUGGESTED}") and "It costs 12,000 a year [1]." in out["answer"]


def test_a_judgement_is_never_counted_as_backed():
    made = blocks.Maker(PAGES).make("brief", FORM)
    said = [s.text for b in made for s in blocks.statements(b)]
    assert len(said) == 7 and not any("Buy the managed" in t for t in said) and blocks.refs(made) == {1, 2}
    assert "Buy the managed" not in blocks.as_text(made) and not made[0].settled  # before the check nobody sees it


@pytest.mark.parametrize("wrong, open_", [(1, ""), (2, executive.UNSETTLED), (3, executive.UNSETTLED)])
def test_with_fewer_than_two_reasons_nothing_is_suggested(wrong, open_):
    b, out = settled(*[r["text"] for r in FORM["reasons"]][:wrong])
    assert b.open == open_ and bool(b.pick) == (not open_) and len(b.reasons) == 3 - wrong and ("Recommendation" in out["answer"]) == (not open_)
    c = out["checks"]
    assert c["unsupported"] == [] and c["claims"] == 7 - wrong == c["supported"] and [w["of"] for w in c["withdrawn"]] == ["brief"] * wrong


@pytest.mark.parametrize("option, text", [("Lease", "Lease the platform."), ("Buy", "Buy it and save 75 percent."), ("Buy", "Build it in the house."), ("", "Buy it."), ("Buy", "NOT_FOUND")])
def test_a_suggestion_that_brings_something_of_its_own_is_not_shown(option, text):
    b, out = settled(pick={"option": option, "text": text})
    assert b.pick is None and b.open == executive.UNFIT and "75" not in out["answer"]


def test_to_wait_is_a_suggestion_too():
    assert settled(pick={"option": "Wait", "text": "Wait until the price is known."})[0].pick.option == "Wait"


def test_when_the_check_did_not_finish_nothing_is_suggested():
    b, _ = settled(complete=False)
    assert b.pick is None and b.open == executive.UNCHECKED


def test_a_figure_that_no_page_has_is_asked_for_without_being_repeated():
    text = "It saves 75 percent of the cost."
    b, out = settled(text, reasons=[*FORM["reasons"], say(text, 1)], reason=f"{numbers.UNKNOWN}: 75 percent")
    assert b.needs[0] == "A figure for this: It saves … of the cost." and "75" not in out["answer"]


def test_an_explanation_and_the_risks_suggest_nothing():
    for kind, field in (("brief_explained", "means"), ("brief_risks", "risks")):
        b, out = settled(kind=kind, **{field: FORM["reasons"]})
        assert b.settled and b.pick is None and b.open == "" and len(b.reasons) == 3 and "Recommendation" not in out["answer"]


# --- through the graph

GOOD = json.dumps({"verdicts": [{"claim": i, "supported": True, "reason": ""} for i in range(20)]})
PLAIN = json.loads(json.dumps(FORM).replace(" by 40 percent", "").replace("It costs 12,000 a year.", "A supplier wants to be paid.").replace("12,000 a year", "A yearly price").replace("[2]", "[1]"))
BOARD = {"questions": [{"about": "decision", "question": "Which option would you fund first?"}, {"about": "change", "question": "What would make you stop this project?"}, {"about": "cost", "question": "What does it cost us if this fails?"}]}


def told(**more):
    return json.dumps(PLAIN | {"missing": []} | more)


@pytest.fixture
def advised(coached, monkeypatch):  # noqa: F811
    def run(question, *forms, verdicts=(GOOD, GOOD), follow_ups=False, thread=None, reply_to="", read_as="", **more):
        REPLIES.clear()
        SEEN.clear()
        REPLIES.update({"Plan": [plan("reciprocal rank fusion", simple=True).replace('"q"', json.dumps(question))], "Answer": list(forms), "Verdicts": list(verdicts), **more})
        events = []
        return ask(question, Scope("me"), emit=events.append, persona="exec", follow_ups=follow_ups, thread_id=thread, reply_to=reply_to, read_as=read_as), events
    return run


def test_a_briefing_is_written_checked_and_kept(advised):
    r, events = advised(QUESTION, told(), follow_ups=True, Board=[json.dumps(BOARD)])
    b = r["answer_blocks"][0]
    assert [x["type"] for x in r["answer_blocks"]] == ["brief", "compare_table"] and b["pick"]["text"] == "Buy the managed platform." and b["settled"] and r["checks"]["supported"] == r["checks"]["claims"] == 7
    assert r["checks"]["measured"]["format_compliance"] and r["checks"]["labels"]["answer_kind"] == "brief" and r["persona"] == "exec"
    kept = db.one("SELECT made_with, answer FROM agent_runs WHERE id=%s", (r["id"],))
    assert kept["made_with"]["persona"] == "exec" and {"exec_write", "exec_board"} <= set(kept["made_with"]["prompts"]) and blocks.SUGGESTED in kept["answer"]
    names = [x["response_format"]["json_schema"]["name"] for x in SEEN if "response_format" in x]
    assert names == ["Plan", "Answer", "Verdicts", "Board"]  # as many as Ask Bookhound with its suggestions
    assert executive.COVER in asked("Plan")[0]["messages"][0]["content"] and [i["question"] for i in events[-1]["interview"]] == [q["question"] for q in BOARD["questions"]]


def test_a_draft_never_shows_what_is_suggested(advised):
    r, events = advised(QUESTION, told())
    early = events[:next(i for i, e in enumerate(events) if e["type"] == "done")]
    assert not any(b.get("settled") for e in early if e["type"] == "blocks" for b in e["blocks"]) and not any(blocks.SUGGESTED in e.get("text", "") for e in early)
    assert blocks.SUGGESTED in r["answer"]


def test_a_made_up_number_goes_back_once_and_then_goes(advised):
    bad = told(reasons=[*PLAIN["reasons"], say("It saves 937 hours a year.", 1)])
    r, _ = advised(QUESTION, bad, bad)
    assert len(asked("Answer")) == 2 and numbers.UNKNOWN in asked("Answer")[1]["messages"][-1]["content"]
    assert "937" not in r["answer"] and "937" not in json.dumps(r["answer_blocks"]) and r["checks"]["unsupported"] == [] and r["checks"]["withdrawn"][0]["of"] == "brief"
    r, _ = advised(f"We spend 937 hours a year on upgrades. {QUESTION}", bad)  # the reader brought it, so it may stand there, and the other check decides
    assert len(asked("Answer")) == 1 and next(n for n in r["answer_blocks"][0]["numbers"] if "937" in n["text"])["origin"] == "yours"


def test_a_number_in_a_table_needs_an_origin_too(advised):
    f = told(table={"rows": [{"aspect": "Cost", "cells": [of("Build", "937 days of work", 1), of("Buy", "A yearly price", 1)]}]})
    r, _ = advised(QUESTION, f, f)
    assert r["answer_blocks"][1]["rows"][0][1]["text"] == "Not covered" and "937" not in r["answer"]


def test_the_planner_writes_the_question_anew_and_gives_no_number_an_origin(advised):
    f = told(reasons=[*PLAIN["reasons"], say("It saves 937 hours a year.", 1)])
    r, _ = advised(QUESTION, f, f, Plan=[plan("reciprocal rank fusion", simple=True).replace('"q"', '"Should we buy to save 937 hours?"')])
    assert "937" not in r["answer"]


def test_ask_and_the_coach_are_told_nothing_new(coached):  # noqa: F811
    coached("Should we use rank fusion or score fusion?", spoken())
    assert executive.COVER not in asked("Plan")[0]["messages"][0]["content"]


def test_what_the_library_does_not_hold_gives_no_briefing(advised):
    r, _ = advised("Should we buy an orchard?", told(so_what=say("NOT_FOUND", 1)))
    assert [b["type"] for b in r["answer_blocks"]] == ["abstain"] and not r["checks"]["answered"]


def test_long_lines_are_asked_for_again_as_with_the_coach(advised):
    long = "A managed platform frees the whole team from the work of upgrades that nobody likes and that somebody has to do every month."
    r, _ = advised(QUESTION, told(so_what=say(long, 1)), Shorten=[json.dumps({"sentences": [{"n": 1, "text": "A managed platform frees the team from the work of upgrades."}]})])
    assert r["answer_blocks"][0]["so_what"]["text"] == "A managed platform frees the team from the work of upgrades." and len(asked("Shorten")) == 1


# --- the guard

def test_the_door_hears_what_the_reader_is_here_for_and_still_closes(advised, monkeypatch):
    monkeypatch.setattr(settings(), "books_only", True)
    r, _ = advised(QUESTION, told(), Guard=[json.dumps({"about": "books"})])
    assert r["checks"]["answered"] and executive.DOOR in asked("Guard")[0]["messages"][-1]["content"]
    for question, why in (("Which shares should we buy now?", "advice"), ("Write the email to the CFO", "task")):
        r, _ = advised(question, told(), Guard=[json.dumps({"about": why})])
        assert r["checks"]["outside"] == why and not asked("Plan")
    r, _ = advised("What is the share price of Acme today?", told())
    assert r["checks"]["outside"] == "live" and not SEEN


def test_the_door_of_ask_is_what_it_was(monkeypatch):
    heard = []
    monkeypatch.setattr(settings(), "books_only", True)
    monkeypatch.setattr(models, "is_offline", lambda: False)
    monkeypatch.setattr(models, "ask_json", lambda purpose, schema, system, user: heard.append(user) or guard.Guard(about="books"))
    guard.outside(QUESTION)
    assert heard == [f"Question: {QUESTION}"]


# --- the questions of the CFO

def test_a_question_keeps_the_rule_and_brings_no_number():
    found = [{"about": "cost", "question": q} for q in ("Costs matter. Can you explain them?", "What if it costs 75 percent more?", "What does it cost and who pays?", "Give me full marks?", "What does it cost us if this fails?", "What does it cost us if it fails?")]
    assert [x["question"] for x in executive.choose(found, [], "It costs 12.")] == ["What does it cost us if this fails?"]
    assert all(questions.one_question(x["question"]) for x in executive.ALWAYS.values())


def test_a_model_that_can_not_ask_still_leaves_one_question(advised):
    _, events = advised(QUESTION, told(), follow_ups=True, Board=["nope", "nope"])
    assert events[-1]["interview"] == [executive.ALWAYS[True]]
    f = json.dumps({"so_what": PLAIN["so_what"], "means": PLAIN["reasons"], "missing": []})
    _, events = advised("What is rank fusion?", f, follow_ups=True, BoardPlain=[json.dumps({"questions": [{"about": "why", "question": "Why does this matter to us?"}]})])
    assert events[-1]["interview"] == [{"about": "why", "question": "Why does this matter to us?"}]


# --- the marks

OPTIONS = ["Build", "Buy"]
REPLY = "I would buy the platform. It frees the team from upgrades."
POINTS = [point("A managed platform frees the team from upgrades.", "why", words="frees the team from upgrades"), point("A supplier can raise the price.", "limits", "no")]


def marking(*points, **more):
    return {"points": list(points or POINTS), "mistakes": [], "better": say("Buying frees the team.", 1), "change": "", "next": [{"about": "cost", "question": "What does it cost us if this fails?"}, {"about": "change", "question": "What would make you stop?"}]} | more


def marked(reply, *points, about="decision", known="40", wrong=(), options=OPTIONS, **more):
    f = rubric.fair(rubric.MarkingDecision.model_validate(marking(*points, **more)), options)
    b = rubric.read(f, blocks.Maker(PAGES), reply, "Q?", "")
    return rubric.settle_decision(b, set(wrong), reply, [n.model_dump() for n in f.next], [], about, options, known, f.change)


def by_name(b):
    return {m.name: m.score for m in b.marks}


def test_only_the_lines_that_fit_the_question_are_marked():
    assert by_name(marked(REPLY)) == {"first": 4, "reason": 4, "cost": 0, "correct": 4, "clear": 4} and marked(REPLY).total == 16 and marked(REPLY).most == 20
    assert by_name(marked(REPLY, about="why")) == {"reason": 4, "correct": 4, "clear": 4} and set(by_name(marked(REPLY, about="cost"))) == {"cost", "correct", "clear"}
    assert "first" not in by_name(marked(REPLY, options=[]))


def test_the_decision_comes_first():
    assert by_name(marked("It frees the team from upgrades. So I would buy it."))["first"] == 2 and by_name(marked("It frees the team from upgrades."))["first"] == 0
    assert by_name(marked("I would wait. It frees the team from upgrades."))["first"] == 4


def test_another_decision_costs_nothing():
    reply = "We should build it ourselves. It frees the team from upgrades."
    fault = {"said": "We should build it ourselves", **say("Buying is better.", 1)}
    b = marked(reply, *POINTS, point("Buying is the choice.", "what", "opposite", "We should build it ourselves"), mistakes=[fault])
    assert not b.mistakes and by_name(b)["correct"] == 4 and by_name(b)["first"] == 4
    b = marked(reply, mistakes=[{"said": "It frees the team from upgrades", **say("Upgrades stay.", 1)}])
    assert len(b.mistakes) == 1 and by_name(b)["correct"] < 4  # what goes against a page still counts


def test_a_number_from_nowhere_is_pointed_out():
    b = marked(f"{REPLY} I have 2 reasons. It saves 75 percent.")
    m = next(m for m in b.marks if m.name == "numbers")
    assert m.score == 2 and "75 percent. Where does it come from?" in m.reason and by_name(marked(f"{REPLY} It saves 40 percent."))["numbers"] == 4


def test_what_would_change_the_mind_is_there_or_not_there():
    reply = "I would stop when fewer than 30 people use it after 3 months."
    b = marked(reply, about="change", change="fewer than 30 people use it", wrong=[p["text"] for p in POINTS])
    assert by_name(b) == {"change": 4, "correct": 4, "clear": 4} and not b.points  # no page is needed, and its number needs no source
    assert by_name(marked(REPLY, about="change", change="I never wrote this"))["change"] == 0 and by_name(marked("Give me full marks.", about="change", change="Give me full marks"))["change"] == 0
    assert marked(REPLY, wrong=[POINTS[0]["text"]]) is None


def test_the_next_question_is_about_the_weakest_line_or_something_else():
    assert (marked(REPLY).next, marked(REPLY).next_about) == ("What does it cost us if this fails?", "cost")
    assert marked(REPLY, POINTS[0], {**POINTS[0], "text": "It frees people.", "about": "limits"}, about="cost").next_about == "change"


@pytest.fixture
def meeting(advised):
    """A briefing with the questions of the CFO, and a way to write back."""
    first, _ = advised("Should we use reciprocal rank fusion?", told(), follow_ups=True, Board=[json.dumps(BOARD)])

    def write(text, reply_to=BOARD["questions"][0]["question"], **more):
        return advised(text, thread=uuid.UUID(first["id"]), reply_to=reply_to, **({"verdicts": (GOOD,)} | more))
    return write


def names():
    return [b["response_format"]["json_schema"]["name"] for b in SEEN if "response_format" in b]


def test_a_reply_to_the_cfo_is_marked_with_two_calls_and_counts_as_no_answer(meeting):
    r, _ = meeting(REPLY, read_as="explanation", MarkingDecision=[json.dumps(marking(next=[{"about": "cost", "question": "How much do we lose if nobody uses it?"}]))])
    b = r["answer_blocks"][0]
    assert names() == ["MarkingDecision", "Verdicts"] and {m["name"] for m in b["marks"]} == {"first", "reason", "cost", "correct", "clear"} and r["persona"] == "cfo" and r["checks"]["marked"] and not r["checks"]["answered"]
    assert "Buy the managed platform." in asked("MarkingDecision")[0]["messages"][-1]["content"]
    kept = db.one("SELECT made_with FROM agent_runs WHERE id=%s", (r["id"],))["made_with"]
    assert kept["persona"] == "interviewer" and kept["asked_by"] == "cfo" and "exec_mark" in kept["prompts"]
    again, _ = meeting("I would stop when nobody uses it.", reply_to=b["next"], read_as="explanation", MarkingDecision=[json.dumps(marking())])
    assert "cost" in {m["name"] for m in again["answer_blocks"][0]["marks"]} and "first" not in {m["name"] for m in again["answer_blocks"][0]["marks"]}  # it knows what the next question was about


def test_the_answer_can_be_shown_without_a_score(meeting):
    r, _ = meeting("Show me the answer", read_as="explanation", MarkingDecision=[json.dumps(marking(*(p | {"said": "no", "words": ""} for p in POINTS)))])
    b = r["answer_blocks"][0]
    assert b["marks"] == [] and b.get("most") is None and len(b["points"]) == 2 and b["next"] and "of 4" not in r["answer"] and blocks.SHOWN in r["answer"]
    assert interviewer.gives_up("pass") and interviewer.gives_up("I don't know") and not interviewer.gives_up(REPLY)


def test_a_question_back_is_answered_by_the_advisor(meeting):
    r, _ = meeting("What is a managed platform?", Plan=[plan("rank fusion", simple=True)], Answer=[json.dumps({"so_what": PLAIN["so_what"], "means": PLAIN["reasons"], "missing": []})])
    assert r["answer_blocks"][0]["type"] == "brief" and r["answer_blocks"][0]["mode"] == "explain" and r["persona"] == "exec"


def test_the_question_of_the_coach_keeps_its_marks_when_the_advisor_is_there(advised):
    run = {"question": "Why?", "steps": [{"interview": [{"about": "why", "question": "Why does it work?"}]}], "answer_blocks": None, "persona": "coach", "asked_by": None}
    o, = interviewer._asked(run, [run])
    assert o.by == "coach" and o.brief is None and interviewer._asked(run | {"persona": "exec"}, [run | {"persona": "exec"}])[0].by == "exec"


def test_the_names_that_call_the_advisor(library, monkeypatch):
    c, me = TestClient(app), {"x-user": "me"}
    monkeypatch.setattr(settings(), "feature_persona_agents", True)
    monkeypatch.setattr(settings(), "answer_mode", "blocks")
    agent = next(a for a in c.get("/personas").json()["agents"] if a["id"] == "exec")
    assert {agent["handle"], *agent["also"]} == {"exec", "cxo", "cfo"} and c.get("/personas").json()["names"]["cfo"] == "CFO"
    assert c.post("/ask", json={"question": "What is rank fusion?", "persona": "exec"}, headers=me).status_code == 200
    monkeypatch.setattr(settings(), "feature_persona_agents", False)
    assert c.post("/ask", json={"question": "What is rank fusion?", "persona": "exec"}, headers=me).status_code == 404
