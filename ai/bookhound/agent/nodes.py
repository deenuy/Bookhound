"""The six steps of the graph. Each takes the state and returns what changed."""
import re
import time

from langgraph.config import get_stream_writer

from .. import db, errors, log, prompts, tools
from ..llm import decide, models, offline
from ..tools import ToolCall
from .state import FollowUps, Plan, Reflection, State, Verdicts

_log = log.get()

MAX_EVIDENCE = 14
NOT_FOUND = "Your library does not seem to answer this. I searched and read the closest passages, and none of them cover it."
TOOL_LIST = "\n".join(f"{t.name}: {t.about}" for t in tools.TOOLS.values())


def _passages(evidence: list[dict], limit: int = 2400) -> str:
    return "\n\n".join(f"[{i}] {e['title']}, page {e['page']}{', ' + e['section'] if e['section'] else ''}\n{e['text'][:limit]}" for i, e in enumerate(evidence, 1))


def _step(name: str, text: str, **detail) -> None:
    get_stream_writer()({"type": "step", "name": name, "text": text, **detail})


def plan(s: State) -> State:
    q = s["question"]
    fallback = Plan(question=q, simple=True, parts=[q], calls=[ToolCall(tool="search_passages", why="find passages on the question", query=q)])
    if models.is_offline():
        pieces = [p.strip(" ?") for p in re.split(r"\?\s+|;|\band (?=how|what|why|when)", q) if len(p.split()) > 2]
        p = fallback if len(pieces) < 2 else Plan(question=q, simple=False, parts=pieces, calls=[ToolCall(tool="search_passages", why=x[:60], query=x) for x in pieces[:4]])
    else:
        context = "\n".join(f"Q: {h['question']}\nA: {h['answer'][:600]}" for h in s.get("history", [])[-2:])
        if s["scope"].document_id:
            d = db.one("SELECT title FROM documents WHERE id=%s", (s["scope"].document_id,))
            context += f"\nThe reader has document {s['scope'].document_id} open ({d['title']}) at page {s.get('page') or 1}. Search only that document."
        try:
            p = models.ask_json("plan", Plan, prompts.get("plan", tools=TOOL_LIST), f"{context}\n\nQuestion: {q}")
        except Exception as e:  # a failed plan degrades to plain search
            _log.warning("plan.failed", exc=e, component="agent", code=errors.classify(e).code)
            _step("plan", f"Planner failed, searching directly ({type(e).__name__})")
            p = fallback
    _step("plan", "One search should answer this" if p.simple else f"Split into {len(p.parts)} parts", parts=p.parts)
    return {"question": p.question, "simple": p.simple, "parts": p.parts, "calls": p.calls, "evidence": [], "notes": [], "rounds": 0, "revisions": 0}


