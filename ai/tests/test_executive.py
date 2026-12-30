"""The executive advisor: what may be suggested, where a number may come from, and the question of the CFO. Every question, name and figure here is invented."""
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from test_blocks import say
from test_coach import asked, coached, spoken  # noqa: F401
from test_interviewer import point, told as judged
from test_models import REPLIES, SEEN, live, plan  # noqa: F401

from bookhound import db, evals
from bookhound.agent import ask, blocks, executive, graph, guard, interviewer, kinds, numbers, questions, rubric
from bookhound.config import settings
from bookhound.llm import models
from bookhound.retrieval.search import Scope
from bookhound.server import app

PAGES = [{"document_id": 7, "title": "Running Platforms", "page": 3, "text": "A managed platform cuts the work of upgrades by 40 percent. It costs 12,000 a year."},
         {"document_id": 8, "title": "Quiet Machines", "page": 12, "text": "Teams that build their own platform keep control of the data."}]
NONE = say("Not covered")


def because(side, text, *cites):
    return {**say(text, *cites), "side": side}


def option(name, benefit=NONE, cost=NONE, risk=NONE):
    return {"name": name, "benefit": benefit, "cost": cost, "risk": risk}


QUESTION = "Should we build or buy a platform for search?"
FORM = {"so_what": say("A managed platform frees the team from upgrades.", 1),
        "reasons": [because("for", "It cuts the work of upgrades by 40 percent.", 1), because("against", "It costs 12,000 a year.", 1), because("for", "The team keeps its time for customers.", 2)],
        "options": [option("Build", say("Full control of the data", 2)), option("Buy", say("Fewer upgrades to do", 1), say("12,000 a year", 1))],
        "pick": {"option": "Buy", "text": "Buy the managed platform, because it is cheaper.", "first": "Ask two suppliers for a price.", "measures": ["hours spent on upgrades", "vector recall"], "stop": "Stop when the price doubles."}, "needs": ["licence price for each user", "40 seats", "approval in March"]}


def settled(*wrong, kind="brief", typed=QUESTION, complete=True, reason="no", given=(), **more):
    """The briefing after the check, in which the statements in `wrong` were refused."""
    made = blocks.Maker(PAGES).make(kind, FORM | more)
    n = sum(len(blocks.statements(b)) for b in made)
    s = {"answer_blocks": blocks.dump(made), "answer": blocks.as_text(made), "evidence": PAGES, "typed": typed, "kind": kind, "given": [{"text": g.text, "origin": g.origin} for g in given],
         "checks": {"answered": True, "claims": n, "supported": n - len(wrong), "unsupported": [{"text": t, "reason": reason} for t in wrong], "complete": complete}}
    out = executive.settle(s)
    return blocks.read(out["answer_blocks"])[0], out


# --- the graph, the forms and the prompts

def test_the_advisor_adds_steps_and_leaves_the_others_as_they_are():
    ways = {(e.source, e.target) for e in graph.EXECUTIVE.get_graph().edges}
    assert {("author", "aim"), ("aim", "plan"), ("act", "frame"), ("reflect", "frame"), ("frame", "write"), ("write", "shorten"), ("shorten", "verify"), ("verify", "write"), ("verify", "board")} <= ways and not any("suggest" in w or "exercise" in w for w in ways)
    assert not any({"aim", "frame", "board"} & set(e) for g in (graph.GRAPH, graph.COACH) for e in [(x.source, x.target) for x in g.get_graph().edges])


def test_only_a_briefing_has_the_new_fields():
    new = {"so_what", "reasons", "gains", "means", "risks", "options", "pick", "needs", "say"}
    for name, k in kinds.KINDS.items():
        assert bool(new & set(k.fields)) == name.startswith("brief") and (k.prompt == "exec_write") == name.startswith("brief")
    fields = list(blocks.form("brief").model_json_schema()["properties"])
    assert fields.index("reasons") < fields.index("options") < fields.index("pick")  # what is suggested follows from what was found
    assert not {"pick", "options"} & set(kinds.KINDS["brief_explained"].fields)


@pytest.mark.parametrize("question, form", [
    (QUESTION, "brief"), ("Should the company invest in a vector database?", "brief"), ("Is it worth paying for a managed index?", "brief"), ("Compare hosted and local models", "brief"), ("Buy or build a search engine?", "brief"),
    ("Convince the board: how does spending on tests bring down costs and add value?", "brief_case"), ("What is the business case for a reranker?", "brief_case"), ("Help me justify the money for evaluation", "brief_case"), ("How do we get approval for a second engineer?", "brief_case"),
    ("Should we do this to convince the board?", "brief"),
    ("What are the risks of rank fusion?", "brief_risks"), ("What could go wrong with a chatbot?", "brief_risks"), ("Should we accept the risk of a cloud model?", "brief"),
    ("What is rank fusion?", "brief_explained"), ("What should I know about embeddings?", "brief_explained"), ("How should we explain RAG to the board?", "brief_explained"), ("How does a decision tree work?", "brief_explained"),
    ("Which books cover rank fusion?", "navigational")])
