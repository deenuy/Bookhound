"""Evals, component by component, then end to end. Every run is stored so a change can be compared with the last one.

Golden questions live in golden.jsonl: {question, document, page, answerable, reviewed}.
`document` is a title, so the file survives a rebuilt database. An unanswerable question has no document.
Questions that the owner approved on the review page join them from the table examples, and are shown by number, because everyone can open the results.
The files in ai/evals are about the sample library. Questions and claims from a real library go to DATA_DIR/evals,
which wins when it exists, because text from someone's books does not belong in this repository. docs/EVALS-GUIDE.md has the method.
"""
import hashlib
import json
import math
import random
import re
import statistics
import time
from collections import Counter
from datetime import date
from pathlib import Path

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from . import db, prompts, provenance, tracing
from .agent import ask, authors, blocks, coach, executive, illustration, interviewer, kinds, nodes, rubric
from .agent.personal import Notes
from .config import settings
from .ingestion.check import check
from .ingestion.identify import BOILERPLATE, COVER, PEOPLE, from_name
from .llm import decide, models, offline
from .retrieval import diagnose, recommend
from .retrieval.search import Scope, search_library, search_passages
from .stats import interval, of_groups

SAMPLES = Path(__file__).resolve().parents[1] / "evals"
USER = "eval"
ENOUGH = 30  # human labels of each kind, below which a rate says little about the checker
DEEP = 30    # how far down a page is looked for when it is not among the first results


def own_file(name: str) -> Path:
    return settings().data_dir.expanduser() / "evals" / name


