"""The interview coach: the same passages and the same check, in a form that can be said aloud. All names and questions are invented."""
import json
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_blocks import EVIDENCE, filled, say  # noqa: F401
from test_models import REPLIES, SEEN, live, plan  # noqa: F401

from bookhound import db, evals, prompts
from bookhound.agent import ask, blocks, coach, graph, kinds, personal
from bookhound.config import settings
from bookhound.retrieval.search import Scope
from bookhound.server import app

LINES = ["Fusion adds the ranks of two lists.", "It matters because raw scores do not compare.", "Each list gives a result one over its rank.", "It costs you the size of the gap."]
NO_FAULT = json.dumps({"rows": [{"n": 1, "fits": "agrees", "why": "", "cites": []}]})
NO_PICTURE = json.dumps({"parts": [], "diagram": [], "outline": []})
LONG = "Fusion uses ranks because the raw scores of a keyword list and of a vector list differ so much that nobody can add them up."


def spoken(*lines, **more):
    return json.dumps({"headline": say("Fusion joins two lists by rank.", 1), "script": [say(x, 1) for x in lines or LINES], "points": [say("A rank can always be compared.", 1), say("A raw score can not be.", 1)], "diagram": [], "analogy": "", "mnemonic": "", "missing": []} | more)


@pytest.fixture
def coached(live, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings(), "answer_mode", "blocks")
    monkeypatch.setattr(settings(), "feature_persona_agents", True)

    def run(question, *forms, verdicts=None, long=False, follow_ups=False, thread=None, **more):
        REPLIES.update({"Plan": [plan("reciprocal rank fusion", simple=True).replace('"q"', json.dumps(question))], "Answer": list(forms),
                        "Verdicts": verdicts or [json.dumps({"verdicts": [{"claim": i, "supported": True, "reason": ""} for i in range(20)]})] * 3, "Drawing": [NO_PICTURE] * 3, "Compared": [NO_FAULT] * 3, **more})
        events = []
        return ask(question, Scope("me"), emit=events.append, persona="coach", long=long, follow_ups=follow_ups, thread_id=thread), events
    return run


def asked(name):
    return [b for b in SEEN if b.get("response_format", {}).get("json_schema", {}).get("name") == name]


def test_ask_bookhound_has_the_steps_and_the_ways_it_had():
    ways = {(e.source, e.target) for e in graph.GRAPH.get_graph().edges}
    assert ways == {("__start__", "guard"), ("guard", "author"), ("guard", "__end__"), ("author", "plan"), ("author", "__end__"), ("plan", "act"), ("act", "reflect"), ("act", "write"), ("reflect", "act"), ("reflect", "write"),
                    ("write", "verify"), ("verify", "write"), ("verify", "suggest"), ("verify", "__end__"), ("suggest", "__end__")}


def test_the_coach_adds_steps_around_the_writer_and_shares_the_others():
    ways = {(e.source, e.target) for e in graph.COACH.get_graph().edges}
    assert {("act", "brief"), ("reflect", "brief"), ("brief", "write"), ("author", "focus"), ("focus", "plan"), ("write", "illustrate"), ("illustrate", "draw"), ("draw", "shorten"), ("shorten", "verify"), ("verify", "write")} <= ways and ("write", "verify") not in ways


@pytest.mark.parametrize("question, kind, long, form", [
    ("What is rank fusion?", "definition", False, "spoken"), ("What is rank fusion?", "definition", True, "spoken_long"), ("Explain rank fusion in two minutes", "topical", False, "spoken_long"),
    ("Design a search system for a library", "topical", False, "spoken_design"), ("How would you design a cache?", "topical", True, "spoken_design"), ("Design patterns in one minute", "topical", False, "spoken"),
    ("Compare rank fusion and score fusion", "comparison", False, "spoken_versus"), ("BM25 vs vectors in two minutes", "comparison", False, "spoken_versus_long"), ("Which books cover rank fusion?", "navigational", False, "navigational")])
def test_the_form_follows_the_question(question, kind, long, form):
    assert coach.form_for(question, kind, long) == form