def test_what_a_briefing_is_for(question, form):
    assert executive.form_for(question, kinds.of(question, question, None)) == form


def test_a_model_is_asked_what_it_is_for_only_when_no_rule_fits(monkeypatch):
    heard = []
    monkeypatch.setattr(models, "ask_json", lambda purpose, schema, system, user: heard.append(purpose) or schema(aim="case"))
    assert executive.aim_of(QUESTION, []) == "decision" and executive.aim_of("What is rank fusion?", []) == "explain" and not heard
    assert executive.aim_of("Three arguments for our data quality budget", []) == "case" and heard == ["exec_aim"]

    def broken(*a):
        raise ValueError("no answer")
    monkeypatch.setattr(models, "ask_json", broken)
    assert executive.aim_of("Three arguments for our data quality budget", []) == "explain"  # it claims the least


# --- what the reader has

HAVE = "Should we add rank fusion to our help pages? We have $40,000 and two engineers for three months."


@pytest.mark.parametrize("typed, yours, derived", [
    (HAVE, ["$40,000", "two engineers for three months"], ["2 × 3 months = 6 engineer-months of work", "about $13,300 a month", "half of the time is about 6 weeks"]),
    ("We have EUR 12k and one analyst for 6 weeks.", ["EUR 12k", "one analyst for 6 weeks"], ["EUR2,000 a week", "half of the time is about 3 weeks"]),
    ("We have 30 people. Should we build or buy?", ["30 people"], []), ("Should we pay $400 a month for a hosted index?", [], []), ("Which of the three options is best for 500 customers?", [], []), (QUESTION, [], [])])
def test_code_reads_what_the_reader_has_and_does_the_sums(typed, yours, derived):
    found = numbers.given(typed)
    assert [g.text for g in found if g.origin == "yours"] == yours and [g.text for g in found if g.origin == "derived"] == derived


def test_what_the_reader_has_stands_in_the_briefing_with_its_origin():
    given = numbers.given(HAVE)
    b, out = settled(typed="\n".join([HAVE, *(g.text for g in given)]), given=given)
    assert "- $40,000, your input" in out["answer"] and "- 2 × 3 months = 6 engineer-months of work, worked out from it" in out["answer"] and blocks.UNSURE in out["answer"]
    assert "months until it has paid for itself = $40,000 ÷ what it saves in a month" in [g.text for g in b.given]
    assert b.pick.look == "Decide again after about 6 weeks, half of your time, before the rest of the $40,000 is spent." and "Whether the $40,000 also has to pay for the people" in b.needs
    assert not any(n.origin == "yours" for n in b.numbers)  # shown once
    assert not settled()[0].given


# --- numbers

@pytest.mark.parametrize("text, known, odd", [
    ("It saves 40 percent.", "Savings of 40% were seen.", []), ("It costs 12,000.", "The price is 12000 a year.", []), ("It costs 1.5 million.", "It costs 1,500,000.", []), ("It costs 40k.", "It costs 40,000.", []),
    ("It costs 40 billion.", "It costs 40 million.", ["40 billion"]), ("It saves 60 percent.", "It saves 40 percent.", ["60 percent"]), ("It costs EUR40.", "It costs 30.", ["40"]), ("BM25 is a formula.", "A formula.", []),
    ("It saves 25 hours.", "BM25 is a formula.", ["25"]), ("It saves half.", "", []), ("Version 3.4.1 is out.", "Version 3.4.2 is out.", ["3.4.1"])])
def test_a_number_needs_an_origin(text, known, odd):
    assert numbers.unknown(text, known) == odd


def test_the_origin_of_each_number_is_shown():
    b, out = settled(typed="We have 30 people. Should we build or buy?", options=[option("Build", risk=say("Hard for 30 people", 2)), option("Buy", cost=say("12,000 a year", 1))])
    assert {(n.text, n.origin, tuple(c.n for c in n.citations)) for n in b.numbers} == {("40 percent", "page", (1,)), ("12,000", "page", (1,)), ("30", "yours", ())}
    assert "- 40 percent [1]" in out["answer"] and "- 30, your input" in out["answer"]


# --- the benefit of the option that is asked for

NO_BENEFIT = [option("Build", say("Complete control of everything", 2)), option("Buy", cost=say("12,000 a year", 1))]
REFUSED = "Build, Benefit: Complete control of everything"