def _items(name: str) -> list[dict]:
    path = own_file(name) if own_file(name).exists() else SAMPLES / name
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def _append(name: str, items: list[dict]) -> int:
    path = own_file(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.writelines(json.dumps(i, ensure_ascii=False) + "\n" for i in items)
    return len(items)


def load_golden(include_unreviewed: bool = False) -> list[dict]:
    return [i for i in _items("golden.jsonl") if i.get("reviewed") or include_unreviewed] + approved()[0]


def approved() -> tuple[list[dict], int]:
    """The test questions from the review page, and how many had to be left out because a book of theirs is gone or not open to everyone."""
    found, open_ = [], {d["sha256"]: d for d in db.rows("SELECT d.sha256, d.id, d.title FROM documents d JOIN collections k ON k.name=d.collection WHERE d.stage='ready' AND k.ai_enabled AND k.members='{}'")}
    asked = db.rows("SELECT id, question, answerable, book, pages, half FROM examples WHERE status='approved' ORDER BY id")
    for e in asked:
        if any(f not in open_ for f in (*([e["book"]] if e["book"] else []), *(p["file"] for p in e["pages"]))):
            continue
        right = [[open_[p["file"]]["title"], p["page"]] for p in e["pages"]]
        found.append({"question": e["question"], "answerable": e["answerable"] != "no", "document": right[0][0] if right else None, "page": right[0][1] if right else None, "right": right, "reviewed": True,
                      "shown": f"{'Held out question' if e['half'] == 'held_out' else 'Test question'} {e['id']}", "held_out": e["half"] == "held_out", "book": open_[e["book"]]["id"] if e["book"] else None})
    return found, len(asked) - len(found)


def _shown(g: dict) -> str:
    return g.get("shown") or g["question"]


def _right(g: dict) -> list:
    return g.get("right") or [[g["document"], g["page"]]]


def _save(suite: str, metrics: dict, failures: list, scores: dict | None = None, cases: list[dict] = (), **config) -> dict:
    """`scores` are the figures that also have a name in measures.SCORES. `cases` is the result of each question, so that two runs can be lined up."""
    s = settings()
    reader, persona = config.pop("reader", ""), config.pop("persona", "")
    config |= {"made_with": provenance.made_with(persona) | ({"reader": reader} if reader else {})}
    config |= {"embed": s.embed_name, "chat": "offline" if models.is_offline() else s.chat_model, "rerank": s.rerank_model}
    db.rows("INSERT INTO eval_runs (suite, config, metrics, failures, cases) VALUES (%s,%s,%s,%s,%s)", (suite, Jsonb(config), Jsonb(metrics), Jsonb(failures), Jsonb(list(cases))))
    with tracing.trace(f"eval: {suite}", "evaluator", input=config, output=metrics):
        for name, value in metrics.items():
            for part, v in value.items() if isinstance(value, dict) else [("", value)]:
                if isinstance(v, bool | int | float):
                    tracing.score(f"{suite}: {name} {part}".strip(), v)
        for name, value in (scores or {}).items():
            tracing.score(name, value)
    tracing.flush()
    return {"suite": suite, "config": config, "metrics": metrics, "failures": failures}


def _hit(p, g: dict) -> bool:
    return [p.title, p.page] in _right(g)


def retrieval(k: int = 10, include_unreviewed: bool = False) -> dict:
    """Each retriever alone and combined, on the same questions. A hit is the right page of the right document."""
    golden = [g for g in load_golden(include_unreviewed) if g.get("document")]
    metrics, failures, by_mode = {}, [], {}
    for mode in ("keyword", "meaning", "hybrid"):
        ranks, ms, deep = [], [], []
        for g in golden:
            t = time.perf_counter()
            scope = Scope(USER, document_id=g.get("book"))
            hits = search_passages(g["question"], scope, k=k, mode=mode)
            ms.append((time.perf_counter() - t) * 1000)
            rank = next((r for r, p in enumerate(hits, 1) if _hit(p, g)), None)
            ranks.append(rank)
            # A miss is looked for further down, outside the timing: just below the first page and nowhere at all are different faults.
            deep.append(rank or next((r for r, p in enumerate(search_passages(g["question"], scope, k=DEEP, mode=mode), 1) if _hit(p, g)), None))
            if rank is None and mode == "hybrid" and not g.get("held_out"):
                failures.append({"question": _shown(g), "rank": deep[-1], "expected": f"{g['document']} p{g['page']}", "got": [f"{p.title} p{p.page}" for p in hits[:3]]})
        by_mode[mode], places = ranks, deep
        n = max(len(ranks), 1)
        metrics[mode] = {"recall@1": sum(r == 1 for r in ranks) / n, "recall@5": sum(r is not None and r <= 5 for r in ranks) / n,
                         f"recall@{k}": sum(r is not None for r in ranks) / n, "recall@20": sum(r is not None and r <= 20 for r in deep) / n, "mrr": sum(1 / r for r in ranks if r) / n,
                         f"ndcg@{k}": sum(1 / math.log2(r + 1) for r in ranks if r) / n,
                         "p50_ms": statistics.median(ms or [0]), "p95_ms": sorted(ms or [0])[int(len(ms) * 0.95) - 1 if len(ms) > 1 else 0]}
        metrics[mode] = {a: round(b, 3) for a, b in metrics[mode].items()}
    # An average can rise while some questions get worse. Those are the ones a user will report.
    moves = [(_shown(g), k_ or k + 1, h or k + 1) for g, k_, h in zip(golden, by_mode["keyword"], by_mode["hybrid"])]
    helped = [q for q, old, new in moves if new < old]
    hurt = [{"question": q, "keyword rank": old, "hybrid rank": new} for q, old, new in moves if new > old and not q.startswith("Held out question ")]
    found = sum(r is not None and r <= 5 for r in by_mode["hybrid"])
    first, further = sum(r == 1 for r in by_mode["hybrid"]), sum(r is not None and r <= 20 for r in places)  # hybrid is the last of the three
    ranges = {"recall@1": interval(first, len(golden)), "recall@5": interval(found, len(golden)), "recall@20": interval(further, len(golden)),
              "mrr": of_groups([(1 / r if r else 0, 1) for r in by_mode["hybrid"]]), f"ndcg@{k}": of_groups([(1 / math.log2(r + 1) if r else 0, 1) for r in by_mode["hybrid"]])}
    h = metrics["hybrid"]
    named = {"recall_at_20": h["recall@20"], "mrr": h["mrr"]} | ({"ndcg_at_10": h["ndcg@10"]} if k == 10 else {})
    return _save("retrieval", metrics, failures, scores=named if golden else None, cases=[{"question": _shown(g), "passed": [r is not None and r <= 5], "rank": r} for g, r in zip(golden, by_mode["hybrid"])],
                 set=provenance.questions(golden), questions=len(golden), helped=len(helped), hurt=hurt, range=ranges, left_out=approved()[1], unreviewed=include_unreviewed)


def answers(include_unreviewed: bool = False, times: int = 1, notes: Notes = Notes()) -> dict:
    """Runs the agent and blames each failure on the first component that broke. That column decides what to fix next.
    The same question can go right once and wrong the next time, so a comparison of two versions needs `times` of 3 or more."""
    failures, rows, golden, passed, causes = [], [], load_golden(include_unreviewed), {}, Counter()
    for g in golden * times:
        r = ask(g["question"], Scope(USER, document_id=g.get("book")), notes=notes)
        answered, c = r["checks"]["answered"], r["checks"]
        row = {"question": _shown(g), "answerable": g["answerable"], "answered": answered, "latency": r["latency_ms"], "claims": c["claims"], "supported": c.get("supported", 0), "form": c.get("measured", {}).get("format_compliance")}
        cause = None
        if not g["answerable"]:
            cause = "should have declined" if answered else None
        elif c.get("outside"):  # turned away before anything was searched
            row["found_right_page"] = row["cited_right_page"] = False
            cause = "guard"
        else:
            row["found_right_page"] = in_evidence = any([s["title"], s["page"]] in _right(g) for s in r["sources"])
            row["cited_right_page"] = any(s["cited"] and [s["title"], s["page"]] in _right(g) for s in r["sources"])
            if not row["cited_right_page"]:
                exists = db.one("SELECT 1 AS x FROM chunks c JOIN documents d ON d.id=c.document_id WHERE d.title=%s AND c.page_no=%s LIMIT 1", (g["document"], g["page"]))
                cause = "extraction" if not exists else "retrieval" if not in_evidence else "writing"
            elif c["unsupported"]:
                cause = "unsupported statement"
        tracing.score("eval: passed", cause is None, r["id"])  # on the trace of this answer, so a failure can be opened step by step
        tracing.score("task_success", cause is None, r["id"])
        if g["answerable"]:
            tracing.score("false_refusal", not answered, r["id"])
        passed.setdefault(_shown(g), []).append(cause is None)
        causes.update([cause] if cause else [])
        if cause and not g.get("held_out"):  # a held out question that was looked at to repair something is not held out any more
            failures.append({"question": _shown(g), "cause": cause, "run": r["id"], "answer": r["answer"][:300]})
        rows.append(row)
    yes, no = [r for r in rows if r["answerable"]], [r for r in rows if not r["answerable"]]
    claims = sum(r["claims"] for r in rows)
    metrics = {"finds the right page": _rate(yes, "found_right_page"), "cites the right page": _rate(yes, "cited_right_page"), "statements supported": round(sum(r["supported"] for r in rows) / claims, 3) if claims else None,
               "format compliance": _rate([r for r in rows if r["form"] is not None], "form"),
               "declines when it should": round(sum(not r["answered"] for r in no) / len(no), 3) if no else None,
               "refuses when it should not": round(sum(not r["answered"] for r in yes) / len(yes), 3) if yes else None,
               "p50_ms": statistics.median([r["latency"] for r in rows] or [0]), "failure causes": dict(causes)}
    if held := [p for q, p in passed.items() if q.startswith("Held out question ")]:
        metrics["held out questions passed"] = round(sum(map(sum, held)) / sum(map(len, held)), 3)
    # A question that is asked three times is still one question, so whole questions are drawn again and the range does not shrink with `times`.
    def sure(rows: list[dict], good) -> list[float] | None:
        asked: dict[str, list[bool]] = {}
        for r in rows:
            asked.setdefault(r["question"], []).append(bool(good(r)))
        return of_groups([(sum(a), len(a)) for a in asked.values()]) if times > 1 else interval(sum(map(sum, asked.values())), len(rows))
    ranges = {"cites the right page": sure(yes, lambda r: r["cited_right_page"]), "declines when it should": sure(no, lambda r: not r["answered"]), "refuses when it should not": sure(yes, lambda r: not r["answered"])}
    return _save("answers", metrics, failures, cases=[{"question": q, "passed": p} for q, p in passed.items()], set=provenance.questions(golden), times=times, left_out=approved()[1], questions=len(golden), answers=len(rows), answerable=len({r["question"] for r in yes}), range=ranges, unreviewed=include_unreviewed, reader=notes.mark, prompts={n: prompts.label(n) for n in ("plan", "reflect", "write", "verify") if not models.is_offline()})


SPOKEN = {False: (15, 50), True: (60, 170)}  # seconds that an answer may take to say, short and long, with some room on both sides


GENERAL = set(offline.terms("search question answer use find work system"))  # words that say nothing about which topic a sentence is on


def _headline_faults(question: str, headline: str, after: str = "") -> list[str]:
    """Whether the first sentence is about this question: it gives a reason to a why, shares a word with what was asked, and does not go on about the question before."""
    now, then, said = (set(offline.terms(x)) - GENERAL for x in (question, after, headline))
    return [why for why, found in (("the headline gives no reason", coach.asks(question, "") in ("why", "better") and not REASON.search(headline)), ("the headline is about something else", not said & now),
                                   ("the headline is about the question before", bool(said & (then - now)))) if found]


# "It misses exact names" gives a reason as well as "because" does. A definition has neither.
REASON = re.compile(r"\b(?:because|since|so|avoids?|prevents?|lets?|keeps?|misses|miss|can(?:not| not|['’]t)|does not|do not|both|without|instead|while|more|better|less|fewer)\b", re.I)


def _spoken_faults(r: dict, steps: list[dict], long: bool, question: str = "", after: str = "") -> list[str]:
    """What code can hold against an answer of the coach. Whether it is right is asked by eval answers, on the same search and the same check."""
    made = {b["type"]: b for b in r["answer_blocks"] or []}
    if not (script := made.get("script")):
        return ["nothing to say aloud"]
    texts = [s["text"] for s in script["sentences"]]
    n, (least, most) = coach.counts(texts, coach.EASY), SPOKEN[long]
    set_ = next((s for s in steps if s["name"] == "suggest"), {})
    drawn, own = made.keys() & {"diagram", "steps", "compare_table"}, illustration.own_numbers(question)
    return [why for why, found in (("too short", n["seconds"] < least), ("too long", n["seconds"] > most), ("a sentence too long for one breath", n["long"] > 0), ("a set phrase", any(coach.IDIOM.search(t) for t in texts)),
                                   ("a number of a source inside the words", any(blocks.NUMBERS.search(t) for t in texts)), ("unsupported statement", bool(r["checks"]["unsupported"])),
                                   ("no picture of how it works", bool(question) and coach.needs_picture(question, coach.form_for(question, kinds.of(question, question, None), long)) and not drawn),
                                   ("the reader's own example is missing", bool(own) and len(made.get("illustration", {}).get("yours", [])) < len(own)),
                                   ("no question to practise", not set_.get("exercise") and not set_.get("interview"))) if found] + (_headline_faults(question, made["summary"]["sentences"][0]["text"], after) if question and "summary" in made else [])


def _marked_faults(i: dict, r: dict) -> list[str]:
    """What code can hold against the marks of a reply: a true one that is called wrong, a false one that is not, and a table that was read and not seen."""
    b = next((b for b in r["answer_blocks"] or [] if b["type"] == "marks"), None)
    if not b:
        return ["no marks"]
    data, against = next((m.get("score") for m in b["marks"] if m["name"] == "data"), None), bool(b["mistakes"] or b["doubts"])
    return [why for why, found in (("a true reply was called wrong", against and not i.get("wrong")), ("a false sentence was not found", bool(i.get("wrong")) and not against), ("the reader used the table and it was not seen", bool(i.get("exercise")) and data != rubric.MOST),
                                   ("the next question is answered already", bool(b.get("next")) and rubric.answered({"question": b["next"], "about": ""}, blocks.read([b])[0]))) if found]


def coached() -> dict:
    """The interview coach on its own questions, from coach.jsonl: is there something to say, in the time and in short sentences, is all of it backed, does the first sentence answer this question,
    are the picture and the reader's own example there, and does a question to practise follow? A row with a `reply` is marked in place of that. `after` is the question before, on another topic. Nothing is kept with the conversations."""
    items, rows, failures, cases, replies = _items("coach.jsonl"), [], [], [], []
    for i in items:
        events: list[dict] = []
        if "reply" in i:
            r = ask(i["reply"], Scope(USER), read_as="explanation", practised=interviewer.Open(i["question"], i["question"], i.get("exercise")), keep=False)
            wrong = _marked_faults(i, r)
            cases.append({"question": f"{i['question']} (a reply{' with a fault' if i.get('wrong') else ''})", "passed": [not wrong]})
            replies.append(not wrong)
            failures += [{"question": cases[-1]["question"], "cause": ", ".join(wrong)}] if wrong else []
            continue
        before = i.get("after")
        r = ask(i["question"], Scope(USER), emit=events.append, persona="coach", long=i["long"], follow_ups=True, keep=False, history=[before] if before else [])
        steps = [e for e in events if e["type"] == "step"]
        wrong = _spoken_faults(r, steps, i["long"], i["question"], before["question"] if before else "") if i["answerable"] and r["checks"]["answered"] else ["refused"] if i["answerable"] else ["should have declined"] if r["checks"]["answered"] else []
        rows.append({"wrong": wrong, "answered": r["checks"]["answered"], "claims": r["checks"]["claims"], "supported": r["checks"].get("supported", 0), "data": any(s.get("exercise") for s in steps), "ms": r["latency_ms"]})
        cases.append({"question": f"{i['question']}{' (two minutes)' if i['long'] else ''}", "passed": [not wrong]})
        failures += [{"question": cases[-1]["question"], "cause": ", ".join(wrong)}] if wrong else []
    claims, spoke = sum(x["claims"] for x in rows), [x for x in rows if x["answered"]]
    metrics = {"passed": round((sum(not x["wrong"] for x in rows) + sum(replies)) / len(items), 3), "replies marked as they should be": round(sum(replies) / len(replies), 3) if replies else None, "statements supported": round(sum(x["supported"] for x in rows) / claims, 3) if claims else None,
               "with made-up data to practise on": _rate(spoke, "data") if spoke else None, "p50_ms": statistics.median(x["ms"] for x in rows), "failure causes": dict(Counter(w for x in rows for w in x["wrong"]))}
    return _save("coach", metrics, failures, cases=cases, persona="coach", set=provenance.questions(items), questions=len(items))


LINES_TO_SAY = (3, 6)  # for a meeting, with the decision first


def _brief_faults(r: dict, steps: list[dict], i: dict) -> list[str]:
    """What code can hold against a briefing: how it is built and where its numbers come from, never its wording."""
    made = blocks.read(r["answer_blocks"])
    if not (b := next((x for x in made if x.type == "brief"), None)):
        return ["no briefing"]
    table, decides = next((x for x in made if x.type == "compare_table"), None), i["mode"] in ("decision", "case")
    has, p = {g.text for g in b.given if g.origin == "yours"}, b.pick
    said = [x for x in [p and p.opening, *(s.text for s in b.say), p and p.closing] if x]
    asks = [q["question"] for s in steps if s["name"] == "suggest" for q in s.get("interview") or []]
    left_out = sum(c.text == "Not covered" for row in table.rows for c in row[1:]) if table else 0
    return [why for why, found in (("wrong purpose", b.mode != i["mode"]), ("a number of the reader is missing", bool(set(i["given"]) - has)), ("a cost before what it brings", b.mode == "case" and bool(b.reasons) and b.reasons[0].side == "against"),
                                   ("fewer than three options", decides and (not table or len(table.columns) < 4)), ("more than half of the options left open", bool(table) and left_out * 2 > len(table.rows) * (len(table.columns) - 3)),
                                   ("no suggestion", decides and not p), ("a suggestion without a way to tell whether it worked", bool(p) and not p.measures), ("no picture", bool(p) and not any(x.type == "diagram" for x in made)),
                                   ("too little to say", bool(p) and len(said) < LINES_TO_SAY[0]), ("a line too long to say", any(len(x.split()) > coach.LONG for x in said)),
                                   ("asks for something technical", any(blocks.TECHNICAL.search(n) and not blocks.COSTS.search(n) for n in b.needs)),
                                   ("no question of the CFO", not asks), ("a question that no CFO asks", any(not executive.of_a_cfo(q) for q in asks)), ("unsupported statement", bool(r["checks"]["unsupported"]))) if found]


def _marking_faults(r: dict, i: dict) -> list[str]:
    """Whether a reply with one false sentence was marked fairly: the true part counts, and the false one is quoted as it was written."""
    if not (b := next((x for x in blocks.read(r["answer_blocks"]) if x.type == "marks"), None)):
        return ["not marked"]
    pointed, correct = [*(m.said for m in b.mistakes), *b.doubts], next((m.score for m in b.marks if m.name == "correct"), None)
    return [why for why, found in (("the true part earned nothing", not correct), ("a true sentence was called wrong", i["right"] in pointed), ("a false sentence was not pointed out", bool(i["wrong"]) and i["wrong"] not in pointed),
                                   ("full marks for a false sentence", bool(i["wrong"]) and correct == 4), ("a question that no CFO asks", bool(b.next) and not executive.of_a_cfo(b.next))) if found]


def advised() -> dict:
    """The executive advisor on its own questions, from exec.jsonl: is a briefing built to decide something, does it use what the reader has, and is a reply to the CFO marked fairly?
    Nothing is kept with the conversations."""
    items, rows, failures, cases = _items("exec.jsonl"), [], [], []
    for i in items:
        events: list[dict] = []
        if "reply" in i:
            waits = interviewer.Open(i["asked"], i["about"], by="exec", on=i["on"], brief={"mode": "decision", "options": [], "text": i["about"], "typed": i["about"]})
            r = ask(i["reply"], Scope(USER), emit=events.append, persona="exec", read_as="explanation", practised=waits, keep=False)
            wrong = _marking_faults(r, i)
        else:
            r = ask(i["question"], Scope(USER), emit=events.append, persona="exec", follow_ups=True, keep=False)
            wrong = _brief_faults(r, [e for e in events if e["type"] == "step"], i) if i["answerable"] and r["checks"]["answered"] else ["refused"] if i["answerable"] else ["should have declined"] if r["checks"]["answered"] else []
        first = next((e.get("ms") for e in events if e["type"] == "step" and e["name"] == "write"), None)
        rows.append({"wrong": wrong, "reply": "reply" in i, "claims": r["checks"]["claims"], "supported": r["checks"].get("supported", 0), "ms": r["latency_ms"], "first": first})
        cases.append({"question": i.get("reply") or i["question"], "passed": [not wrong]})
        failures += [{"question": cases[-1]["question"], "cause": ", ".join(wrong)}] if wrong else []
    briefs, replies = [x for x in rows if not x["reply"]], [x for x in rows if x["reply"]]
    share = lambda xs: round(sum(not x["wrong"] for x in xs) / len(xs), 3) if xs else None  # noqa: E731
    middle = lambda xs, k: statistics.median(v) if (v := [x[k] for x in xs if x[k] is not None]) else None  # noqa: E731
    claims = sum(x["claims"] for x in briefs)
    metrics = {"passed": share(rows), "briefings passed": share(briefs), "replies marked fairly": share(replies), "statements supported": round(sum(x["supported"] for x in briefs) / claims, 3) if claims else None,
               "p50_ms": middle(briefs, "ms"), "p50_ms until it is written": middle(briefs, "first"), "p50_ms of a reply": middle(replies, "ms"), "failure causes": dict(Counter(w for x in rows for w in x["wrong"]))}
    return _save("exec", metrics, failures, cases=cases, persona="exec", set=provenance.questions([{**i, "question": i.get("question") or i["reply"]} for i in items]), questions=len(items))


def compare(suite: str) -> dict | None:
    """The last two runs of a suite, question by question. None when there are no two that can be compared.

    An average moves by itself between two runs of the same version, so it decides nothing here. Counted is each question that passed in most runs
    before and fails in most now, and the other way round. A person decides."""
    runs = db.rows("SELECT id, config, cases, created_at FROM eval_runs WHERE suite=%s AND cases <> '[]' ORDER BY id DESC LIMIT 20", (suite,))
    if not runs:
        return None
    new = runs[0]
    old = next((r for r in runs[1:] if r["config"].get("set") == new["config"].get("set")), None)
    if not old:
        return None
    was, now = ({c["question"]: sum(c["passed"]) / len(c["passed"]) > 0.5 for c in r["cases"]} for r in (old, new))
    worse, better = [q for q in now if was[q] and not now[q]], [q for q in now if now[q] and not was[q]]
    a, b = old["config"]["made_with"], new["config"]["made_with"]
    return {"suite": suite, "questions": len(now), "times": min(r["config"].get("times", 1) for r in (old, new)), "before": old["created_at"], "now": new["created_at"], "worse": worse, "better": better,
            "passed": [sum(was.values()), sum(now.values())], "changed": sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k)), "same_library": a["library"] == b["library"], "verdict": "look" if worse else "ok"}


