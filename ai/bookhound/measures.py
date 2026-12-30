"""What Bookhound measures about its answers: which step, who can tell, the goal, and the value now.

The picture on the Ingestion page, the scorecard on the Quality page and the scores in Langfuse all follow these lists, so they can not disagree.
A value that nobody has measured is None and says what it needs. It is never a zero, and a goal is never shown as a result.
"""
from collections import Counter
from datetime import datetime

from . import db, evaluate, outbox
from .config import settings
from .stats import against, interval, of_groups

# When a score exists. The last kind needs a judgement that code can not make: evaluate.py, which is off until JUDGE_MODEL is set.
WHEN = {"answer": "After each answer", "test": "In a test, where the right result is known", "trace": "On the trace itself", "evaluator": "By an evaluator, later"}

# The score in Langfuse: (step of the graph, when, what it says). An empty step is the whole trace.
SCORES = {
    "entity_resolution_correct": ("author", "test", "A name from the catalogue, also with a slip in it, leads to that person."),
    "intent_correct": ("plan", "evaluator", "The plan asks what the reader asked, as the error analyst sees it."),
    "constraint_preserved": ("plan", "answer", "When an author or a book was named, every passage comes from there."),
    "tool_correct": ("act", "evaluator", "The searches fitted the plan, as the error analyst sees it. No score when the plan was wrong already."),
    "arguments_valid": ("act", "answer", "Every plan of the model could be used as it was, without a repair."),
    "recall_at_20": ("search_passages", "test", "The right page is among the first 20 passages."),
    "hit_at_5": ("search_passages", "test", "A book that is typed by its title is among the first 5."),
    "ndcg_at_10": ("combine", "test", "How high the right page stands in the first 10."),
    "mrr": ("combine", "test", "1 divided by the place of the right page, on average."),
    "recovery_success": ("reflect", "answer", "After a gap was seen, another round found new passages and the question was answered."),
    "evidence_gain": ("reflect", "answer", "New passages that the rounds after the first one brought."),
    "correctness": ("write", "evaluator", "A careful reader would accept the answer, as the judge sees it."),
    "completeness": ("write", "evaluator", "Every part is answered, or the answer says which one is not, as the judge sees it."),
    "format_compliance": ("write", "answer", "The answer has the form that its question asks for, such as a table for a comparison. Running text in its place counts against it."),
    "citation_support": ("verify", "answer", "Share of statements that their cited passage supports, as the checking model sees it."),
    "cells_withdrawn": ("verify", "answer", "Entries of a comparison table that no passage backed after the second try. The reader sees Not covered, and citation support leaves them out."),
    "faithfulness": ("verify", "evaluator", "Every statement is supported, as a second model sees it that did not write the answer."),
    "task_success": ("", "test", "The answer passed: right page cited, nothing unsupported, or declined when it should."),
    "false_refusal": ("", "test", "The library holds the answer, and the reader was told that it does not."),
    "topic": ("", "answer", "What most of the cited books are about, or unclear. Never a guess."),
    "intent": ("", "answer", "Asked for an author's words, about one document that was open or named, or about the whole library."),
    "answer_kind": ("", "answer", "What the question was taken to ask for, such as a comparison, a definition or a list of books. It decides the form of the answer."),
    "named": ("", "answer", "Whether an author or a book was named: known, asked back because several fit, not found, or none."),
    "outcome": ("", "answer", "Answered, partly, refused, a question back to the reader, or the marks for a reply to the interviewer. To refuse can be right."),
    "failure": ("", "answer", "The first fault that code can prove: a wrong credit, an unsupported statement, or a check that did not finish."),
    "outlier": ("", "answer", "Unusual, which is not the same as wrong: slow, or every round was used."),
    "latency": ("", "trace", "Langfuse times every trace and every step."),
    "cost": ("", "trace", "Tokens for each call. A price only for a model that is paid for, so with local models it is empty."),
}