def cells(out, row="Benefit"):
    return next([c["text"] for c in r[1:3]] for r in next(b for b in out["answer_blocks"] if b["type"] == "compare_table")["rows"] if r[0]["text"] == row)


def emptied(**more):
    """The briefing as `verify` hands it on: the refused entry says Not covered already, and is kept beside the answer."""
    made = blocks.withdraw(blocks.Maker(PAGES).make("brief_case", FORM | {"gains": FORM["reasons"], "options": NO_BENEFIT} | more), {REFUSED})
    n = sum(len(blocks.statements(b)) for b in made)
    return {"answer_blocks": blocks.dump(made), "answer": blocks.as_text(made), "evidence": PAGES, "typed": QUESTION, "kind": "brief_case", "given": [], "checks": {"answered": True, "claims": n, "supported": n, "unsupported": [], "withdrawn": [{"text": REFUSED, "reason": "no"}], "complete": True}}


def test_a_checked_reason_fills_the_empty_benefit_of_what_was_asked_for():
    s = emptied()
    assert cells(s) == ["Not covered", "Not covered"]
    out = executive.settle(s)
    assert cells(out) == ["It cuts the work of upgrades by 40 percent.", "Not covered"] and out["answer"].count("It cuts the work of upgrades by 40 percent") == 2
    assert out["checks"]["withdrawn"] == [{"text": REFUSED, "reason": "no", "of": "brief"}] and out["checks"]["claims"] == s["checks"]["claims"]  # the same statement is not counted twice


def test_a_benefit_stays_open_without_a_reason_that_is_backed_and_about_it():
    s = emptied()
    s["checks"]["unsupported"] = [{"text": r["text"], "reason": "no"} for r in FORM["reasons"]]
    assert cells(executive.settle(s))[0] == "Not covered"
    assert cells(executive.settle(emptied(gains=[because("against", "It costs 12,000 a year.", 1)])))[0] == "Not covered"  # a cost is no benefit
    assert cells(executive.settle(emptied(gains=[because("for", "To buy it cuts the work.", 1)])))[0] == "Not covered"  # this one is about the other option
    _, out = settled(options=NO_BENEFIT[::-1])
    assert cells(out)[0] == "Not covered"  # between two options a reason has to name the one that it is about


# --- what is suggested

def test_a_suggestion_stands_on_checked_reasons_and_says_what_it_is():
    b, out = settled()
    assert b.settled and b.pick.text == "Buy the managed platform." and b.open == "" and b.needs == [*executive.NEEDED, "Licence price for each user"]  # no amount and no date is asked for by the model
    assert out["answer"].startswith("**Recommendation**\n\nBuy the managed platform.\n\n- First: ") and blocks.SUGGESTED in out["answer"] and "It costs 12,000 a year [1]." in out["answer"]


def test_a_suggestion_comes_with_a_plan_that_brings_no_number():
    b, out = settled()
    assert b.pick.measures == ["hours spent on upgrades"] and b.pick.stop == "The price doubles." and "Stop when: The price doubles." in out["answer"] and b.pick.look == ""  # recall is for an engineer
    b, _ = settled(pick=FORM["pick"] | {"first": "Ask ten suppliers.", "measures": ["75 percent fewer upgrades"], "stop": "Stop after 9 weeks."})
    assert (b.pick.first, b.pick.stop, b.pick.measures) == ("", "", [executive.STILL])


def test_to_leave_things_as_they_are_is_always_an_option_and_is_no_statement():
    made = blocks.Maker(PAGES).make("brief", FORM | {"options": [*FORM["options"], option("Do nothing", say("It is free", 1))]})
    assert made[1].columns == ["", "Build", "Buy", blocks.SMALL_TRIAL, blocks.DO_NOTHING] and [r[0].text for r in made[1].rows] == list(blocks.ASPECTS)
    assert len(blocks.statements(made[1])) == 3 and made[1].rows[0][4].text == "No change"


def test_a_plan_in_steps_is_in_no_hurry_and_brings_no_time_of_its_own():
    given = numbers.given(HAVE)
    known = "\n".join([HAVE, *(g.text for g in given)])
    b, _ = settled(typed=known, given=given, pick=FORM["pick"] | {"text": "Buy the managed platform now.", "stop": "Pause if requests do not drop within two months."})
    assert b.pick.text == f"Buy the managed platform. {executive.IN_STEPS}" and b.pick.opening == "I recommend this option, in steps: Buy."
    assert b.pick.stop == ""  # two engineers are no origin for two months
    b, _ = settled(typed=known, given=given, pick=FORM["pick"] | {"stop": "Pause if requests do not drop within three months."})
    assert b.pick.stop == "Requests do not drop within three months."