def _slip(word: str, rng: random.Random) -> str:
    """One typing mistake at a random place: two letters swapped, one missing, one double or one wrong. The first letter is not spared."""
    i, kind = rng.randrange(len(word) - 1), rng.choice(("swapped", "missing", "double", "wrong"))
    if kind == "swapped" and word[i] != word[i + 1]:
        return word[:i] + word[i + 1] + word[i] + word[i + 2:]
    if kind == "missing":
        return word[:i] + word[i + 1:]
    return word[:i] + (word[i] * 2 if kind == "double" else rng.choice([c for c in "abcdefghijklmnopqrstuvwxyz" if c != word[i].lower()])) + word[i + 1:]


def lookups(n: int = 200, seed: int = 1) -> dict:
    """Names and titles taken from the catalogue, typed as they are and with one slip. The right result is known, so no person and no language model has to judge.
    It says whether what is in the library can be found by its name. It says nothing about questions on a subject."""
    scope, rng = Scope(USER, for_ai=True), random.Random(seed)
    c = authors.catalogue(scope)
    people = rng.sample(sorted(c.names), min(n, len(c.names)))
    books = db.rows("""SELECT d.id, d.title FROM documents d JOIN collections k ON k.name = d.collection
                       WHERE d.stage='ready' AND d.doc_type='book' AND k.ai_enabled AND k.members = '{}' AND length(d.title) > 3 ORDER BY md5(d.id::text || %s) LIMIT %s""", (str(seed), n))
    failures, right, slips, ranks, titles = [], [], [], [], []

    def leads_to(typed: str, person: str) -> bool:
        """The person is found, or is one of those that the reader can choose from."""
        r = authors.resolve(f"According to {typed}, what matters most?", c)
        return bool(r) and (r.people == [person] if r.status == "known" else person in r.people)

    for key in people:
        person = c.names[key]
        right.append(leads_to(person, person))
        if not right[-1]:
            failures.append({"typed": person, "cause": "name"})
        *first, last = person.split()
        if last.isalpha() and len(last) >= 4:
            typed = " ".join([*first, _slip(last, rng)])
            slips.append(leads_to(typed, person))
            if not slips[-1]:
                failures.append({"typed": typed, "meant": person, "cause": "slip"})
        mine = {b["id"] for b in c.books[key]}
        ranks.append(next((r for r, d in enumerate(search_library(person, scope, k=5), 1) if d["id"] in mine), None))
    for b in books:
        typed = b["title"].split(":")[0].strip()
        titles.append(any(d["title"].split(":")[0].strip().lower() == typed.lower() for d in search_library(typed, scope, k=5)))  # another edition of it is right too
        if not titles[-1]:
            failures.append({"typed": typed, "cause": "title"})
    share = lambda hits: round(sum(hits) / len(hits), 3) if hits else None  # noqa: E731
    metrics = {"author resolved": share(right), "slip recovered": share(slips), "author search mrr@5": round(sum(1 / r for r in ranks if r) / len(ranks), 3) if ranks else None, "title in top 5": share(titles)}
    ranges = {k: interval(sum(v), len(v)) for k, v in (("author resolved", right), ("slip recovered", slips), ("title in top 5", titles))}
    ranges["author search mrr@5"] = of_groups([(1 / r if r else 0, 1) for r in ranks])
    return _save("lookups", metrics, failures, scores={"entity_resolution_correct": metrics["author resolved"], "hit_at_5": metrics["title in top 5"]}, names=len(right), slips=len(slips), titles=len(titles), range=ranges)