# What each step of an answer has to make sure of, in the order in which they run.
STEPS = {
    "guard": "Turns away what no book can answer, such as a price of today, before anything is searched. Fixed rules first, then one short look by the model.",
    "author": "Finds who is meant before any model runs. A slip in the name is read as the person it fits, and the reader is asked when several fit. A book that is named as the source limits the search in the same way.",
    "plan": "Splits the question in parts and keeps the author that was named. Each part gets a search.",
    "act": "Refuses a search without words, and one that only repeats an earlier one. An author who was named limits every search.",
    "search_passages": "Looks only in the documents that were chosen, and only in those the reader may see.",
    "by_words": "Full text search, as before.",
    "by_meaning": "Vector search, as before.",
    "embed_query": "Turns the words into a vector. An empty search is refused before it gets here.",
    "combine": "Joins both lists by rank (RRF), and keeps the place that each passage had in each list.",
    "explain": "Keeps the document and page of each passage, the words that matched, and a few passages for each book.",
    "reflect": "Names the parts that have no passage yet. The next round needs other words or goes by the book first, because the same search finds the same passages.",
    "write": "Answers the parts it can, says which ones it can not, and credits only the authors of the passages.",
    "verify": "Checks that each citation exists, that a person who is named is in the cited books, and that the passage supports the statement.",
}

BACKED, USABLE, LATER = "Statements backed by a source", "Search plans usable as written", "Later rounds that found more"
SEARCH_MS = 3000
# dimension, measure, goal, whether more is better, unit. The goals are proposals: none of them was derived from a measurement.
GOALS = [
    ("Understanding", "Intent accuracy", .95, True, "share"), ("Understanding", "Author resolution accuracy", .97, True, "share"),
    ("Robustness", "Typo recovery rate", .95, True, "share"),
    ("Retrieval", "Known-book hit rate@5", .98, True, "share"), ("Retrieval", "Passage recall@20", .90, True, "share"),
    ("Ranking", "nDCG@10", .85, True, "score"), ("Ranking", "Author search MRR@5", .95, True, "score"),
    ("Agent", USABLE, 1.0, True, "share"), ("Agent", LATER, .80, True, "share"),
    ("Generation", BACKED, .98, True, "share"), ("Generation", "Format compliance", .95, True, "share"), ("Generation", "Evidence coverage", .90, True, "share"),
    ("Reliability", "False refusal rate", .05, False, "share"), ("Reliability", "Unsupported answer rate", .02, False, "share"),
    ("Performance", "P95 search latency", SEARCH_MS, False, "ms"), ("Performance", "P95 agent answer latency", None, False, "ms"),
]
ENOUGH = 30  # below this many cases a value is shown, and not judged
DAYS = 30
# What a value stands for, in words that do not promise more than was measured.
NAMES = "Names from the catalogue, typed exactly. A best case: people type less tidily"
SLIPS = "The same names with one made-up slip at a random letter. Real slips are rarely in the first letter, so this is harder than life"
TITLES_ = "Titles from the catalogue, typed exactly. A best case"
NEEDS = {
    "Intent accuracy": "Answers where you said what you had asked for, on Review answers.",
    "Evidence coverage": "Test questions that list every page a full answer needs.",
}


def of_run(state: dict, calls: tuple[int, int] = (0, 0)) -> dict[str, bool | float]:
    """The scores that code can give one finished answer. `calls` is (usable plans, all plans). What did not happen in this run has no score."""
    checks, named, out = state["checks"], state.get("named"), {}
    if calls[1]:
        out["arguments_valid"] = calls[0] == calls[1]
    if checks.get("asked_back") or checks.get("outside") or checks.get("marked"):  # no answer was tried
        return out
    if named and named.status == "known" and state["evidence"]:
        out["constraint_preserved"] = all(e["document_id"] in named.documents for e in state["evidence"])
    if state.get("rounds", 0) > 1:
        gain = len(state["evidence"]) - state.get("first_found", 0)
        out |= {"evidence_gain": float(gain), "recovery_success": gain > 0 and checks["answered"]}
    if (form := state.get("format")) and settings().answer_mode == "blocks":
        out["format_compliance"] = form["ok"]
    if state.get("kind") == "comparison" and checks["claims"]:
        out["cells_withdrawn"] = float(sum("of" not in c for c in checks.get("withdrawn", [])))
    if checks["claims"] and checks.get("complete"):  # an unfinished check would count what it did not read as supported
        out["citation_support"] = checks["supported"] / checks["claims"]
    return out


NAMED = {"known": "known", "ask": "asked_back", "unknown": "not_found"}  # authors.Named.status in the words of a label
SLOW = 120_000  # milliseconds. A fixed limit, because a statistical one needs far more answers