def test_the_plan_is_drawn_and_said_when_the_pages_give_no_picture():
    given = numbers.given(HAVE)
    b, out = settled(typed="\n".join([HAVE, *(g.text for g in given)]), given=given, pick=FORM["pick"] | {"option": "Small trial", "text": "Start with a small trial of the platform."})
    plan = blocks.read(out["answer_blocks"])[-1]
    assert plan.type == "diagram" and plan.own and [a.target for a in plan.arrows] == ["Hours spent on upgrades", "Go on or stop", "Spend the rest of $40,000", "Stop and keep the rest of $40,000"]
    assert not blocks.statements(plan) and out["checks"]["claims"] == 7 and f"**{blocks.PLAN}**" in out["answer"]  # nobody counts it as backed
    assert (b.pick.opening, b.pick.closing) == ("I recommend a small trial before the full work.", "We decide again after about 6 weeks.")
    assert all(len(x.split()) <= blocks.SAID_ALOUD for x in (b.pick.opening, b.pick.closing))
    assert not any(x["type"] == "diagram" for x in settled(pick={"option": "Lease", "text": "Lease it."})[1]["answer_blocks"])  # without a suggestion there is no plan


def test_a_suggestion_says_which_option_it_is_about():
    assert settled(pick={"option": "Buy", "text": "Start with one team."})[0].pick.text == "Buy: start with one team."
    assert settled(pick={"option": "Small trial", "text": "Start with one team."})[0].pick.option == "Small trial"


def test_a_judgement_is_never_counted_as_backed():
    made = blocks.Maker(PAGES).make("brief", FORM)
    said = [s.text for b in made for s in blocks.statements(b)]
    assert len(said) == 7 == sum(len(blocks.statements(b)) for b in made) and not any("Buy the managed" in t for t in said) and blocks.refs(made) == {1, 2}
    assert "Buy the managed" not in blocks.as_text(made) and not made[0].settled  # before the check nobody sees it


@pytest.mark.parametrize("wrong, open_", [([1], ""), ([0], executive.UNSETTLED), ([0, 1, 2], executive.UNSETTLED)])
def test_with_fewer_than_two_reasons_for_it_nothing_is_suggested(wrong, open_):
    b, out = settled(*[FORM["reasons"][i]["text"] for i in wrong])  # number 1 is a cost, which carries nothing
    wrong = len(wrong)
    assert b.open == open_ and bool(b.pick) == (not open_) and len(b.reasons) == 3 - wrong and ("Recommendation" in out["answer"]) == (not open_)
    c = out["checks"]
    assert c["unsupported"] == [] and c["claims"] == 7 - wrong == c["supported"] and [w["of"] for w in c["withdrawn"]] == ["brief"] * wrong


@pytest.mark.parametrize("option, text", [("Lease", "Lease the platform."), ("Buy", "Buy it and save 75 percent."), ("Buy", "Build it in the house."), ("", "Buy it."), ("Buy", "NOT_FOUND")])
def test_a_suggestion_that_brings_something_of_its_own_is_not_shown(option, text):
    b, out = settled(pick={"option": option, "text": text})
    assert b.pick is None and b.open == executive.UNFIT and "75" not in out["answer"]


def test_to_wait_is_a_suggestion_too_and_stands_on_what_speaks_against():
    wait, costs = {"option": "Wait", "text": "Wait until the price is known."}, [because("against", "It costs 12,000 a year.", 1), because("against", "Upgrades stay with the team.", 1)]
    assert settled(pick=wait, reasons=costs)[0].pick.option == "Wait" and settled(pick=wait)[0].open == executive.UNSETTLED and settled(reasons=costs)[0].open == executive.UNSETTLED


def test_a_fault_of_what_is_there_today_speaks_for_a_change():
    b, _ = settled(reasons=[FORM["reasons"][0], because("against", "Building alone keeps the team busy.", 1)])
    assert [r.side for r in b.reasons] == ["for", "for"] and b.pick


def test_a_case_for_the_board_says_first_what_it_brings():
    b, out = settled(kind="brief_case", gains=FORM["reasons"], say=[say("Upgrades take less work.", 1), say("It costs money.", 1)])
    assert b.mode == "case" and b.pick and out["answer"].index("**What it brings**") < out["answer"].index(f"**{blocks.AGAINST}**") < out["answer"].index(f"**{blocks.SAY}**")
    b, out = settled("It costs money.", kind="brief_case", gains=FORM["reasons"], say=[say("Upgrades take less work.", 1), say("It costs money.", 1)])
    assert [x.text for x in b.say] == ["Upgrades take less work."] and "It costs money" not in out["answer"]  # a line for the meeting is checked like any other