def _rate(items, key):
    return round(sum(bool(r[key]) for r in items) / len(items), 3) if items else None


def decision_model(max_error: float = 0.05) -> dict:
    """Is the probability worth acting on? Thresholds are chosen on one half of the labels and scored on the other."""
    items = _claims()
    t = time.perf_counter()
    ps = [decide.probability(i["claim"], i["passage"]) for i in items]
    ms = (time.perf_counter() - t) * 1000 / max(len(items), 1)
    pairs = [(p, i["supported"]) for p, i in zip(ps, items)]
    tune, test = pairs[::2], pairs[1::2]
    yes_at, no_at = thresholds(tune, max_error)
    taken = [(p >= yes_at, y) for p, y in test if p >= yes_at or p <= no_at]
    pos, neg = [p for p, y in pairs if y], [p for p, y in pairs if not y]
    metrics = {"labels": len(pairs), "accuracy at 0.5": round(sum((p >= 0.5) == y for p, y in pairs) / len(pairs), 3),
               "brier": round(sum((p - y) ** 2 for p, y in pairs) / len(pairs), 3), "calibration error": round(calibration_error(pairs), 3),
               "auroc": round(sum((a > b) + 0.5 * (a == b) for a in pos for b in neg) / (len(pos) * len(neg)), 3) if pos and neg else None,
               "DECIDE_YES_AT": yes_at, "DECIDE_NO_AT": no_at, "decided without the LLM": f"{len(taken)} of {len(test)} held-out",
               "wrong among those": sum(a != y for a, y in taken), "ms per decision": round(ms, 1)}
    if len(pairs) < 200:
        metrics["note"] = "Too few labels to trust these thresholds. Aim for 200 or more from your own runs before leaving the defaults."
    return _save("decisions", metrics, [i | {"p": round(p, 3)} for p, i in zip(ps, items) if (p >= 0.5) != i["supported"]], model=settings().decision_model)