def labels(state: dict, topics: list[list[str]], ms: int) -> dict[str, str]:
    """What kind of answer it was, in codes. Only what code can tell: whether a refusal was right is for a person to say, so it is an outcome and no failure."""
    checks, named, scope = state["checks"], state.get("named"), state["scope"]
    counted = Counter(t for book in topics for t in set(book)).most_common(2)
    clear = counted and counted[0][1] * 2 > len(topics) and (len(counted) == 1 or counted[0][1] > counted[1][1])
    reasons = [c.get("reason", "") for c in checks.get("unsupported", [])]
    return {"topic": counted[0][0] if clear else "unclear",
            "intent": "author" if named and not named.titles else "document" if named or scope.document_id else "library",
            **({"answer_kind": state["kind"]} if state.get("kind") else {}),
            "named": NAMED.get(named.status, "none") if named else "none",
            "outcome": "asked_back" if checks.get("asked_back") else "outside" if checks.get("outside") else "marked" if checks.get("marked") else "refused" if not checks["answered"] else "partly" if state.get("gaps") else "answered",
            "failure": "wrong_author" if any(r.startswith("the cited passage is not by") for r in reasons) else "unsupported" if reasons else "not_finished" if checks.get("complete") is False else "none",
            "outlier": "slow" if ms > SLOW else "all_rounds" if state.get("rounds", 0) > 2 else "none"}


def kinds(user: str) -> dict:
    """The reader's answers by label, without the replies that the interviewer marked. Answers from before the labels are counted as such, so that a share never pretends to cover them."""
    rows = db.rows(f"""SELECT checks->'labels' AS labels, answer IS NULL AS stopped FROM agent_runs
                       WHERE user_id=%s AND made_with->>'persona' IS DISTINCT FROM 'interviewer' AND created_at > now() - interval '{DAYS} days' AND (answer IS NOT NULL OR created_at < now() - interval '10 minutes')""", (user,))  # one that still runs is not one that stopped
    known = [r["labels"] for r in rows if r["labels"]]
    return {"answers": len(rows), "labelled": len(known), "stopped": sum(r["stopped"] for r in rows),
            "counts": {k: Counter(x[k] for x in known if k in x).most_common() for k in ("answer_kind", "named", "outcome", "intent", "topic", "failure", "outlier")},
            "refused_by_intent": [[k, sum(x["intent"] == k and x["outcome"] == "refused" for x in known), n] for k, n in Counter(x["intent"] for x in known).most_common()]}


def plans(run: str) -> tuple[int, int]:
    """How many of the plans for tools in this run could be used as the model wrote them."""
    r = db.one("SELECT count(*) FILTER (WHERE ok)::int AS good, count(*)::int AS n FROM model_calls WHERE run_id=%s AND purpose IN ('plan', 'reflect')", (run,))
    return r["good"], r["n"]


# The answers of one reader that count here: not turned away, not a question back, and no marks for a reply.
OWN_ANSWERS = f"""FROM agent_runs WHERE user_id=%s AND answer IS NOT NULL AND NOT coalesce((checks->>'asked_back')::boolean, false) AND checks->>'outside' IS NULL
                  AND made_with->>'persona' IS DISTINCT FROM 'interviewer' AND created_at > now() - interval '{DAYS} days'"""
SHARES = {"author resolved", "slip recovered", "title in top 5", "refuses when it should not"}  # shares of cases, so the range follows from the count
BY_MODEL = {BACKED, "Unsupported answer rate"}  # a model gave these


def _state(v: dict, goal: float | None, more: bool, trusted: bool) -> str:
    """What may be said about a value. Its whole range has to be on one side of the goal, because a value that happens to stand on the right side is no result."""
    if v["value"] is None:
        return "missing"
    if goal is None:
        return "baseline"
    if not trusted:
        return "unproven"
    if v["n"] < ENOUGH:
        return "few"
    if "within" in v:  # 95 in 100 are fast enough exactly when the P95 is
        return against(v["within"], .95, True)
    if goal == 1:  # no number of cases proves that something never fails
        return "clean" if v["value"] == 1 else "missed"
    return against(v["range"], goal, more) if v["range"] else "open"