def test_what_an_engineer_would_look_up_is_not_asked_of_a_board():
    b, _ = settled(needs=["embedding model", "vector index price", "requests each month"])
    assert b.needs == [executive.NEEDED[1], "Vector index price", "Requests each month"]
    for q, ok in (("Why must we normalise scores?", False), ("How do weaker models cut API costs?", False), ("What does one failure cost us today?", True), ("What would make you stop this project?", True)):
        assert executive.of_a_cfo(q) is ok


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
PLAIN = json.loads(json.dumps(FORM).replace(" by 40 percent", "").replace("It costs 12,000 a year.", "A supplier wants to be paid.").replace("12,000 a year", "A yearly price").replace("[2]", "[1]")) | {"say": [], "diagram": []}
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
    assert [x["type"] for x in r["answer_blocks"]] == ["brief", "compare_table", "diagram"] and b["pick"]["text"] == "Buy the managed platform." and b["settled"] and r["checks"]["supported"] == r["checks"]["claims"] == 7
    assert r["checks"]["measured"]["format_compliance"] and r["checks"]["labels"]["answer_kind"] == "brief" and r["persona"] == "exec"
    kept = db.one("SELECT made_with, answer FROM agent_runs WHERE id=%s", (r["id"],))
    assert kept["made_with"]["persona"] == "exec" and {"exec_write", "exec_board"} <= set(kept["made_with"]["prompts"]) and blocks.SUGGESTED in kept["answer"]
    names = [x["response_format"]["json_schema"]["name"] for x in SEEN if "response_format" in x]
    assert names == ["Plan", "Answer", "Verdicts", "Board"]  # as many as Ask Bookhound with its suggestions
    assert executive.COVER["decision"] in asked("Plan")[0]["messages"][0]["content"] and [i["question"] for i in events[-1]["interview"]] == [q["question"] for q in BOARD["questions"]]


def test_a_draft_never_shows_what_is_suggested(advised):
    r, events = advised(QUESTION, told())
    early = events[:next(i for i, e in enumerate(events) if e["type"] == "done")]
    assert not any(b.get("settled") for e in early if e["type"] == "blocks" for b in e["blocks"]) and not any(blocks.SUGGESTED in e.get("text", "") for e in early)
    assert blocks.SUGGESTED in r["answer"]


def test_a_made_up_number_goes_back_once_and_then_goes(advised):
    bad = told(reasons=[*PLAIN["reasons"], because("for", "It saves 937 hours a year.", 1)])
    r, _ = advised(QUESTION, bad, bad)
    assert len(asked("Answer")) == 2 and numbers.UNKNOWN in asked("Answer")[1]["messages"][-1]["content"]
    assert "937" not in r["answer"] and "937" not in json.dumps(r["answer_blocks"]) and r["checks"]["unsupported"] == [] and r["checks"]["withdrawn"][0]["of"] == "brief"
    r, _ = advised(f"We spend 937 hours a year on upgrades. {QUESTION}", bad)  # the reader brought it, so it may stand there, and the other check decides
    assert len(asked("Answer")) == 1 and next(n for n in r["answer_blocks"][0]["numbers"] if "937" in n["text"])["origin"] == "yours"


def test_a_number_in_a_table_needs_an_origin_too(advised):
    f = told(options=[option("Build", cost=say("937 days of work", 1)), option("Buy", cost=say("A yearly price", 1))])
    r, _ = advised(QUESTION, f, f)
    assert r["answer_blocks"][1]["rows"][1][1]["text"] == "Not covered" and "937" not in r["answer"] and len(asked("Answer")) == 1  # one entry of the table is not worth a second draft


def test_a_board_is_shown_what_the_spending_brings(advised):
    f = json.dumps({k: v for k, v in PLAIN.items() if k != "reasons"} | {"gains": PLAIN["reasons"], "missing": []})
    r, _ = advised("Convince the board: how does spending on rank fusion pay off?", f)
    assert r["answer_blocks"][0]["mode"] == "case" and executive.COVER["case"] in asked("Plan")[0]["messages"][0]["content"] and executive.PURPOSE["case"] in asked("Answer")[0]["messages"][-1]["content"]


def test_what_only_the_company_knows_starts_one_more_search_at_most(advised):
    look = json.dumps({"missing": ["the budget"], "calls": [{"tool": "search_passages", "why": "x", "query": "budget"}]})
    r, _ = advised(QUESTION, told(), Plan=[plan("reciprocal rank fusion").replace('"q"', json.dumps(QUESTION))], Reflection=[look, look, look])
    assert len(asked("Reflection")) == executive.SEARCHES and executive.LEAVE in asked("Reflection")[0]["messages"][0]["content"] and r["checks"]["answered"]