def thresholds(pairs: list[tuple[float, bool]], max_error: float) -> tuple[float, float]:
    """The widest accept and reject zones whose error stays under the limit. Out of range means never."""
    yes = next((p for p in sorted({p for p, _ in pairs if p >= 0.5}) if _error([y for q, y in pairs if q >= p], True) <= max_error), 1.01)
    no = next((p for p in sorted({p for p, _ in pairs if p < 0.5}, reverse=True) if _error([y for q, y in pairs if q <= p], False) <= max_error), -0.01)
    return round(yes, 3), round(no, 3)


def _error(labels: list[bool], expected: bool) -> float:
    return sum(y != expected for y in labels) / len(labels)


def calibration_error(pairs: list[tuple[float, bool]], bins: int = 5) -> float:
    total = 0.0
    for b in range(bins):
        inside = [(p, y) for p, y in pairs if min(int(p * bins), bins - 1) == b]
        if inside:
            total += abs(sum(p for p, _ in inside) - sum(y for _, y in inside)) / len(pairs)
    return total


def _claims() -> list[dict]:
    """Claims that a person has labelled. A drafted one waits with null."""
    return [i for i in _items("decisions.jsonl") if i.get("supported") is not None]


def _judge(claim: str, passage: str) -> bool | None:
    """The verdict of the same check that every answer gets. None when the model gave none."""
    if models.is_offline():
        return offline.overlap(claim, passage) >= 0.6
    c = {"text": claim, "refs": [1], "ok": None, "reason": ""}
    return c["ok"] if nodes._check_with_llm([{"text": passage}], [(0, c)]) else None