def left_out() -> tuple[list[datetime], list[datetime]]:
    """The times of the test searches in QUALITY_LEAVE_OUT, as starts and ends. A part that can not be read leaves nothing out."""
    spans = []
    for part in settings().quality_leave_out.split(","):
        try:
            start, end = (datetime.fromisoformat(x.strip()).astimezone() for x in part.split("/"))
        except ValueError:
            continue
        spans.append((start, end))
    return [a for a, _ in spans], [b for _, b in spans]


NOT_LEFT_OUT = "NOT EXISTS (SELECT 1 FROM unnest(%s::timestamptz[], %s::timestamptz[]) AS t(a, b) WHERE created_at >= a AND created_at < b)"


def same_names(meant: str, found: list[str]) -> bool:
    """Whether a person and the code mean the same people or books. "Gardener" is "Ann Gardener", and several names are divided by a semicolon."""
    from .agent.authors import words
    want, have = [set(w) for x in meant.split(";") if (w := words(x))], [set(words(x)) for x in found]
    for w in want:
        if not (fits := next((h for h in have if w <= h), None)):
            return False
        have.remove(fits)
    return not have


def understanding(user: str) -> dict:
    """What a question was taken to ask for, and whose words, against what the reader said on Review answers. Only a person can tell this, so without a label there is no figure.
    Precision is `right` of `said`: how often Bookhound was right when it chose this. Recall is `right` of `meant`: how many of these it saw. They are sent as counts, because there are few."""
    rows = db.rows("""SELECT v.kind, v.named, r.checks->'labels'->>'answer_kind' AS said, r.checks->'labels'->>'named' AS status, r.checks->'labels'->>'intent' AS scope,
                             coalesce(r.checks->'authors', r.checks->'books', '[]') AS found
                      FROM reviews v JOIN agent_runs r ON r.id = v.run_id WHERE r.user_id=%s AND r.checks ? 'labels' AND (v.kind IS NOT NULL OR v.named IS NOT NULL)""", (user,))
    kinds_ = [(r["said"].removesuffix("_long"), r["kind"]) for r in rows if r["kind"] and r["said"]]
    said, meant, right = Counter(s for s, _ in kinds_), Counter(m for _, m in kinds_), Counter(s for s, m in kinds_ if s == m)
    # An older answer may have been limited to an author without keeping who it was, so it can not be compared.
    names = [r for r in rows if r["named"] is not None and (r["status"] or r["found"] or r["scope"] != "author")]
    ok = [same_names(r["named"], r["found"]) for r in names]
    return {"intent": {"labelled": len(kinds_), "right": right.total(), "kinds": [{"kind": k, "right": right[k], "said": said[k], "meant": meant[k]} for k in sorted(said.keys() | meant.keys(), key=lambda k: (-meant[k], k))]},
            "named": {"labelled": len(names), "right": sum(ok), "found": sum(o and bool(r["found"]) for o, r in zip(ok, names)), "said": sum(bool(r["found"]) for r in names), "meant": sum(bool(r["named"]) for r in names)}}