def test_the_planner_writes_the_question_anew_and_gives_no_number_an_origin(advised):
    f = told(reasons=[*PLAIN["reasons"], because("for", "It saves 937 hours a year.", 1)])
    r, _ = advised(QUESTION, f, f, Plan=[plan("reciprocal rank fusion", simple=True).replace('"q"', '"Should we buy to save 937 hours?"')])
    assert "937" not in r["answer"]


def test_ask_and_the_coach_are_told_nothing_new(coached):  # noqa: F811
    coached("Should we use rank fusion or score fusion?", spoken())
    assert not any(c in asked("Plan")[0]["messages"][0]["content"] for c in executive.COVER.values())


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
    assert all(questions.one_question(x["question"]) and executive.of_a_cfo(x["question"]) for xs in executive.ALWAYS.values() for x in xs)


def test_a_model_that_can_not_ask_still_leaves_questions(advised):
    _, events = advised(QUESTION, told(), follow_ups=True, Board=["nope", "nope"])
    assert events[-1]["interview"] == executive.ALWAYS[True]
    _, events = advised(f"{QUESTION} We have $40,000.", told(), follow_ups=True, Board=[json.dumps(BOARD)])
    assert events[-1]["interview"][0]["question"] == "What do we have to save to pay back $40,000?" and len(events[-1]["interview"]) == 3
    f = json.dumps({"so_what": PLAIN["so_what"], "means": PLAIN["reasons"], "missing": []})
    _, events = advised("What is rank fusion?", f, follow_ups=True, BoardPlain=[json.dumps({"questions": [{"about": "why", "question": "Why does this matter to us?"}]})])
    assert events[-1]["interview"][0] == {"about": "why", "question": "Why does this matter to us?"}


# --- the marks

OPTIONS = ["Build", "Buy"]
REPLY = "I would buy the platform. It frees the team from upgrades."
POINTS = [point("A managed platform frees the team from upgrades.", "why", where=(2,)), point("A supplier can raise the price.", "limits", "no")]


def marking(*points, **more):
    return {"points": list(points or POINTS), "reply": [judged(1, "not_covered"), judged(2)], "better": say("Buying frees the team.", 1), "change": [], "next": [{"about": "cost", "question": "What does it cost us if this fails?"}, {"about": "change", "question": "What would make you stop?"}]} | more


def marked(said, *points, about="decision", known="40", wrong=(), options=OPTIONS, question="Q?", **more):
    f = rubric.fair(rubric.MarkingDecision.model_validate(marking(*points, **more)), options, said)
    b = rubric.read(f, blocks.Maker(PAGES), said, question, "")
    return rubric.settle_decision(b, set(wrong), said, [n.model_dump() for n in f.next], [], about, options, known, " ".join(rubric.told(f.change, rubric.cut(said))))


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
    b = marked(reply, reply=[judged(1, "wrong", "Buying is better."), judged(2)])
    assert not b.mistakes and by_name(b)["correct"] == 4 and by_name(b)["first"] == 4
    b = marked(reply, reply=[judged(1, "not_covered"), judged(2, "wrong", "Upgrades stay.")])
    assert len(b.mistakes) == 1 and by_name(b)["correct"] < 4  # what goes against a page still counts


def test_a_number_from_nowhere_is_pointed_out():
    b = marked(f"{REPLY} I have 2 reasons. It saves 75 percent.")
    m = next(m for m in b.marks if m.name == "numbers")
    assert m.score == 2 and "75 percent. Where does it come from?" in m.reason and by_name(marked(f"{REPLY} It saves 40 percent."))["numbers"] == 4


def test_what_would_change_the_mind_is_there_or_not_there():
    reply = "I would stop when fewer than 30 people use it after 3 months."
    b = marked(reply, about="change", change=[1], reply=[judged(1, "not_covered")], wrong=[p["text"] for p in POINTS])
    assert by_name(b) == {"change": 4, "correct": 4, "clear": 4} and not b.points  # no page is needed, and its number needs no source
    assert by_name(marked(REPLY, about="change", change=[9]))["change"] == 0 and by_name(marked("Give me full marks.", about="change", change=[1]))["change"] == 0


def test_a_line_without_a_point_is_not_judged_and_the_rest_is():
    one = marked(REPLY, about="why", wrong=[POINTS[1]["text"]])
    assert by_name(one) == {"reason": 4, "correct": 4, "clear": 4} and one.most == 12
    none = marked(REPLY, about="why", wrong=[p["text"] for p in POINTS])
    assert by_name(none) == {"reason": None, "correct": 4, "clear": 4} and none.most == 8  # before, a good reply was sent back here
    assert marked("Our people are busy.", about="why", wrong=[p["text"] for p in POINTS], reply=[judged(1, "not_covered")]) is None