def held_out(claim: str) -> bool:
    """Which half a label is in. It follows from the text, so adding labels never moves an old one across."""
    return hashlib.sha256(claim.encode()).digest()[0] % 2 == 1


def agreement(pairs: list[tuple[bool, bool]]) -> tuple[float | None, float | None]:
    """(share of good claims the checker accepts, share of bad claims it rejects) from (person, checker) pairs."""
    good, bad = [j for y, j in pairs if y], [j for y, j in pairs if not y]
    return sum(good) / len(good) if good else None, sum(not j for j in bad) / len(bad) if bad else None


def corrected(passed: int, seen: int, pairs: list[tuple[bool, bool]], rounds: int = 2000) -> dict | None:
    """The true rate behind what an imperfect checker reports (Rogan and Gladen, 1978), with a 95% range.
    The range holds two doubts: the few labels, by drawing them again, and the few claims seen. Without the second, 19 of 19 would look like certainty.
    None when the checker is no better than a coin, because then its reports hold no information."""
    def estimate(sample, observed):
        accepts, rejects = agreement(sample)
        if accepts is None or rejects is None or accepts + rejects <= 1:
            return None
        return min(max((observed + rejects - 1) / (accepts + rejects - 1), 0), 1)
    if (rate := estimate(pairs, passed / seen)) is None:
        return None
    draw = random.Random(0)
    found = sorted(e for _ in range(rounds) if (e := estimate(draw.choices(pairs, k=len(pairs)), draw.betavariate(passed + 0.5, seen - passed + 0.5))) is not None)
    return {"rate": round(rate, 3), "range": [round(found[int(len(found) * 0.025)], 3), round(found[int(len(found) * 0.975)], 3)]}