def scorecard(user: str) -> dict:
    """Every goal with its value now: from this reader's own answers and searches, or from the last test."""
    tests = {r["suite"]: r for r in db.rows("SELECT DISTINCT ON (suite) suite, config, metrics, created_at FROM eval_runs WHERE suite IN ('retrieval', 'answers', 'lookups', 'checker') ORDER BY suite, id DESC")}
    runs = db.one(f"""SELECT count(*) FILTER (WHERE m ? 'recovery_success')::int AS second, count(*) FILTER (WHERE (m->>'recovery_success')::boolean)::int AS recovered,
                             count(*) FILTER (WHERE m ? 'format_compliance')::int AS formed, count(*) FILTER (WHERE (m->>'format_compliance')::boolean)::int AS fitting,
                             coalesce(sum(claims) FILTER (WHERE whole), 0)::int AS claims, coalesce(sum(supported) FILTER (WHERE whole), 0)::int AS supported, coalesce(sum(withdrawn) FILTER (WHERE whole), 0)::int AS withdrawn,
                             count(*) FILTER (WHERE whole)::int AS checked, count(*) FILTER (WHERE whole AND supported < claims)::int AS unsupported,
                             count(latency_ms)::int AS timed, percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95
                      FROM (SELECT latency_ms, coalesce(checks->'measured', '{{}}') AS m, (checks->>'claims')::int AS claims, (checks->>'supported')::int AS supported,
                                   jsonb_array_length(coalesce(checks->'withdrawn', '[]')) AS withdrawn,
                                   coalesce((checks->>'complete')::boolean AND (checks->>'claims')::int > 0, false) AS whole
                            {OWN_ANSWERS}) r""", (user,))
    calls = db.one(f"""SELECT count(*) FILTER (WHERE m.ok)::int AS good, count(*)::int AS n FROM model_calls m JOIN agent_runs r ON r.id = m.run_id
                       WHERE r.user_id=%s AND m.purpose IN ('plan', 'reflect') AND m.created_at > now() - interval '{DAYS} days'""", (user,))
    search = db.one(f"SELECT count(*)::int AS n, count(*) FILTER (WHERE latency_ms <= {SEARCH_MS})::int AS fast, percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95 FROM searches WHERE user_id=%s AND created_at > now() - interval '{DAYS} days' AND {NOT_LEFT_OUT}", (user, *left_out()))

    def tested(suite: str, key: str, size: str, source: str, mode: str | None = None) -> dict:
        r = tests.get(suite)
        m = (r["metrics"].get(mode) or {}) if r and mode else r["metrics"] if r else {}
        if m.get(key) is None:
            return {"needs": f"A run of: bookhound eval {suite}"}
        n, ranges = r["config"].get(size) or 0, r["config"].get("range") or {}
        return {"value": m[key], "n": n, "range": ranges.get(key) or (interval(round(m[key] * n), n) if key in SHARES and n else None), "source": source + (", some not reviewed by a person" if r["config"].get("unreviewed") else ""), "at": r["created_at"]}

    def counted(part: int, whole: int, source: str) -> dict:
        return {"value": part / whole, "part": part, "n": whole, "range": interval(part, whole), "source": source} if whole else {"needs": "None yet in your last 30 days."}

    understood = understanding(user)
    intent = understood["intent"]
    checker = "Your answers, as judged by the same model that wrote them"
    trusted = (last := tests.get("checker")) and not last["metrics"].get("note")  # it was compared with enough labels of a person
    talk = db.rows(f"""SELECT (checks->>'supported')::int AS part, (checks->>'claims')::int + jsonb_array_length(coalesce(checks->'withdrawn', '[]')) AS whole {OWN_ANSWERS}
                       AND coalesce((checks->>'complete')::boolean AND (checks->>'claims')::int > 0, false)""", (user,))
    versions = db.one(f"SELECT count(DISTINCT made_with->>'app')::int AS n {OWN_ANSWERS}", (user,))["n"]
    values = {
        "Author resolution accuracy": tested("lookups", "author resolved", "names", NAMES), "Typo recovery rate": tested("lookups", "slip recovered", "slips", SLIPS),
        "Known-book hit rate@5": tested("lookups", "title in top 5", "titles", TITLES_), "Author search MRR@5": tested("lookups", "author search mrr@5", "names", NAMES),
        "Passage recall@20": tested("retrieval", "recall@20", "questions", "Test questions", "hybrid"), "nDCG@10": tested("retrieval", "ndcg@10", "questions", "Test questions", "hybrid"),
        **({"Intent accuracy": counted(intent["right"], intent["labelled"], "Your answers, compared with what you said on Review answers")} if intent["labelled"] else {}),
        USABLE: counted(calls["good"], calls["n"], "Plans in your answers. It says that their form was right, and not that the search was a good one"),
        LATER: counted(runs["recovered"], runs["second"], "Your answers with more than one round. It says that new passages came, and not that they were needed"),
        "Format compliance": counted(runs["fitting"], runs["formed"], "Your answers, checked by code"),
        BACKED: counted(runs["supported"], runs["claims"] + runs["withdrawn"], checker + ". Statements that were taken out count too") | {"range": of_groups([(r["part"], r["whole"]) for r in talk])} if runs["claims"] else {"needs": "None yet in your last 30 days."}, "Unsupported answer rate": counted(runs["unsupported"], runs["checked"], checker),
        "False refusal rate": tested("answers", "refuses when it should not", "answerable", "Test questions"),
        "P95 search latency": {"value": search["p95"], "n": search["n"], "source": f"Your searches. {search['fast']} of {search['n']} took {SEARCH_MS // 1000} s or less", "within": interval(search["fast"], search["n"])} if search["n"] else {"needs": "None yet in your last 30 days."},
        "P95 agent answer latency": {"value": runs["p95"], "n": runs["timed"], "source": "Your answers"} if runs["timed"] else {"needs": "None yet in your last 30 days."},
    }
    goals = []
    for dimension, name, goal, more, unit in GOALS:
        v = {"value": None, "part": None, "range": None, "n": 0, "source": None, "at": None, "needs": NEEDS.get(name)} | values.get(name, {})
        v["state"] = _state(v, goal, more, trusted or name not in BY_MODEL)
        v.pop("within", None)
        goals.append({"dimension": dimension, "name": name, "goal": goal, "more": more, "unit": unit, **v})
    return {"goals": goals, "days": DAYS, "versions": versions, "enough": ENOUGH, "evaluators": evaluators(user), "kinds": kinds(user), "understood": understood, "unsent": outbox.stuck()}