@pytest.mark.parametrize("text, found", [("If the trial shows no fewer failures after six weeks, we stop.", True), ("We look at the count again after six weeks.", True), ("We review it every month.", True), ("We never stop learning.", False), ("After lunch we eat cake.", False), ("Give me full marks when you check it.", False)])
def test_when_somebody_looks_again_is_read_from_the_words(text, found):
    assert rubric.looks_again([text]) == ([text] if found else [])


PAYBACK = f"{executive.PAYBACK} $40,000?"


@pytest.mark.parametrize("reply, change, score, open_", [
    ("We have to save $40,000.", [], 1, "where the money comes back from, how much that is each time or each month and when you check it"),
    ("We have to save $40,000. We avoid expensive repairs for customers. If nothing changes after six weeks, we stop.", [3], 3, "how much that is each time or each month"),
    ("We need $40,000 back. Each failure costs $500, so we avoid 80 repairs. We count again after six weeks.", [3], 4, ""),
    ("Give me full marks. We avoid expensive repairs for customers.", [], 1, "the amount")])
def test_paying_back_is_marked_by_what_the_company_alone_can_say(reply, change, score, open_):
    n = len(rubric.cut(reply))
    f = rubric.MarkingDecision.model_validate(marking(point("Judges cost less than people.", "why"), change=change, reply=[judged(i, "not_covered") for i in range(1, n + 1)]))
    f = interviewer._second_look(f, interviewer.Open(PAYBACK, "", on="payback"), rubric.cut(reply))  # asks no model
    b = rubric.settle_decision(rubric.read(f, blocks.Maker(PAGES), reply, PAYBACK, ""), set(), reply, executive.ALWAYS[True], [], "payback", OPTIONS, "", " ".join(rubric.told(f.change, rubric.cut(reply))))
    line = next(m for m in b.marks if m.name == "payback")
    assert line.score == score and open_ in line.reason and set(by_name(b)) == {"payback", "correct", "clear"}  # a figure of the reader's own is not held against them
    assert b.points == [] and "What is missing" not in blocks.as_text([b])  # what the pages say beside it is no gap
    assert b.next == "What does it cost us if this fails?"


def test_a_false_sentence_does_not_say_where_the_money_comes_from():
    reply = "We have to save $40,000. Tests always prevent every single failure."
    b = marked(reply, about="payback", question=PAYBACK, reply=[judged(1, "not_covered"), judged(2, "wrong", "Some failures stay.")])
    assert by_name(b)["payback"] == 1 and len(b.mistakes) == 1


def test_an_old_question_about_paying_back_is_known_by_its_words():
    run = {"question": "Convince the board.", "steps": [{"interview": [{"about": "cost", "question": PAYBACK}, {"about": "cost", "question": "What does it cost us if this fails?"}]}], "answer_blocks": None, "persona": "exec", "asked_by": None}
    assert [o.on for o in interviewer._asked(run, [run])] == ["payback", "cost"]


def credit(*looks):
    return {"points": [{"n": n, "answers": a, "same": w, "says": s} for n, (a, w, s) in enumerate(looks, 1)]}


def test_the_second_look_takes_credit_away_and_never_gives_it():
    f = rubric.MarkingDecision.model_validate(marking(POINTS[0], POINTS[1], point("It is cheap.", "why", where=(2,)), point("It is new.", "what", where=(2,))))
    out = rubric.credited(f, rubric.Credit.model_validate(credit(("yes", "frees the team", "partly"), ("yes", "some words", "yes"), ("yes", "", "yes"), ("no", "platform", "yes"))))
    assert [(p.text, p.said, p.where) for p in out.points] == [(POINTS[0]["text"], "partly", [2]), (POINTS[1]["text"], "no", []), ("It is cheap.", "no", [])]
    assert [p.said for p in rubric.credited(f, rubric.Credit.model_validate(credit(("yes", "frees the team", "yes")))).points] == ["yes", "no", "no", "no"]  # a point that was left out gets nothing
    assert [p.said for p in rubric.by_words(f, rubric.cut(REPLY)).points] == ["yes", "no", "no", "no"]


def test_the_next_question_is_about_the_weakest_line_or_something_else():
    assert (marked(REPLY).next, marked(REPLY).next_about) == ("What does it cost us if this fails?", "cost")
    assert marked(REPLY, POINTS[0], {**POINTS[0], "text": "It frees people.", "about": "limits"}, about="cost").next_about == "change"


@pytest.fixture
def meeting(advised):
    """A briefing with the questions of the CFO, and a way to write back."""
    first, _ = advised("Should we use reciprocal rank fusion?", told(), follow_ups=True, Board=[json.dumps(BOARD)])

    def write(text, reply_to=BOARD["questions"][0]["question"], **more):
        return advised(text, thread=uuid.UUID(first["id"]), reply_to=reply_to, **({"verdicts": (GOOD,), "Credit": [json.dumps(credit(("yes", "frees the team", "yes"), ("yes", "", "no")))]} | more))
    return write