def checker() -> dict:
    """Can the checker behind "7 of 7 statements supported" be trusted? It is compared with a person's labels.

    Disagreements are listed for one half only. Improve the prompt with those, and leave the other half unseen, or the score means nothing."""
    judged = [(i, v) for i in _claims() if (v := _judge(i["claim"], i["passage"])) is not None]
    tune = [(i["supported"], v) for i, v in judged if not held_out(i["claim"])]
    test = [(i["supported"], v) for i, v in judged if held_out(i["claim"])]
    metrics: dict = {"labels to improve it": len(tune), "labels held out": len(test)}
    # The counts behind the two rates that matter: right verdicts of all good claims, and of all bad ones.
    counts = {"accepts": [sum(v for y, v in test if y), sum(y for y, _ in test)], "rejects": [sum(not v for y, v in test if not y), sum(not y for y, _ in test)]}
    for name, pairs in (("while improving", tune), ("held out", test)):
        accepts, rejects = agreement(pairs)
        metrics |= {f"accepts good claims, {name}": accepts and round(accepts, 3), f"rejects bad claims, {name}": rejects and round(rejects, 3)}
    # Only what the model judged. A missing citation is found by code, which does not need correcting.
    seen = passed = 0
    for r in db.rows("SELECT checks FROM agent_runs WHERE user_id <> %s AND made_with->>'persona' IS DISTINCT FROM 'interviewer' AND created_at > now() - interval '30 days' AND (checks->>'claims')::int > 0", (USER,)):
        c = r["checks"]
        if c.get("complete", True):
            by_code = sum(u["reason"] in ("has no citation", "cites a passage that does not exist") for u in c["unsupported"])
            seen, passed = seen + c["claims"] - by_code, passed + c["supported"]
    if seen:
        metrics |= {"claims in real answers": seen, "supported, as reported": round(passed / seen, 3)}
        if fair := corrected(passed, seen, test):
            metrics |= {"supported, corrected": fair["rate"], "likely range": "{:.0%} to {:.0%}".format(*fair["range"])}
    if min(sum(y for y, _ in test), sum(not y for y, _ in test)) < ENOUGH:
        metrics["note"] = f"Too few labels to trust these rates. Aim for {ENOUGH} good and {ENOUGH} bad claims in the held out half."
    return _save("checker", metrics, [i | {"checker": v} for i, v in judged if v != i["supported"] and not held_out(i["claim"])], prompt=prompts.label("verify"), counts=counts)