def test_a_question_on_the_reader_s_own_life_costs_no_model_call_and_offers_their_stories(coached):
    r, events = coached("Tell me about a time when you disagreed with a colleague", spoken())
    assert SEEN == [] and r["sources"] == [] and [b["type"] for b in r["answer_blocks"]] == ["abstain"]
    assert r["checks"]["asked_back"] and not r["checks"]["answered"] and [e["name"] for e in events if e["type"] == "step"] == ["stories"]


def test_nothing_that_talks_to_a_model_knows_the_table_of_stories():
    code = Path(coach.__file__).parents[1]
    assert not [p.name for p in code.rglob("*") if p.suffix in (".py", ".md", ".txt") and "reader_stories" in p.read_text("utf8")]


def test_a_typed_name_calls_the_coach():
    assert personal.called("@coach what is a delta?") == ("what is a delta?", "coach") and personal.called("@Coach: why?") == ("why?", "coach")
    assert personal.called("Who is the @coach here?") == ("Who is the @coach here?", "") and personal.called("@coach") == ("@coach", "") and personal.called("@coaching why?")[1] == ""


def test_what_code_counts_about_speech():
    c = coach.counts(["One two three four. Five six.", "word " * 19])
    assert (c["words"], c["sentences"], c["long"]) == (25, 3, 1) and c["average"] == 8.3 and c["seconds"] == 11
    assert coach.counts([]) == {"words": 0, "seconds": 0, "sentences": 0, "average": 0, "easy": 0, "long": 0}


def test_the_parts_of_a_design_stand_in_the_usual_order_and_an_empty_one_is_left_out():
    f = {"headline": say("Split it.", 1), "design": [{"title": "Trade-offs", "sentences": [say("It costs memory.", 1)]}, {"title": "Requirements", "sentences": [say("It must be fast.", 1), say("It must be right.", 2)]}, {"title": "Estimates", "sentences": []}]}
    made = blocks.Maker(EVIDENCE).make("spoken_design", f)
    script = made[1]
    assert [(p.title, p.start) for p in script.parts] == [("Requirements", 0), ("Trade-offs", 2)] and [s.text for s in script.sentences][0] == "It must be fast."
    assert blocks.as_text([script]) == "**Requirements**\n\nIt must be fast. It must be right.\n\n**Trade-offs**\n\nIt costs memory.\n\nSources: [1][2]"  # nothing to read out between the words
    assert blocks.refs(made) == {1, 2} and len(blocks.statements(script)) == 3 and kinds.problems("spoken_design", blocks.dump(made)) == []


def test_an_answer_to_say_aloud(coached):
    r, events = coached("How does rank fusion work?", spoken())
    assert [b["type"] for b in r["answer_blocks"]] == ["summary", "script", "markdown"] and [s["text"] for s in r["answer_blocks"][1]["sentences"]] == LINES
    assert r["checks"]["claims"] == 7 and r["checks"]["supported"] == 7 and r["checks"]["measured"]["format_compliance"] and r["checks"]["labels"]["answer_kind"] == "spoken"
    kept = db.one("SELECT made_with FROM agent_runs WHERE id=%s", (r["id"],))["made_with"]
    assert kept["persona"] == "coach" and {"coach_write", "coach_shorten", "verify"} <= set(kept["prompts"]) and "reader" not in kept and r["persona"] == "coach"
    assert "say aloud" in asked("Answer")[0]["messages"][0]["content"] and not asked("Shorten")  # no sentence was too long, so no more calls than for any answer


def test_only_long_sentences_are_asked_for_again_and_keep_their_source(coached):
    better = "Fusion uses ranks. The raw scores of a keyword list and a vector list differ."
    r, _ = coached("How does rank fusion work?", spoken(LINES[0], LONG, *LINES[1:]), Shorten=[json.dumps({"sentences": [{"n": 3, "text": better}, {"n": 2, "text": "Something else."}]})])  # the headline is said aloud too, so it is number 1
    script = r["answer_blocks"][1]["sentences"]
    assert [s["text"] for s in script] == [LINES[0], better, *LINES[1:]] and script[1]["citations"][0]["n"] == 1 and "nobody can add them" not in r["answer"] and better in r["answer"]
    assert len(asked("Shorten")) == 1 and LINES[0] not in asked("Shorten")[0]["messages"][-1]["content"]
    assert better in asked("Verdicts")[0]["messages"][-1]["content"]  # the check reads what the reader reads