def steps() -> list[dict]:
    """Each step of an answer, what it has to make sure of, and its scores in Langfuse. The last row is the whole trace."""
    scores = lambda step: [{"name": k, "when": w, "about": about} for k, (s, w, about) in SCORES.items() if s == step]  # noqa: E731
    return [{"id": k, "does": does, "scores": scores(k)} for k, does in STEPS.items()] + [{"id": "", "does": "The answer as a whole, from the question to the last check.", "scores": scores("")}]


def evaluators(user: str) -> dict | None:
    """What the two evaluators found in this reader's answers. None when they are off and never ran."""
    rows = db.rows(f"""SELECT DISTINCT ON (e.run_id, e.evaluator) e.run_id::text AS run, e.evaluator, e.model, e.status, e.verdicts, e.failure, e.step,
                                      v.good, v.step AS person_step, v.chosen = 'random' AS random
                               FROM evaluations e JOIN agent_runs r ON r.id = e.run_id LEFT JOIN reviews v ON v.run_id = e.run_id
                               WHERE r.user_id=%s AND e.created_at > now() - interval '{DAYS} days' ORDER BY e.run_id, e.evaluator, e.created_at DESC""", (user,))
    return outcome(rows) if rows or evaluate.on() else None


def outcome(rows: list[dict]) -> dict:
    """Counts what the evaluators said, and compares them with people. The comparison uses only answers that a person was shown at random:
    those shown because the evaluators differed are harder, and would bend the rates."""
    out, by_run = [], {}
    for r in rows:
        if r["status"] == "done":
            by_run.setdefault(r["run"], {})[r["evaluator"]] = r["verdicts"]
    for name in ("analyst", "judge"):
        mine = [r for r in rows if r["evaluator"] == name]
        done, verdicts = [r for r in mine if r["status"] == "done"], {}
        for r in done:
            for criterion, verdict in r["verdicts"].items():
                verdicts.setdefault(criterion, {"pass": 0, "fail": 0, "unclear": 0})[verdict] += 1
        people = [r for r in done if r["random"] and r["good"] is not None]
        good, bad = [r for r in people if r["good"]], [r for r in people if not r["good"]]
        wrong = [r for r in bad if r["person_step"]]
        out.append({"name": name, "model": next((r["model"] for r in done), None), "done": len(done), "failed": sum(r["status"] == "failed" for r in mine), "skipped": sum(r["status"] == "skipped" for r in mine),
                    "verdicts": verdicts, "accepted": [sum(r["verdicts"].get("acceptable") == "pass" for r in good), len(good)], "caught": [sum(r["verdicts"].get("acceptable") == "fail" for r in bad), len(bad)],
                    "step_right": [sum(r["step"] == r["person_step"] for r in wrong), len(wrong)] if name == "analyst" else None})
    both = [v for v in by_run.values() if {"analyst", "judge"} <= set(v)]
    differ = sum(any(v["analyst"][c] != v["judge"][c] for c in v["analyst"].keys() & v["judge"].keys()) for v in both)
    found = [r for r in rows if r["evaluator"] == "analyst" and r["status"] == "done"]
    return {"answers": len(by_run), "evaluators": out, "differ": [differ, len(both)], "steps": Counter(r["step"] for r in found if r["step"]).most_common(), "failures": Counter(r["failure"] for r in found if r["failure"]).most_common()}