def act(s: State) -> State:
    evidence, notes = list(s["evidence"]), list(s["notes"])
    seen = {(e["document_id"], e["page"], e["text"][:80]) for e in evidence}
    share = max(3, (MAX_EVIDENCE - len(evidence)) // max(len(s["calls"]), 1))  # every part gets room
    tried = [set(offline.terms(q)) for q in s.get("tried", [])]
    for call in s["calls"]:
        words = set(offline.terms(call.query))
        if call.tool == "search_passages" and any(len(words & t) / len(words | t) > 0.8 for t in tried):
            notes.append(f"{call.tool}({call.query}): skipped, too close to an earlier query. Use different words")
            continue
        found, note = tools.run(call, s["scope"])
        fresh = [e for e in found if (e["document_id"], e["page"], e["text"][:80]) not in seen][:share]
        fresh = fresh[: MAX_EVIDENCE - len(evidence)]
        seen |= {(e["document_id"], e["page"], e["text"][:80]) for e in fresh}
        evidence += fresh
        notes.append(f"{call.tool}({call.query or call.document_id}): {note}")
        _step("act", call.why, tool=call.tool, query=call.query, found=len(fresh),
              books=[{"id": i, "title": t} for i, t in {e["document_id"]: e["title"] for e in fresh}.items()])
    get_stream_writer()({"type": "sources", "sources": sources_of(evidence)})
    return {"evidence": evidence, "notes": notes, "rounds": s["rounds"] + 1, "tried": s.get("tried", []) + [c.query for c in s["calls"] if c.tool == "search_passages" and c.query]}


def reflect(s: State) -> State:
    if models.is_offline():
        text = " ".join(e["text"] for e in s["evidence"])
        r = Reflection(missing=[p for p in s["parts"] if offline.overlap(p, text) < 0.5])
        r.calls = [ToolCall(tool="search_library", why=f"look for a document on {m[:40]}", query=m) for m in r.missing[:3]]
    elif decide.sufficient(s["question"], s["parts"], s["evidence"]):
        r = Reflection(missing=[])
    else:
        try:
            r = models.ask_json("reflect", Reflection, prompts.get("reflect", tools=TOOL_LIST), f"Question: {s['question']}\nParts: {s['parts']}\nCalls so far:\n" +
                                "\n".join(s["notes"]) + f"\n\nPassages:\n{_passages(s['evidence'], 700)}")
            decide.settle({p: p not in r.missing for p in s["parts"]}, "sufficient")
        except Exception as e:  # a model that can not reflect leaves the question as it is, which the reader is told about
            _log.warning("reflect.failed", exc=e, component="agent", code=errors.classify(e).code)
            r = Reflection(missing=[])
    _step("reflect", "Enough to write" if not r.missing else "Still missing: " + ", ".join(r.missing))
    return {"calls": r.calls if r.missing else []}


def write(s: State) -> State:
    emit = get_stream_writer()
    critique = s.get("checks", {}).get("unsupported", [])
    _step("write", "Revising unsupported statements" if critique else "Writing from the passages")
    if not s["evidence"]:
        return {"answer": NOT_FOUND}
    if models.is_offline():
        return {"answer": offline.write(s["question"], [e["text"] for e in s["evidence"]]) or NOT_FOUND}
    prompt = f"Question: {s['question']}\n\nPassages:\n{_passages(s['evidence'])}"
    if critique:
        prompt += f"\n\nYour draft:\n{s['answer']}\n\nThese statements in it are not supported by their citations. Write the whole answer again with each of them put right or left out. Do not repeat this list:\n" + "\n".join(f"- {c['text']} ({c['reason']})" for c in critique)
    emit({"type": "reset"})
    text = ""
    for t in models.stream_text("write", prompts.get("write"), prompt):
        text += t
        emit({"type": "token", "text": t})
    return {"answer": NOT_FOUND if "NOT_FOUND" in text else text.strip()}


FENCE = re.compile(r"^[ \t]*```[^\n]*\n(.*?)(?:^[ \t]*```[ \t]*$|\Z)", re.M | re.S)
MATH = re.compile(r"\s*(?:\$\$(.+?)\$\$|\\\[(.+?)\\\])", re.S)  # a formula on lines of its own
RULE = re.compile(r"\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*")


def split_claims(answer: str) -> list[dict]:
    """Sentences with the passage numbers they cite. A citation after the full stop belongs to the sentence before it.

    Layout is not a claim: headings, the head of a table and a line that only introduces a list are left out, and a table row counts as one.
    A formula belongs to the sentence before it, so it is checked with the passages which that sentence cites.
    Code is left out here, because `verify` compares it with the passages itself."""
    def plain(tex: str) -> str:
        return " ".join(tex.translate(str.maketrans("[]|", "() ")).split())  # `a[0]` is not a citation, and a bar in a formula is not a table

    answer = FENCE.sub("\n", answer)
    answer = re.sub(r":(\s*(?:\[[\d,\s]+\]\s*)*)(?=\$\$|\\\[)", r"\1", answer)  # "The loss is:" before a formula does not introduce a list
    answer = MATH.sub(lambda m: f" {plain(m[1] or m[2])}.", answer)
    text = re.sub(r"`([^`\n]+)`|(?<!\$)\$(?=\S)([^$\n]+?)(?<=\S)\$(?!\d)", lambda m: plain(m[1] or m[2]), answer)
    lines, out = text.split("\n"), []
    for i, line in enumerate(lines):
        table = "|" in line
        if re.match(r"\s*#{1,6}\s", line) or (table and (RULE.fullmatch(line) or (i + 1 < len(lines) and "|" in lines[i + 1] and RULE.fullmatch(lines[i + 1])))):
            continue
        line = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line).replace("**", "").strip()
        if table:
            parts = [", ".join(c.strip() for c in line.strip("|").split("|") if c.strip())]
        else:
            parts = re.split(r"(?<=[.!?])\s+", re.sub(r"([.!?])\s*((?:\[\d+(?:,\s*\d+)*\]\s*)+)", r" \2\1 ", line).strip())
        for s in parts:
            refs = [int(n) for g in re.findall(r"\[([\d,\s]+)\]", s) for n in g.split(",") if n.strip()]
            plain = re.sub(r"\s*\[[\d,\s]+\]", "", s).strip()
            if len(plain.split()) >= 4 and not (plain.endswith(":") and not refs):
                out.append({"text": plain, "refs": refs})
    return out