@pytest.mark.parametrize("new", ["Ranks win 40 percent of the time.", "Cheese is made from milk.", LONG + " And more.", ""])
def test_a_shorter_sentence_that_says_something_else_is_not_taken(new):
    assert not coach.same_thing(new, LONG)


def test_set_phrases_are_said_in_plain_words():
    assert coach.plainly("Under the hood, fusion adds ranks.") == "Inside, fusion adds ranks." and coach.plainly("It has a sweet spot.") == "It has a best point."
    assert coach.plainly("The hood is under the box.") == "The hood is under the box."
    assert not [x for x in coach.IDIOMS.values() if coach.IDIOM.search(x)] and all(k == k.lower() for k in coach.IDIOMS)


def test_code_cuts_a_long_sentence_where_both_halves_can_stand_alone():
    x = "Fusion adds the ranks of both of the lists, but it can not see how large the gap was."
    assert coach.in_two(x) == "Fusion adds the ranks of both of the lists. But it can not see how large the gap was."
    assert coach.in_two("It is fast, but it is dear.") == "It is fast, but it is dear." and coach.in_two(LONG) == LONG


def test_what_code_can_make_easy_to_say_costs_no_model_call(coached):
    x = "Under the hood, fusion adds the ranks of both of the lists, but it can not see how large the gap was."
    r, _ = coached("How does rank fusion work?", spoken(x, *LINES))
    first = r["answer_blocks"][1]["sentences"][0]["text"]
    assert first.startswith("Inside, fusion") and ". But it" in first and first in r["answer"] and not asked("Shorten")


def test_a_model_that_can_not_shorten_costs_nothing(coached):
    r, _ = coached("How does rank fusion work?", spoken(LONG, *LINES), Shorten=["nope", "nope"])
    assert r["answer_blocks"][1]["sentences"][0]["text"] == LONG and r["checks"]["answered"]


def test_a_second_draft_is_not_shortened_again(coached):
    bad = json.dumps({"verdicts": [{"claim": i, "supported": i != 1, "reason": "no"} for i in range(20)]})
    good = json.dumps({"verdicts": [{"claim": i, "supported": True, "reason": ""} for i in range(20)]})
    coached("How does rank fusion work?", spoken(LONG, *LINES), spoken(LONG, *LINES), verdicts=[bad, good], Shorten=[json.dumps({"sentences": []})])
    assert len(asked("Shorten")) == 1 and len(asked("Answer")) == 2


def test_what_the_library_does_not_hold_is_not_made_up(coached):
    r, _ = coached("How do I prune an apple tree?", spoken(headline=say("NOT_FOUND", 1)))
    assert [b["type"] for b in r["answer_blocks"]] == ["abstain"] and not r["checks"]["answered"]


def test_the_coach_decides_the_length_and_the_reader_stays_known():
    saved = personal.Profile(about="I run a search team", length="thorough", depth="expert", how_to_answer="Use many words")
    notes = personal.compile(saved, persona="coach")
    assert "search team" in notes.write and personal.LENGTH["thorough"] not in notes.write and "many words" not in notes.write and notes.size == ""
    assert personal.compile(personal.Profile(), persona="coach") == personal.Notes()


def test_off_means_that_nothing_is_offered(library, monkeypatch):
    c, me = TestClient(app), {"x-user": "me"}
    monkeypatch.setattr(settings(), "feature_persona_agents", False)
    assert c.get("/personas").json()["agents"] == [] and c.get("/personas").json()["names"]["coach"] == "Interview coach" and c.post("/ask", json={"question": "What is rank fusion?", "persona": "coach"}, headers=me).status_code == 404
    monkeypatch.setattr(settings(), "feature_persona_agents", True)
    assert [a["id"] for a in c.get("/personas").json()["agents"]] == ["coach", "exec"] and c.post("/ask", json={"question": "What is rank fusion?", "persona": "poet"}, headers=me).status_code == 422
    monkeypatch.setattr(settings(), "answer_mode", "prose")
    assert c.get("/personas").json()["agents"] == []