def draft_claims(n: int = 40) -> int:
    """Claims from real answers with the passage they cite, for a person to label. The checker's own view is left out, so it can not sway anyone."""
    have, bad, good = {i["claim"] for i in _items("decisions.jsonl")}, [], []
    for r in db.rows("SELECT answer, sources, checks FROM agent_runs WHERE user_id <> %s AND made_with->>'persona' IS DISTINCT FROM 'interviewer' AND (checks->>'claims')::int > 0 ORDER BY random() LIMIT 400", (USER,)):
        doubted = {u["text"] for u in r["checks"]["unsupported"]}
        for c in nodes.split_claims(r["answer"]):
            passage = next((s["text"] for s in r["sources"] if [s["n"]] == c["refs"]), "")
            if passage and len(passage) < 1200 and c["text"] not in have:  # a stored source stops at 1200 characters, and half a passage can not be judged
                have.add(c["text"])
                (bad if c["text"] in doubted else good).append({"claim": c["text"], "passage": passage, "supported": None})
    picked = bad[: n // 2]
    picked += good[: n - len(picked)]
    random.shuffle(picked)
    return _append("decisions.jsonl", picked)


def reports() -> dict:
    """Runs every open "can't find it" report again and closes the ones search now answers on the first page."""
    open_reports = db.rows("SELECT * FROM search_reports WHERE fixed_at IS NULL ORDER BY id")
    fixed = []
    for r in open_reports:
        now = diagnose.diagnose(r["query"], r["looking_for"], r["user_id"], record=False)
        if now["cause"] == "shown":
            db.rows("UPDATE search_reports SET fixed_at=now() WHERE id=%s", (r["id"],))
            fixed.append(r["query"])
    return _save("reports", {"open before": len(open_reports), "fixed now": len(fixed)}, [{"fixed": q} for q in fixed])


def catalogue_faults(d: dict) -> list[str]:
    """What code can tell is wrong with a catalogue entry. Each fault was first seen by reading entries, see docs/EVALS-GUIDE.md."""
    front, summary = d["front"] or "", (d["summary"] or "")
    named = from_name(Path(d["path"]).stem, front)[1]
    return [name for name, wrong in {
        "title is the whole cover": len(d["title"]) > 150 or bool(COVER.search(d["title"])),
        "no author, though the file name has one": not d["authors"] and bool(named),
        "no author": not d["authors"] and not named and d["doc_type"] in ("book", "paper"),
        "no summary": not summary.strip(),
        "summary is not about the subject": bool(BOILERPLATE.search(summary) or PEOPLE.search(summary)),
        "year in the future": bool(d["year"] and d["year"] > date.today().year + 1)}.items() if wrong]


def identification() -> dict:
    """Two things. Every entry against the faults that code can see, and the predicted type against the reader's corrections."""
    entries = db.rows("""SELECT d.id, d.path, d.title, d.authors, d.year, d.doc_type, d.summary,
                           (SELECT string_agg(p.text, E'\n' ORDER BY p.page_no) FROM pages p WHERE p.document_id=d.id AND p.page_no <= 10) AS front
                         FROM documents d WHERE d.stage NOT IN ('added', 'failed') AND d.type_source <> 'user' AND d.doc_type <> 'email'""")
    found = [(e["id"], faults) for e in entries if (faults := catalogue_faults(e))]
    rows = db.rows("SELECT title, doc_type AS actual, type_evidence->>'predicted' AS predicted, type_evidence->'rules'->>'doc_type' AS rules FROM documents WHERE type_source='user'")
    counts = Counter(f for _, faults in found for f in faults)
    metrics = {"entries": len(entries), "with a known fault": len(found), "without a known fault": round(1 - len(found) / len(entries), 3) if entries else None, "faults": dict(counts.most_common()), "labelled": len(rows)}
    if rows:
        metrics |= {"accuracy": round(sum(r["actual"] == r["predicted"] for r in rows) / len(rows), 3),
                    "rules alone": round(sum(r["actual"] == r["rules"] for r in rows) / len(rows), 3)}
    # Numbers only for the faults: the Quality page is open to every reader, and a title may not be.
    return _save("identification", metrics, [r for r in rows if r["actual"] != r["predicted"]], documents={name: [i for i, faults in found if name in faults][:20] for name in counts})


def ingestion(per_book: int = 5) -> dict:
    """Did every finished book arrive whole, and does a passage lead back to its own page by meaning? The second is an easy question. A low
    score means broken vectors or passages. A high one says nothing about real questions: see `retrieval`. The whole passage is asked for,
    because a few words out of the middle have no meaning of their own: finding those is the work of the word search."""
    books = db.rows("""SELECT d.id, d.title, k.ai_enabled AS ai FROM documents d JOIN collections k ON k.name=d.collection WHERE d.stage='ready' ORDER BY d.id""")
    found = {b["id"]: check(b["id"], b["ai"]) for b in books}
    ranks, failures = [], [{"document": i, "faults": f["faults"]} for i, f in found.items() if f["faults"]]
    for b in (b for b in books if b["ai"]):
        # Spread over the book and always the same ones, so that two runs can be compared
        for p in db.rows("""SELECT page_no, text FROM (SELECT page_no, text, row_number() OVER (ORDER BY seq) AS r, count(*) OVER () AS n FROM chunks WHERE document_id=%s AND tokens > 120) x
                            WHERE (r - 1) %% greatest(n / %s, 1) = 0 ORDER BY r LIMIT %s""", (b["id"], per_book, per_book)):
            hits = search_passages(" ".join(p["text"].split())[:1500], Scope(USER), k=5, mode="meaning")
            ranks.append(next((r for r, h in enumerate(hits, 1) if h.title == b["title"] and h.page == p["page_no"]), None))
    shares = {name: [f["shares"][name] for f in found.values() if f["shares"][name] is not None] for name in next(iter(found.values()))["shares"]} if found else {}
    n = max(len(ranks), 1)
    metrics = {"books": len(books), "complete": sum(not f["faults"] for f in found.values()) / max(len(books), 1), "passages": sum(f["passages"] for f in found.values()),
               "average": {k: round(sum(v) / len(v), 4) for k, v in shares.items() if v}, "lowest": {k: min(v) for k, v in shares.items() if v},
               "own page": {"first": round(sum(r == 1 for r in ranks) / n, 3), "in five": round(sum(r is not None for r in ranks) / n, 3)}}
    return _save("ingestion", metrics, failures, asked=len(ranks), documents={str(i): f for i, f in found.items()})


def recommendations(user: str, k: int = 10) -> dict:
    """Time-split replay: at each first open, would the list from an hour earlier have contained it? The click that led to the open must not count as a guess."""
    opens = db.rows("SELECT document_id, min(created_at) - interval '1 hour' AS at FROM events WHERE user_id=%s AND kind='open' GROUP BY 1 ORDER BY 2", (user,))
    test = opens[len(opens) // 2:][-100:]
    if len(opens) < 20:
        return {"suite": "recommendations", "metrics": {"opens so far": len(opens)}, "note": "Needs at least 20 opened documents before a replay means anything."}
    hits = [next((r for r, d in enumerate(recommend.recommend(user, k, before=o["at"]), 1) if d["id"] == o["document_id"]), None) for o in test]
    return _save("recommendations", {f"hit@{k}": round(sum(h is not None for h in hits) / len(test), 3), "mrr": round(sum(1 / h for h in hits if h) / len(test), 3)}, [], opens=len(test))


class DraftQuestion(BaseModel):
    question: str
    usable: bool


# What readers ask differs in kind and in wording. Without this a model asks for one fact, in the passage's own words, and search looks better than it is.
KINDS = ("asks for one fact", "asks how to do something", "asks why something is so", "compares two things")
WORDING = ("in the terms of an expert", "in everyday words, without the special terms of the passage", "in three to six words, as typed into a search box")


def draft_golden(n: int = 50) -> int:
    """Writes candidate questions from random passages, each with the closest other passage as a trap. They count only after a person sets reviewed to true."""
    if models.is_offline():
        raise RuntimeError("Drafting questions needs a chat model")
    picks = db.rows("""SELECT c.id, c.document_id, c.text, c.page_no, d.title FROM chunks c JOIN documents d ON d.id=c.document_id JOIN collections k ON k.name=d.collection
                       WHERE k.ai_enabled AND c.tokens > 120 ORDER BY random() LIMIT %s""", (n,))
    out = []
    for i, p in enumerate(picks):
        kind, wording = KINDS[i % len(KINDS)], WORDING[i % len(WORDING)]
        near = db.one("""SELECT c.text FROM chunks c JOIN chunks s ON s.id=%s JOIN documents d ON d.id=c.document_id JOIN collections k ON k.name=d.collection
                         WHERE k.ai_enabled AND (c.document_id, c.page_no) <> (s.document_id, s.page_no) AND c.embedding IS NOT NULL ORDER BY c.embedding <=> s.embedding LIMIT 1""", (p["id"],))
        with tracing.trace("draft a golden question"):
            d = models.ask_json("draft_golden", DraftQuestion, prompts.get("draft_golden", kind=kind, wording=wording),
                                f"{p['title']}\n\n{p['text']}" + (f"\n\nSimilar passage:\n{near['text'][:1500]}" if near else ""))
        if d.usable:
            out.append({"question": d.question, "document": p["title"], "page": p["page_no"], "answerable": True, "reviewed": False, "kind": kind, "wording": wording})
    return _append("golden.jsonl", out)


def check_gate(result: dict, baseline: dict | None, tolerance: float = 0.02) -> list[str]:
    """Names every retrieval metric that dropped by more than the tolerance. Used in CI and before a model change."""
    if not baseline:
        return []
    now, old = result["metrics"]["hybrid"], baseline["metrics"]["hybrid"]
    return [f"{m} fell from {old[m]} to {now[m]}" for m in now if not m.endswith("_ms") and now[m] < old.get(m, 0) - tolerance]