def _check_with_llm(evidence: list[dict], claims: list[tuple[int, dict]]) -> bool:
    """Fills in the verdicts. Returns False when any claim was left unjudged."""
    used = sorted({r for _, c in claims for r in c["refs"]})
    body = "\n\n".join(f"[{r}] {evidence[r - 1]['text'][:3500]}" for r in used)
    listing = "\n".join(f"claim {i}: {c['text']} (cites {c['refs']})" for i, c in claims)
    try:
        verdicts = {v.claim: v for v in models.ask_json("verify", Verdicts, prompts.get("verify"), f"Passages:\n{body}\n\nClaims:\n{listing}").verdicts}
    except Exception as e:
        _log.warning("verify.failed", exc=e, component="agent", code=errors.classify(e).code)
        return False  # reported to the reader, never passed off as a pass
    for i, c in claims:
        if i in verdicts:
            c["ok"], c["reason"] = verdicts[i].supported, verdicts[i].reason
    decide.settle({c["text"]: c["ok"] for i, c in claims if i in verdicts}, "support")
    return all(i in verdicts for i, _ in claims)


def verify(s: State) -> State:
    """Three checks, cheapest first: citations exist, sentences are cited, cited passages support the claim."""
    if s["answer"] == NOT_FOUND:
        return {"checks": {"answered": False, "claims": 0, "unsupported": []}, "checked": time.monotonic()}
    claims, n = split_claims(s["answer"]), len(s["evidence"])
    for c in claims:
        c["ok"], c["reason"] = True, ""
        if any(not 1 <= r <= n for r in c["refs"]):
            c["ok"], c["reason"] = False, "cites a passage that does not exist"
        elif not c["refs"]:
            c["ok"], c["reason"] = False, "has no citation"
    to_check = [(i, c) for i, c in enumerate(claims) if c["ok"]]
    checked = True
    if to_check and models.is_offline():
        for _, c in to_check:
            c["ok"] = offline.overlap(c["text"], " ".join(s["evidence"][r - 1]["text"] for r in c["refs"])) >= 0.6
            c["reason"] = "" if c["ok"] else "wording not found in the passage"
    elif to_check:
        # Fast path: a decision model settles the clear cases, the LLM reads only the rest.
        settled = decide.supported([(c["text"], [s["evidence"][r - 1] for r in c["refs"]]) for _, c in to_check])
        rest = []
        for (i, c), yes in zip(to_check, settled):
            if yes is None:
                rest.append((i, c))
            else:
                c["ok"], c["reason"] = yes, "" if yes else "the cited passage does not state this"
        checked = not rest or _check_with_llm(s["evidence"], rest)
    # Code has no citation of its own. It has to be in the passages, or the reader is told that it is not.
    everything = " ".join(e["text"] for e in s["evidence"])
    for code in filter(str.strip, FENCE.findall(s["answer"])):
        ok = offline.overlap(code, everything) >= 0.7
        claims.append({"text": f"Code: {code.strip().splitlines()[0][:80]}", "refs": [], "ok": ok, "reason": "" if ok else "this code is not in the passages"})
    bad = [c for c in claims if not c["ok"]]
    checks = {"answered": True, "claims": len(claims), "supported": len(claims) - len(bad), "unsupported": bad, "complete": checked}
    _step("verify", (f"{len(claims) - len(bad)} of {len(claims)} supported" if checked else "The support check did not finish"))
    return {"checks": checks, "checked": time.monotonic(), "revisions": s["revisions"] + 1}


def suggest(s: State) -> State:
    """Up to three questions to ask next. The answer is saved and shown before this runs, so a failure here costs nothing else."""
    cited = {r for c in split_claims(s["answer"]) for r in c["refs"]}
    unused = [e for i, e in enumerate(s["evidence"], 1) if i not in cited]
    passages = _passages(unused + [e for i, e in enumerate(s["evidence"], 1) if i in cited], 500)
    try:
        found = models.ask_json("suggest", FollowUps, prompts.get("suggest"), f"Question: {s['question']}\n\nAnswer:\n{s['answer']}\n\nPassages:\n{passages}").questions
    except Exception as e:
        _log.warning("suggest.failed", exc=e, component="agent", code=errors.classify(e).code)
        return {}
    # A suggestion must be about what was found, and must not ask the same thing twice.
    everything, asked, keep = " ".join(e["title"] + " " + e["text"] for e in s["evidence"]), [set(offline.terms(s["question"]))], []
    for q in (" ".join(x.split()) for x in found):
        words = set(offline.terms(q))
        if not words or not q.endswith("?") or len(q) > 120 or offline.overlap(q, everything) < 0.6 or any(len(words & a) / len(words | a) > 0.7 for a in asked):
            continue
        asked.append(words)
        keep.append(q)
    if keep:
        _step("suggest", "Questions to ask next", questions=keep[:3])
    return {}


def sources_of(evidence: list[dict]) -> list[dict]:
    return [{"n": i, "document_id": e["document_id"], "title": e["title"], "doc_type": e["doc_type"], "page": e["page"],
             "section": e["section"], "text": e["text"][:1200]} for i, e in enumerate(evidence, 1)]