def test_every_agent_in_the_list_can_be_called_and_has_a_name():
    from bookhound import provenance
    for a in personal.AGENTS:
        assert a["id"] in personal.PERSONAS and a["id"] in graph.GRAPHS and a["name"] and a["about"]
        assert set(a["personas"]) <= personal.WRITERS.keys() and set(a["personas"]) <= provenance.PERSONAS.keys() and [t["value"] for t in a["talk"]] in ([], ["short", "long"])
        assert all(personal.called(f"@{h} why does it work?") == ("why does it work?", a["id"]) for h in (a["handle"], *a.get("also", ())))


def test_without_a_model_the_coach_gives_the_usual_answer(library):
    r = ask("What is reciprocal rank fusion?", Scope("me"), persona="coach")
    assert r["checks"]["answered"] and [b["type"] for b in r["answer_blocks"]] == ["markdown"]


def test_every_kind_has_instructions_that_exist():
    assert {k.prompt for k in kinds.KINDS.values()} <= set(prompts.CURRENT)


def test_the_eval_of_the_coach_says_what_is_wrong_with_an_answer(coached, monkeypatch):
    monkeypatch.setattr(evals, "_items", lambda _: [{"question": "How does rank fusion work?", "long": False, "answerable": True}])
    before = db.one("SELECT count(*) AS n FROM agent_runs")["n"]
    REPLIES.update({"Plan": [plan("reciprocal rank fusion", simple=True)], "Answer": [spoken()], "Drawing": [NO_PICTURE], "Exercise": ["{}"] * 4,
                    "Verdicts": [json.dumps({"verdicts": [{"claim": i, "supported": True, "reason": ""} for i in range(20)]})]})
    r = evals.coached()
    assert r["suite"] == "coach" and r["metrics"]["passed"] == 0 and "no question to practise" in r["failures"][0]["cause"] and "coach_write" in r["config"]["made_with"]["prompts"]
    assert db.one("SELECT count(*) AS n FROM agent_runs")["n"] == before  # nothing is kept
    assert evals._spoken_faults({"answer_blocks": [], "checks": {"unsupported": []}}, [], False) == ["nothing to say aloud"]


# --- diagrams

def arrow(source, label, target, *cites):
    return {"source": source, "label": label, "target": target, "cites": list(cites or (1,))}


FLOW = [arrow("Keyword search", "gives ranks to", "Fusion"), arrow("Vector search", "gives ranks to", "fusion"), arrow("Fusion", "sends its list to", "Reranker")]


def drawn(*arrows):
    return blocks.Maker(EVIDENCE).diagram(list(arrows))


def test_arrows_become_a_diagram_with_an_outline():
    d = drawn(*FLOW)
    assert [(a.source, a.target) for a in d.arrows] == [("Keyword search", "Fusion"), ("Vector search", "Fusion"), ("Fusion", "Reranker")]  # one part, however its name was typed
    assert [s.text for s in blocks.statements(d)][0] == "Keyword search gives ranks to Fusion." and blocks.refs([d]) == {1}
    assert blocks.as_text([d]).startswith("**How it fits together**\n\n- Keyword search gives ranks to Fusion [1].\n")


@pytest.mark.parametrize("bad", [
    arrow("A part with far too many words", "feeds", "Fusion"), arrow("Index", "does a great many things to", "Fusion"), arrow("Index", "feeds", "Fusion", 9), arrow("Fusion", "feeds", "fusion"), arrow("", "feeds", "Fusion"),
    arrow("Index", "[1]", "Fusion"), arrow("NOT_FOUND", "feeds", "Fusion"), arrow("keyword Search", "also feeds", "Fusion"), arrow("Moon", "circles", "Earth"), {"source": "Index", "label": "fe"}, "x"])