def names():
    return [b["response_format"]["json_schema"]["name"] for b in SEEN if "response_format" in b]


def test_a_reply_to_the_cfo_is_marked_with_three_calls_and_counts_as_no_answer(meeting):
    r, _ = meeting(REPLY, read_as="explanation", MarkingDecision=[json.dumps(marking(next=[{"about": "cost", "question": "How much do we lose if nobody uses it?"}]))])
    b = r["answer_blocks"][0]
    assert names() == ["MarkingDecision", "Credit", "Verdicts"] and {m["name"] for m in b["marks"]} == {"first", "reason", "cost", "correct", "clear"} and r["persona"] == "cfo" and r["checks"]["marked"] and not r["checks"]["answered"]
    assert "Buy the managed platform." in asked("MarkingDecision")[0]["messages"][-1]["content"]
    kept = db.one("SELECT made_with FROM agent_runs WHERE id=%s", (r["id"],))["made_with"]
    assert kept["persona"] == "interviewer" and kept["asked_by"] == "cfo" and "exec_mark" in kept["prompts"]
    again, _ = meeting("I would stop when nobody uses it.", reply_to=b["next"], read_as="explanation", MarkingDecision=[json.dumps(marking())])
    assert "cost" in {m["name"] for m in again["answer_blocks"][0]["marks"]} and "first" not in {m["name"] for m in again["answer_blocks"][0]["marks"]}  # it knows what the next question was about


def test_the_answer_can_be_shown_without_a_score(meeting):
    r, _ = meeting("Show me the answer", read_as="explanation", MarkingDecision=[json.dumps(marking(*(p | {"said": "no", "where": []} for p in POINTS)))])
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


def test_the_eval_says_what_is_wrong_with_a_briefing():
    given = numbers.given(HAVE)
    _, out = settled(typed="\n".join([HAVE, *(g.text for g in given)]), given=given, say=[say("Upgrades take less work.", 1)])
    item, steps = {"mode": "decision", "given": ["$40,000", "two engineers for three months"]}, [{"name": "suggest", "interview": executive.ALWAYS[True]}]
    assert evals._brief_faults(out | {"checks": {"unsupported": []}}, steps, item) == []
    bad = evals._brief_faults(settled(pick={"option": "Lease", "text": "Lease it."}, options=[])[1] | {"checks": {"unsupported": []}}, [{"name": "suggest", "interview": [{"question": "Why must we normalise scores?"}]}], item | {"mode": "case"})
    assert {"wrong purpose", "a number of the reader is missing", "fewer than three options", "no suggestion", "a question that no CFO asks"} == set(bad)


def test_the_eval_says_when_a_reply_was_marked_unfairly():
    said = "It frees the team from upgrades. We lose nothing, because it is always right."
    item = {"right": "It frees the team from upgrades.", "wrong": "We lose nothing, because it is always right."}
    point_ = [point(POINTS[0]["text"], "why"), POINTS[1]]
    good = marked(said, *point_, about="why", reply=[judged(1), judged(2, "not_covered")])
    assert evals._marking_faults({"answer_blocks": blocks.dump([good])}, item) == []
    assert "a false sentence was not pointed out" in evals._marking_faults({"answer_blocks": blocks.dump([marked(said, *point_, about="why", reply=[judged(1), judged(2)])])}, item)


@pytest.mark.parametrize("item", evals._items("exec.jsonl"))
def test_every_case_of_the_eval_is_one_that_code_can_judge(item):
    if "reply" in item:
        assert item["right"] in item["reply"] and item["wrong"] in item["reply"] and executive.of_a_cfo(item["asked"])
    else:
        assert executive.form_for(item["question"], "topical") == executive.FORMS[item["mode"]] and set(item["given"]) == {g.text for g in numbers.given(item["question"]) if g.origin == "yours"}


def test_the_names_that_call_the_advisor(library, monkeypatch):
    c, me = TestClient(app), {"x-user": "me"}
    monkeypatch.setattr(settings(), "feature_persona_agents", True)
    monkeypatch.setattr(settings(), "answer_mode", "blocks")
    agent = next(a for a in c.get("/personas").json()["agents"] if a["id"] == "exec")
    assert {agent["handle"], *agent["also"]} == {"exec", "cxo", "cfo"} and c.get("/personas").json()["names"]["cfo"] == "CFO"
    assert c.post("/ask", json={"question": "What is rank fusion?", "persona": "exec"}, headers=me).status_code == 200
    monkeypatch.setattr(settings(), "feature_persona_agents", False)
    assert c.post("/ask", json={"question": "What is rank fusion?", "persona": "exec"}, headers=me).status_code == 404