def test_an_arrow_that_breaks_a_limit_is_left_out(bad):
    assert drawn(*FLOW, bad) == drawn(*FLOW)


@pytest.mark.parametrize("label, fine", [("feeds", True), ("sends its list to", True), ("is merged with", True), ("also feeds", True), ("misses exact names", False), ("combines results", False)])
def test_an_arrow_of_the_coach_reads_as_one_sentence(label, fine):
    assert blocks.reads_as_one(label) == fine
    made = blocks.Maker(EVIDENCE).make("spoken", json.loads(spoken(diagram=[arrow("Index", label, "Fusion"), *FLOW])))
    assert len(next(b for b in made if b.type == "diagram").arrows) == (4 if fine else 3)


def test_the_limits_of_a_diagram():
    assert drawn(FLOW[0]) is None and drawn() is None and blocks.Maker(EVIDENCE).diagram(None) is None  # one arrow is a sentence
    star = drawn(*(arrow(f"Shard {i}", "feeds", "Merger") for i in range(12)))
    assert len({x for a in star.arrows for x in (a.source, a.target)}) == blocks.MAX_NODES
    d = drawn(arrow('Index"] click x', "<b>feeds</b> `now`", "Fusion;"), *FLOW)
    assert len(d.arrows) == 4
    assert not set('"[]<>`;') & set("".join(a.source + a.label + a.target for a in d.arrows))


def test_without_the_arrow_between_only_the_larger_part_is_left():
    d = drawn(arrow("A one", "feeds", "B two"), arrow("B two", "feeds", "C three"), arrow("C three", "feeds", "D four"), arrow("D four", "feeds", "E five"))
    left, = blocks.withdraw([d], {"C three feeds D four."})
    assert [a.source for a in left.arrows] == ["A one", "B two"]
    assert blocks.withdraw([drawn(*FLOW[:2])], {"Vector search gives ranks to Fusion."}) == []


def test_an_arrow_that_no_passage_backs_goes_without_a_second_draft(coached):
    at = 1 + len(LINES) + 2  # after the headline and the script, the last of three arrows
    r, _ = coached("How does rank fusion work?", spoken(diagram=FLOW), verdicts=[json.dumps({"verdicts": [{"claim": i, "supported": i != at, "reason": "no"} for i in range(20)]})])
    c, d = r["checks"], next(b for b in r["answer_blocks"] if b["type"] == "diagram")
    assert len(d["arrows"]) == 2 and "Reranker" not in r["answer"] and "Vector search gives ranks" in r["answer"]
    assert len(asked("Answer")) == 1 and c["unsupported"] == [] and c["claims"] == c["supported"] == 9
    assert [(w["text"], w["of"]) for w in c["withdrawn"]] == [("Fusion sends its list to Reranker.", "diagram")] and "cells_withdrawn" not in c["measured"]  # that one is about tables


def test_two_things_side_by_side_have_their_table_and_are_not_drawn_in_a_second_call(coached):
    cell = lambda thing, text: {"of": thing, **say(text, 1)}  # noqa: E731
    f = json.loads(spoken()) | {"table": {"rows": [{"aspect": "Input", "cells": [cell("Rank fusion", "Ranks"), cell("Score fusion", "Raw scores")]}]}}
    r, _ = coached("Compare rank fusion and score fusion", json.dumps(f))
    assert [b["type"] for b in r["answer_blocks"]] == ["summary", "script", "compare_table", "markdown"] and "diagram" in json.dumps(asked("Answer")[0]["response_format"]) and not asked("Drawing")


@pytest.mark.parametrize("question, kind, picture", [("How does rank fusion work?", "spoken", True), ("What are the stages of an indexing pipeline?", "spoken", True), ("Why is rank fusion better than one list?", "spoken", True), ("Design a cache", "spoken_design", True), ("BM25 vs vectors", "spoken_versus", True),
                                                     ("What is a rank?", "spoken", False), ("Why do teams test?", "spoken", False)])
def test_which_questions_need_a_picture(question, kind, picture):
    assert coach.needs_picture(question, kind) == picture


def drawing(monkeypatch, form, picture=True):
    """The step that draws, without a server and without a database."""
    monkeypatch.setattr(coach.models, "is_offline", lambda: False)
    monkeypatch.setattr(coach.nodes, "_step", lambda *a, **k: None)
    monkeypatch.setattr(coach, "get_stream_writer", lambda: lambda e: None)
    calls = []
    monkeypatch.setattr(coach.models, "ask_json", lambda purpose, schema, *a: calls.append(purpose) or schema.model_validate({"parts": []} | form))
    made = blocks.Maker(EVIDENCE).make("spoken", json.loads(spoken()))
    s = {"question": "How does fusion work?", "kind": "spoken", "picture": picture, "started": coach.time.monotonic(), "evidence": EVIDENCE, "answer_blocks": blocks.dump(made), "answer": blocks.as_text(made), "draft": blocks.as_text(made)}
    return s | coach.draw(s), calls


def test_a_missing_picture_is_drawn_once_and_checked_like_the_rest(monkeypatch):
    s, calls = drawing(monkeypatch, {"diagram": FLOW, "outline": []})
    assert calls == ["coach_draw"] and [b["type"] for b in s["answer_blocks"]] == ["summary", "script", "diagram", "markdown"] and s["answer"] == blocks.as_text(blocks.read(s["answer_blocks"]))
    assert "Keyword search gives ranks to Fusion." in [c["text"] for c in coach.nodes._claims(s)] and coach.draw(s) == {}


def test_without_arrows_that_hang_together_the_same_is_told_in_steps(monkeypatch):
    steps = [say("Each list gives ranks.", 1), say("Fusion adds them.", 1), {"text": "Nobody says this.", "cites": [9]}]
    s, _ = drawing(monkeypatch, {"diagram": FLOW[:1], "outline": steps})
    assert [b["type"] for b in s["answer_blocks"]] == ["summary", "script", "steps", "markdown"] and len(s["answer_blocks"][2]["items"]) == 2
    s, _ = drawing(monkeypatch, {"diagram": [], "outline": []})
    assert s["drawn"] and len(s["answer_blocks"]) == 3


def test_an_analogy_says_that_no_page_backs_it_and_is_never_counted():
    f = json.loads(spoken(analogy="Think of two friends who each rank the same films.", mnemonic="Ranks add, scores do not"))
    made = blocks.Maker(EVIDENCE).make("spoken", f)
    aid = next(b for b in made if b.type == "aid")
    assert blocks.statements(aid) == [] and blocks.REMEMBER in blocks.as_text(made) and not blocks.refs([aid]) and not [c for c in coach.nodes._claims({"answer_blocks": blocks.dump(made)}) if "friends" in c["text"]]
    assert blocks.Maker(EVIDENCE).aid({"analogy": "Think of 3 lists.", "mnemonic": "The book says ranks"}) is None and blocks.Maker(EVIDENCE).aid({"analogy": "word " * 40, "mnemonic": ""}) is None


def test_the_other_length_is_written_from_the_same_pages(coached):
    short, _ = coached("How does rank fusion work?", spoken())
    beats = [{"title": t, "sentences": [say(f"{t} is one thing to say.", 1), say(f"{t} is said in two parts.", 1)]} for t in ("Intuition", "Mechanism", "Trade-offs")]
    long = json.dumps({k: v for k, v in json.loads(spoken()).items() if k != "script"} | {"beats": beats})
    SEEN.clear()
    r, _ = coached("How does rank fusion work?", long, long=True, follow_ups=True, thread=uuid.UUID(short["id"]))
    assert not asked("Plan") and not asked("Exercise") and [p["title"] for p in r["answer_blocks"][1]["parts"]] == ["Intuition", "Mechanism", "Trade-offs"]
    assert {(x["document_id"], x["page"]) for x in r["sources"]} == {(x["document_id"], x["page"]) for x in short["sources"]} and next(x for x in r["steps"] if x["name"] == "plan")["again"]
