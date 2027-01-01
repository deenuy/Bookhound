"""The steps of the graph. Each takes the state and returns what changed."""
import re
import textwrap
import time
from dataclasses import replace

from langgraph.config import get_stream_writer
from pydantic import ValidationError

from .. import db, errors, log, prompts, tools, tracing
from ..config import settings
from ..llm import decide, models, offline
from ..retrieval import search
from ..tools import ToolCall
from . import authors, blocks, kinds, numbers, personal
from . import guard as door
from .state import FollowUps, Plan, Reflection, State, Verdicts

_log = log.get()

MAX_EVIDENCE = 14
NOT_FOUND = "Your library does not seem to answer this."  # every refusal starts with it, and then says what was searched
TOOL_LIST = "\n".join(f"{t.name}: {t.about}" for t in tools.TOOLS.values())


def _by(names: list[str]) -> str:
    return ", by " + ", ".join(names[:4]) + (" and others" if len(names) > 4 else "") if names else ""


def _passages(evidence: list[dict], limit: int = 2400, by: bool = False) -> str:
    return "\n\n".join(f"[{i}] {e['title']}{_by(e.get('authors') or []) if by else ''}, page {e['page']}{', ' + e['section'] if e['section'] else ''}\n{e['text'][:limit]}"
                       for i, e in enumerate(evidence, 1))


def _step(name: str, text: str, **detail) -> None:
    get_stream_writer()({"type": "step", "name": name, "text": text, **detail})


def guard(s: State) -> State:
    """Lets questions for the books through. What no book can answer ends here, with a reply that code wrote. See guard.py."""
    if settings().answer_mode == "blocks" and kinds.small_talk(s["question"]):
        return {"outside": None}  # `author` greets back
    why = door.outside(s["question"], s.get("earlier", []), bool(s["scope"].document_id), s.get("door", ""))
    if settings().books_only:
        tracing.note(guard=tracing.Code(why or "books"))
    if not why:
        return {"outside": None}
    _step("guard", "Not a question for your books", outside=why)
    return _answered(s | {"named": None}, "unanswerable", [blocks.Abstain(reason=door.REASON, library_boundary=door.REPLIES[why])]) | {
        "answer": f"{door.REASON} {door.REPLIES[why]}", "outside": why, "evidence": [], "revisions": 0, "checked": time.monotonic(),
        "checks": {"answered": False, "outside": why, "claims": 0, "unsupported": []}}


def author(s: State) -> State:
    """Finds the person whose words are asked for, before any model is used. When several people fit, the reader is asked and the run ends here."""
    if settings().answer_mode == "blocks" and (reply := kinds.small_talk(s["question"])):
        return _answered(s, "chit_chat", [blocks.Markdown(text=reply, own=True)]) | {"named": None, "evidence": [], "revisions": 0, "checked": time.monotonic(),
                                                                                    "checks": {"answered": True, "claims": 0, "supported": 0, "unsupported": [], "complete": True}}
    # With one book open the question is about that book, whoever is named.
    n = None if s["scope"].document_id else authors.resolve(s["question"], authors.catalogue(s["scope"]), s.get("earlier", []))
    if not n:
        return {"named": None, "asked": s["question"]}
    if n.status == "ask":
        text = (f"I found no author called “{n.asked}” in your library. Did you mean {'one of these' if len(n.people) > 1 else 'this one'}?" if not n.close else
                f"I found {len(n.people)} authors in your library who could be “{n.asked}”. Which one did you mean?")
        if len(n.people) > authors.MAX_CHOICES:
            text += " These have the most books here. If it is someone else, write the first name too."
        _step("author", "Asking which author is meant", choices=n.choices)
        return {"named": n, "answer": text, "evidence": [], "revisions": 0, "checked": time.monotonic(),
                "checks": {"answered": False, "asked_back": True, "claims": 0, "unsupported": []}}
    books = f"{len(n.documents)} {'book' if len(n.documents) == 1 else 'books'} {n.whose}"
    _step("author", f"I found no book by “{n.asked}”, so I search the whole library" if n.status == "unknown" else f"{n.why} Searching the {books}".strip())
    return {"named": n, "question": n.question, "asked": s["question"]}


def _reader(s: State) -> personal.Notes:
    """For the planner and the writer only. `verify` judges without knowing who asks."""
    return s.get("personal") or personal.Notes()


def _known(s: State) -> authors.Named | None:
    n = s.get("named")
    return n if n and n.status == "known" else None


def _too_close(query: str, tried: list[str]) -> bool:
    words = set(offline.terms(query))
    return any(words and len(words & t) / len(words | t) > 0.8 for t in (set(offline.terms(q)) for q in tried))


def _inside(calls: list[ToolCall], n: authors.Named, question: str, parts: list[str]) -> list[ToolCall]:
    """The same searches inside the books of the author, without the name, and one more for each part that no search covers."""
    out: list[ToolCall] = []
    for c in calls:
        if c.tool in ("search_passages", "search_library"):
            c = c.model_copy(update={"tool": "search_passages", "query": authors.look_for(c.query, n) or authors.look_for(question, n) or next(iter(n.titles), question), "doc_type": None,
                                     "document_id": c.document_id if c.document_id in n.documents else None})
            if _too_close(c.query, [o.query for o in out]):
                continue
        out.append(c)
    for p in parts:
        if (words := authors.look_for(p, n)) and not any(offline.overlap(words, o.query) >= 0.6 for o in out):
            out.append(ToolCall(tool="search_passages", why=f"find passages on {words}"[:80], query=words))
    return out[:4]


def plan(s: State) -> State:
    q, n = s["question"], _known(s)
    if s.get("known"):  # the same question in the other length: the pages are there already
        _step("plan", "The same pages, in the other length", again=True)
        return {"question": q, "simple": True, "parts": [q], "calls": [], "evidence": s["known"], "notes": [], "rounds": 0, "revisions": 0}
    fallback = Plan(question=q, simple=True, parts=[q], calls=[ToolCall(tool="search_passages", why="find passages on the question", query=q)])
    if models.is_offline():
        pieces = [p.strip(" ?") for p in re.split(r"\?\s+|;|\band (?=how|what|why|when)", q) if len(p.split()) > 2]
        p = fallback if len(pieces) < 2 else Plan(question=q, simple=False, parts=pieces, calls=[ToolCall(tool="search_passages", why=x[:60], query=x) for x in pieces[:4]])
    else:
        context = "\n".join(f"Q: {h['question']}\nA: {h['answer'][:600]}" for h in s.get("history", [])[-2:])
        if s["scope"].document_id:
            d = db.one("SELECT title FROM documents WHERE id=%s", (s["scope"].document_id,))
            context += f"\nThe reader has document {s['scope'].document_id} open ({d['title']}) at page {s.get('page') or 1}. Search only that document."
        if n:
            context += f"\nThe books {n.whose} are chosen already, and every search looks only there. Search for the topic, without the name."
        try:
            p = models.ask_json("plan", Plan, prompts.get("plan", tools=TOOL_LIST) + s.get("cover", "") + _reader(s).plan, f"{context}\n\nQuestion: {q}")
        except Exception as e:  # a failed plan degrades to plain search
            _log.warning("plan.failed", exc=e, component="agent", code=errors.classify(e).code)
            _step("plan", f"Planner failed, searching directly ({type(e).__name__})")
            p = fallback
    if n:
        p.calls = _inside(p.calls, n, p.question, p.parts if len(p.parts) > 1 else [])
    _step("plan", "One search should answer this" if p.simple else f"Split into {len(p.parts)} parts", parts=p.parts)
    return {"question": p.question, "simple": p.simple, "parts": p.parts, "calls": p.calls, "evidence": [], "notes": [], "rounds": 0, "revisions": 0}


def act(s: State) -> State:
    evidence, notes, tried = list(s["evidence"]), list(s["notes"]), list(s.get("tried", []))
    scope = replace(s["scope"], documents=tuple(n.documents)) if (n := _known(s)) else s["scope"]
    seen = {(e["document_id"], e["page"], e["text"][:80]) for e in evidence}
    share = max(3, (MAX_EVIDENCE - len(evidence)) // max(len(s["calls"]), 1))  # every part gets room
    for call in s["calls"]:
        if call.tool == "search_passages" and _too_close(call.query, tried):
            notes.append(f"{call.tool}({call.query}): skipped, too close to an earlier query. Use different words")
            continue
        found, note = tools.run(call, scope)
        if call.tool == "search_library" and s["rounds"]:  # a second try goes by another way: first the book, then the passages in it
            if books := tuple(d["id"] for d in search.search_library(call.query, scope, k=3)):
                found, inside = tools.run(call.model_copy(update={"tool": "search_passages"}), replace(scope, documents=books))
                note += f"\nInside the first {len(books)}: {inside}"
        fresh = [e for e in found if (e["document_id"], e["page"], e["text"][:80]) not in seen][:share]
        fresh = fresh[: MAX_EVIDENCE - len(evidence)]
        seen |= {(e["document_id"], e["page"], e["text"][:80]) for e in fresh}
        evidence += fresh
        notes.append(f"{call.tool}({call.query if call.tool in tools.NEED_WORDS else call.document_id}): {note}")
        _step("act", call.why, tool=call.tool, query=call.query, found=len(fresh),
              books=[{"id": i, "title": t} for i, t in {e["document_id"]: e["title"] for e in fresh}.items()])
    if new := list({e["document_id"] for e in evidence if "authors" not in e}):  # the writer must know whose words these are
        who = {r["id"]: r["authors"] for r in db.rows("SELECT id, authors FROM documents WHERE id = ANY(%s)", (new,))}
        evidence = [e if "authors" in e else e | {"authors": who.get(e["document_id"], [])} for e in evidence]
    get_stream_writer()({"type": "sources", "sources": sources_of(evidence)})
    return {"evidence": evidence, "notes": notes, "rounds": s["rounds"] + 1, "first_found": s.get("first_found", len(evidence)), "tried": tried + [c.query for c in s["calls"] if c.tool == "search_passages"]}


def reflect(s: State) -> State:
    if models.is_offline():
        text = " ".join(e["text"] for e in s["evidence"])
        r = Reflection(missing=[p for p in s["parts"] if offline.overlap(p, text) < 0.5])
        r.calls = [ToolCall(tool="search_library", why=f"look for a document on {m[:40]}", query=m) for m in r.missing[:3]]
    elif decide.sufficient(s["question"], s["parts"], s["evidence"]):
        r = Reflection(missing=[])
    else:
        try:
            r = models.ask_json("reflect", Reflection, prompts.get("reflect", tools=TOOL_LIST) + s.get("leave", ""), f"Question: {s['question']}\nParts: {s['parts']}\nCalls so far:\n" +
                                "\n".join(s["notes"]) + f"\n\nPassages:\n{_passages(s['evidence'], 700)}")
            decide.settle({p: p not in r.missing for p in s["parts"]}, "sufficient")
        except Exception as e:  # a model that can not reflect leaves the question as it is, which the reader is told about
            _log.warning("reflect.failed", exc=e, component="agent", code=errors.classify(e).code)
            r = Reflection(missing=[])
    _step("reflect", "Enough to write" if not r.missing else "Still missing: " + ", ".join(r.missing))
    return {"calls": _another_way(r, s) if r.missing else []}


def _another_way(r: Reflection, s: State) -> list[ToolCall]:
    """The same search again finds the same passages. So a new round needs new words, or it goes through the titles and summaries of books.
    With an author's books chosen there is nowhere else to look, and the reader is told what is missing."""
    n = _known(s)
    calls = [c for c in (_inside(r.calls, n, s["question"], []) if n else r.calls) if c.tool != "search_passages" or not _too_close(c.query, s.get("tried", []))]
    return calls if calls or n else [ToolCall(tool="search_library", why=f"look for a book on {m}"[:80], query=m) for m in r.missing[:2]]


# An answer that opens by saying what the passages do not hold is a refusal, whatever follows.
REFUSES = re.compile(r"^(?:based on [^,.]{0,60}, )?(?:the|these|your|none of the)\s+(?:[\w-]+ ){0,2}(?:passages|text|texts|sources|excerpts|library|documents)\b[^.]{0,80}?\b(?:do|does|did) not\b", re.I)
# Lines that code adds to an answer. They are true by themselves and are not checked against a passage.
OWN = re.compile(r"^(?:I read “|I searched the books by |I found no book by “|“[^”]+” is not by |The passages I read )")


def _refuses(text: str) -> bool:
    return "NOT_FOUND" in text or bool(REFUSES.match(text.strip()))


def _count(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def _refusal(s: State) -> str:
    return f"{NOT_FOUND} {_searched(s)}"


def _searched(s: State) -> str:
    """What was searched, so that the reader can tell a gap in the library from a search that went wrong."""
    n, e = s.get("named"), s["evidence"]
    read = f"I read {_count(len(e), 'passage')} from {_count(len({x['document_id'] for x in e}), 'book')}" if e else ""
    if n and n.status == "unknown":
        return f"I found no book by “{n.asked}”. " + (f"{read} by other people, and none of them covers it." if e else "The search found no passage in other books either.")
    if n:
        return " ".join(filter(None, [n.why, f"{read} {n.whose}, and none of them covers it." if e else f"The search found no passage in the books {n.whose}."]))
    return f"{read}, and none of them covers it." if e else "The search found no passage on it."


def _notes(gaps: list[str], n: authors.Named | None) -> tuple[str, list[str]]:
    """What the reader has to know about an answer: how a name was read, and which parts are not covered."""
    first = "" if not n else n.why if n.status == "known" else f"I found no book by “{n.asked}” in your library, so this comes from books by other people."
    return first, [f"The passages I read do not cover this part: {g}." for g in gaps]


def _answered(s: State, kind: str, made: list, gaps: list[str] = (), draft: str | None = None, **about) -> State:
    """The answer in both forms. The text says how a name was read before anything else, as it always did. The blocks begin with the answer, and the note follows."""
    first, last = _notes(gaps, s.get("named"))
    text = blocks.as_text(made)
    lines = [x for x in (first, *last) if x]
    everything = made + ([blocks.Markdown(text="\n\n".join(lines), own=True)] if lines else [])
    form = {"fallback": False, "invalid": 0, "ok": not kinds.problems("unanswerable" if made[0].type == "abstain" else kind, blocks.dump(made), about.pop("things", []))} | about
    if settings().answer_mode == "blocks":
        get_stream_writer()({"type": "blocks", "blocks": blocks.dump(everything)})
    tracing.note(intent=tracing.Code(kind), answer_block_types=[tracing.Code(b.type) for b in made], format_fallback=form["fallback"], invalid_citation_count=form["invalid"])
    return {"answer": "\n\n".join(filter(None, [first, text, *last])), "answer_blocks": blocks.dump(everything), "kind": kind, "draft": text if draft is None else draft, "gaps": list(gaps), "format": form}


def _declined(s: State, kind: str) -> State:
    out = _answered(s | {"named": None}, kind, [blocks.Abstain(reason=NOT_FOUND, library_boundary=_searched(s))])
    return out | {"answer": _refusal(s)}


def _about_the_author(n: authors.Named | None) -> str:
    if not n:
        return ""
    if n.status == "unknown":
        return f"\n\nNo book by {n.asked} is in the library. Answer from the passages, and do not say that {n.asked} said it."
    if n.titles:
        return f"\n\nThe passages are from the book {n.whose}, which the question asks for."
    return f"\n\nThe passages are from books by {' and '.join(n.people)}. When a book has several authors, write what the book says, and not what one of them says."


# A small model sometimes goes on after its answer and copies what it was told to repair, or talks about the draft. The reader knows of no draft.
ECHO = re.compile(r"(?:^|\n)[^\n]*(?:these statements are not supported by their citations|\bfix or remove them\b).*", re.I | re.S)
ABOUT_THE_DRAFT = re.compile(r"\byour draft\b|\bthe draft (?:contains?|has|says|states|suggest(?:s|ed)|claim(?:s|ed))\b", re.I)


def _without_echo(text: str) -> str:
    return "\n\n".join(p for p in ECHO.sub("", text).split("\n\n") if not ABOUT_THE_DRAFT.search(p)).strip()


def _prompt(s: State, question: str) -> str:
    have = "\n\nWhat the reader has. The page shows it already, so do not repeat it as a reason:\n" + "\n".join(f"- {g['text']}" for g in s["given"]) if s.get("given") else ""
    return f"Question: {question}{s.get('purpose', '')}{have}\n\nPassages:\n{_passages(s['evidence'], by=True)}{_about_the_author(s.get('named'))}{s.get('ending', '')}"


def _repairs(s: State, critique: list[dict]) -> str:
    if not critique:
        return ""
    return (f"\n\nYour draft:\n{s['draft']}\n\nThese statements are not supported by their citations. Fix or remove them:\n" +
            "\n".join(f"- {c['text']} ({c['reason']})" for c in critique) + "\n\nWrite only the finished answer. Do not mention the draft or this list.")


def write(s: State) -> State:
    """The answer in blocks that fit the question. When the form can not be filled in twice, the answer is running text, so a matter of form never costs the reader the answer."""
    critique, on = s.get("checks", {}).get("unsupported", []), settings().answer_mode == "blocks"
    kind = s.get("kind") or kinds.of(s.get("asked", s["question"]), s["question"], s.get("named"), bool(s["scope"].document_id), s.get("earlier", []))
    _step("write", "Revising unsupported statements" if critique else "Writing from the passages")
    if kind == "navigational" and on and not models.is_offline():
        return _books(s, kind)
    if not s["evidence"]:
        return _declined(s, kind)
    if on and not models.is_offline() and not s.get("format", {}).get("fallback"):
        if (out := _in_blocks(s, kind, critique)) is not None:
            return out
        _log.warning("write.form_not_usable", component="agent", kind=kind)
    return _in_text(s, kind, critique)


REFUSED = object()
NO_ANSWER = re.compile(r'[^\[\]]*(?:\[\s*\{\s*)?[^\[\]]*"text"\s*:\s*"\s*NOT_FOUND')  # as the first text of the form
MAY_REFUSE = re.compile(r"(?:NOT|based on|the|these|your|none)\b", re.I)
SHOW_EVERY = 0.12  # seconds between two looks at a form that is being written


def _size(s: State, part: bool = False) -> blocks.Size:
    """Room for the answer, or for one part of it when each part is answered alone. A number of sentences is then shared out."""
    size = personal.size_for(s.get("asked") or s["question"], _reader(s))
    return max(1, size // max(len(s["parts"][:4]), 1)) if part and isinstance(size, int) else size


def _fill(s: State, kind: str, things: list[str], asked: str, show: bool = True):
    """(blocks, parts not covered, citations dropped), REFUSED when the passages hold no answer, or None when two tries gave no usable form."""
    from .graph import MAX_SECONDS
    size = _size(s, part=not show)
    form, maker, emit, wrong = blocks.form(kind, things, size), blocks.Maker(s["evidence"]), get_stream_writer(), ""
    name = kinds.KINDS[kind].prompt
    system = prompts.get(name, fields=blocks.told(kind, things, size)) + _reader(s).write
    for attempt in (1, 2):
        if attempt == 2 and time.monotonic() - s["started"] > MAX_SECONDS:
            return None
        text, shown, looked = "", None, time.monotonic()
        try:
            stream = models.stream_json(name, form, system, asked + (f"\n\nYour last form could not be used: {wrong}. Fill it in again." if wrong else ""))
            for t in stream:
                text += t
                if NO_ANSWER.match(text):
                    stream.close()
                    return REFUSED
                if show and (now := time.monotonic()) - looked > SHOW_EVERY:
                    looked = now
                    so_far = blocks.half(text)
                    # A sentence that may still turn out to be a refusal is not shown until it is clear.
                    if (first := next(blocks.texts(so_far), "")) and (REFUSES.match(first) or (len(first) < 80 and MAY_REFUSE.match(first))):
                        continue
                    if (half := blocks.dump(maker.make(kind, so_far, things))) and half != shown:
                        shown = half
                        emit({"type": "blocks", "blocks": half, "draft": True})
            f = form.model_validate_json(text).model_dump()
        except ValidationError as e:
            wrong = "; ".join(f"{'.'.join(map(str, p['loc'])) or 'form'}: {p['type']}" for p in e.errors(include_input=False)[:5])
            continue
        except (InterruptedError, tracing.Expected):
            raise
        except Exception as e:  # a server that can not do this. When it is down altogether, the running text fails too and says so
            _log.warning("write.form_failed", exc=e, component="agent", code=errors.classify(e).code)
            return None
        if REFUSES.match(next(blocks.texts(f), "")):
            return REFUSED
        # What the passages do not hold is told once, by code. NOT_FOUND can also stand further on, beside something that was answered.
        f = blocks.without(f, lambda t: "NOT_FOUND" in t or bool(GAP.match(t)))
        made = maker.make(kind, f, things)
        if not made or not any(blocks.statements(b) or b.type == "markdown" for b in made):
            return REFUSED
        uneven = ["every row of the table needs one entry in cells for each of the two to four things that are compared, and `of` has to be the name of that thing, the same in every row"] if maker.uneven else []
        if lacks := kinds.problems(kind, blocks.dump(made), things) + uneven:
            wrong = "; ".join(lacks)
            continue
        about = " ".join([s["question"], *s["parts"]])
        return made, [g for g in (" ".join(x.split()).rstrip(" .?") for x in f["missing"]) if g and offline.overlap(g, about) >= 0.5], maker.invalid
    return None


def _in_blocks(s: State, kind: str, critique: list[dict]) -> State | None:
    emit = get_stream_writer()
    emit({"type": "reset"})
    things = kinds.compared(s["question"], s.get("named"), s.get("asked", "")) if {"table", "options"} & set(kinds.KINDS[kind].fields) else []
    r = _fill(s, kind, things, _prompt(s, s["question"]) + _repairs(s, critique))
    if r is None:
        return None
    if r is REFUSED and critique and s["checks"]["supported"]:  # what was supported is worth more than a refusal
        return {}
    if r is REFUSED and len(s["parts"]) > 1 and not critique:
        # One part without evidence can turn the whole answer into a refusal. Asked alone, the other parts are answered.
        # The question stays beside each part: "techniques recommended" by itself was answered from passages on any subject.
        _step("write", "Answering each part by itself")
        good, bad, invalid, simple = [], [], 0, kind if kind in ("known_item", "author_scoped") else "topical"
        for p in s["parts"][:4]:
            alone = _fill(s, simple, [], _prompt(s, f"{p} (one part of: {s['question']})"), show=False)
            if alone in (None, REFUSED):
                bad.append(p.rstrip(" .?"))
            else:
                good, invalid = good + alone[0], invalid + alone[2]
        r, things = (blocks.joined(good), bad, invalid) if good else REFUSED, []
    if r is REFUSED:
        return _declined(s, kind)
    made, gaps, invalid = r
    if any(ABOUT_THE_DRAFT.search(c.text) for b in made for c in blocks.statements(b)):
        return {} if critique else None
    out = _answered(s, kind, made, gaps, invalid=invalid, things=things)
    emit({"type": "token", "text": out["answer"]})  # for a page that does not know blocks
    return out


def _in_text(s: State, kind: str, critique: list[dict]) -> State:
    """Running text with numbers in brackets: the only form before there were blocks, and what is left when a model can not fill in a form."""
    fallback = {"fallback": True, "ok": False}

    def done(text: str, gaps: list[str]) -> State:
        return _answered(s, kind, [blocks.markdown(text, s["evidence"])], gaps, draft=text, **fallback)

    if models.is_offline():
        text = offline.write(s["question"], [e["text"] for e in s["evidence"]])
        return done(text, []) if text else _declined(s, kind)
    emit = get_stream_writer()
    emit({"type": "reset"})
    text = ""
    for t in models.stream_text("write", prompts.get("write") + _reader(s).write, _prompt(s, s["question"]) + _repairs(s, critique)):
        text += t
        emit({"type": "token", "text": t})
    if critique and not (text := _without_echo(text)):
        return {}
    if critique and _refuses(text) and s["checks"]["supported"]:  # what was supported is worth more than a refusal
        return {}
    gaps = s.get("gaps", [])
    if not critique and _refuses(text) and len(s["parts"]) > 1:
        _step("write", "Answering each part by itself")
        alone = [(p, "".join(models.stream_text("write", prompts.get("write") + _reader(s).write, _prompt(s, f"{p} (one part of: {s['question']})"))).strip()) for p in s["parts"][:4]]
        good, bad = [a for _, a in alone if not _refuses(a)], [p.rstrip(" .?") for p, a in alone if _refuses(a)]
        if good:
            text, gaps = "\n\n".join(good), bad
    return _declined(s, kind) if "NOT_FOUND" in text else done(text.strip(), gaps)


MAX_BOOKS = 20


def _books(s: State, kind: str) -> State:
    """A list from the catalogue. The model says at most which of the books found are about the subject, and never writes a title."""
    n, about = s.get("named"), kinds.subject(s["question"], s.get("named"))
    if n and n.status == "unknown":
        return _declined(s, kind)
    scope = replace(s["scope"], documents=tuple(n.documents)) if n else s["scope"]
    where, params = scope.where()
    pages: dict[int, list[int]] = {}
    for i, e in enumerate(s["evidence"], 1):
        mine = pages.setdefault(e["document_id"], [])
        if e["page"] not in {s["evidence"][k - 1]["page"] for k in mine}:
            mine.append(i)
    ids = list(n.documents) if n and not about else list(dict.fromkeys([*pages, *(d["id"] for d in search.search_library(about or s["question"], scope, k=8))]))[:12]
    rows = {r["id"]: r for r in db.rows(f"SELECT d.id, d.title, d.authors, d.year, d.summary FROM documents d WHERE {where} AND d.id = ANY(%(ids)s)", params | {"ids": ids})}
    found = [rows[i] for i in ids if i in rows]
    if about and found:
        listing = "\n\n".join(f"[{i}] {d['title']}{_by(d['authors'])}{', ' + str(d['year']) if d['year'] else ''}. {(d['summary'] or '')[:240]}" +
                              (f"\nFrom page {s['evidence'][k[0] - 1]['page']}: {s['evidence'][k[0] - 1]['text'][:300]}" if (k := pages.get(d["id"])) else "") for i, d in enumerate(found, 1))
        try:
            picked = models.ask_json("pick_books", blocks.form(kind), prompts.get("pick_books", fields=blocks.told(kind)), f"Question: {s['question']}\n\nBooks:\n{listing}").books
            found = [found[i - 1] for i in dict.fromkeys(picked) if 1 <= i <= len(found)]
        except Exception as e:  # then the books that a search inside them found, which is a fact and not an opinion
            _log.warning("pick_books.failed", exc=e, component="agent", code=errors.classify(e).code)
            found = [d for d in found if d["id"] in pages]
    else:
        found = sorted(found, key=lambda d: (-(d["year"] or 0), d["title"]))
    found = list({(d["title"].lower(), tuple(d["authors"])): d for d in reversed(found)}.values())[::-1]  # a PDF and an EPUB of one book are one line
    if not found:
        return _declined(s, kind)
    cite = blocks.Maker(s["evidence"]).cite
    said = f"{_count(len(found), 'title')} in your library {'is' if len(found) == 1 else 'are'} " + (f"about this{', ' + n.whose if n else ''}." if about else f"{n.whose}." if n else "listed here.")
    said += f" The first {MAX_BOOKS} are shown." if len(found) > MAX_BOOKS else ""
    out = _answered(s, kind, [blocks.Summary(sentences=[blocks.Said(text=said)], own=True), blocks.BookList(items=[
        blocks.Book(document_id=d["id"], title=d["title"], authors=d["authors"], year=d["year"], citations=[cite(i) for i in pages.get(d["id"], [])[:2]]) for d in found[:MAX_BOOKS]])])
    get_stream_writer()({"type": "token", "text": out["answer"]})
    return out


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
        if OWN.match(line):
            continue
        line = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line).replace("**", "").strip()
        if table:
            parts = [", ".join(c.strip() for c in line.strip("|").split("|") if c.strip())]
        else:
            parts = re.split(r"(?<=[.!?])(?<![\s(][A-Z]\.)(?<!^[A-Z]\.)\s+", re.sub(r"([.!?])\s*((?:\[\d+(?:,\s*\d+)*\]\s*)+)", r" \2\1 ", line).strip())
        for s in parts:
            refs = [int(n) for g in re.findall(r"\[([\d,\s]+)\]", s) for n in g.split(",") if n.strip()]
            plain = re.sub(r"\s*\[[\d,\s]+\]", "", s).strip()
            if len(plain.split()) >= 4 and not (plain.endswith(":") and not refs):
                out.append({"text": plain, "refs": refs})
    return out


def _check_with_llm(evidence: list[dict], claims: list[tuple[int, dict]]) -> bool:
    """Fills in the verdicts. Returns False when any claim was left unjudged."""
    used = sorted({r for _, c in claims for r in c["refs"]})
    # With the authors, or "Penhallow explains it" is refused because an author seldom names themselves.
    body = "\n\n".join(f"[{r}] {evidence[r - 1]['title']}{_by(evidence[r - 1].get('authors') or [])}\n{evidence[r - 1]['text'][:3500]}" for r in used)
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


# "The passages do not mention X" credits nobody. "X does not recommend it" does, so a bare "not" is no denial.
DENIES = re.compile(r"\b(?:no|none of the) (?:\w+ )?(?:books?|passages?|sources?|texts?|excerpts?)\b|\b(?:passages?|sources?|library|texts?|excerpts?)\b[^.]{0,40}\b(?:do|does|did|is|are)(?: not|n['’]t)\b"
                    r"|\bnot (?:attributed?|credit(?:ed)?|mention(?:ed)?|named?|found)\b", re.I)


# "The passages say nothing about the price." No page can prove that, so it is not counted, as long as the sentence says nothing else.
GAP = re.compile(r"^(?=.*\b(?:passages?|sources?|excerpts?|library|(?:provided|these|the) texts?)\b)(?=.*(?:\b(?:no|not|none|nor|neither|never|nothing|lacks?|without)\b|n['’]t\b))(?!.*(?:;|,\s*but\b|\balthough\b|\binstead\b|\bbecause\b)).*$", re.I | re.S)


def _credited_wrongly(c: dict, s: State) -> str:
    """A name in a statement has to come from the cited books: as an author, or in the passage itself. The question is no proof of it."""
    n = s.get("named")
    if not n or DENIES.search(c["text"]):
        return ""
    said, cited = f" {' '.join(authors.words(c['text']))} ", [s["evidence"][r - 1] for r in c["refs"]]
    for person in n.people:
        name = authors.words(person)
        name = " ".join(name if n.status == "unknown" else name[-1:])
        if f" {name} " in said and not any(f" {name} " in f" {' '.join(authors.words(' '.join([*e.get('authors', []), e['title'], e['text']])))} " for e in cited):
            return f"the cited passage is not by {person} and does not name them"
    return ""


def cited_statements(s: State) -> list[dict]:
    """The statements to check, from the blocks and not from how they look."""
    out = []
    for b in blocks.read(s["answer_blocks"]):
        if b.type == "markdown" and not b.own:
            out += split_claims(b.text)
        else:
            out += [{"text": x.text, "refs": [c.n for c in x.citations]} for x in blocks.statements(b)]
    return out


def verify(s: State) -> State:
    """Five checks, cheapest first: citations exist, sentences are cited, a table entry is about its column, a named person is in the cited books, cited passages support the claim.
    A briefing has one more before the last: each number stands in a cited passage or in the words of the reader."""
    if s["answer"].startswith(NOT_FOUND):
        return {"checks": {"answered": False, "claims": 0, "unsupported": []}, "checked": time.monotonic()}
    claims, n = [c for c in cited_statements(s) if c["refs"] or not GAP.match(c["text"])], len(s["evidence"])
    astray = {k: v for b in blocks.read(s["answer_blocks"]) if b.type == "compare_table" for k, v in blocks.misplaced(b).items()}
    for c in claims:
        c["ok"], c["reason"] = True, ""
        if any(not 1 <= r <= n for r in c["refs"]):
            c["ok"], c["reason"] = False, "cites a passage that does not exist"
        elif not c["refs"]:
            c["ok"], c["reason"] = False, "has no citation"
        elif c["text"] in astray:
            c["ok"], c["reason"] = False, f"this is about {astray[c['text']]}, which has a column of its own"
        elif wrong := _credited_wrongly(c, s):
            c["ok"], c["reason"] = False, wrong
        elif "typed" in s and (odd := numbers.unknown(c["text"], " ".join([s["typed"], *(s["evidence"][r - 1]["text"] for r in c["refs"])]))):
            c["ok"], c["reason"] = False, f"{numbers.UNKNOWN}: {', '.join(odd)}"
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
    out = {"checks": checks, "checked": time.monotonic(), "revisions": s["revisions"] + 1}
    if s.get("open"):  # a reply to the interviewer. Its marks follow from the points that are backed
        from . import interviewer
        return out | interviewer.finish(s, checks)
    from .graph import after_verify
    arrows = {x.text for b in blocks.read(s["answer_blocks"]) if b.type == "diagram" for x in blocks.statements(b)}
    if any(b["type"] == "brief" for b in s["answer_blocks"] or []):  # a briefing holds without one entry of its table or one line for the meeting
        arrows |= {x.text for b in blocks.read(s["answer_blocks"]) for x in (b.say if b.type == "brief" else blocks.statements(b) if b.type == "compare_table" else [])}
    spare = bad and all(c["text"] in arrows for c in bad)  # a picture without one arrow is still right, and a second draft would cost a minute
    if bad and not spare and after_verify(s | out) == "write":
        return out
    out |= _withdrawn(s, checks) if bad else {}
    if any(b["type"] == "brief" for b in s["answer_blocks"] or []):  # no second draft is left, so now it is known what the reasons carry
        from . import executive
        out |= executive.settle(s | out)
    return out


def _withdrawn(s: State, checks: dict) -> State:
    """No second try is left. In a table a wrong entry reads like a fact about the thing above it, and in a picture nobody sees that an arrow is in doubt, so both go. A sentence stays, and the reader is told which one it is.
    The counts are then about the answer that is shown, and what went is kept beside them."""
    made, wrong = blocks.read(s["answer_blocks"]), {c["text"] for c in checks["unsupported"]}
    kinds_of = {x.text: b.type for b in made if b.type in ("compare_table", "diagram") for x in blocks.statements(b)}
    gone = kinds_of.keys() & wrong
    if not gone:
        return {}
    left = blocks.withdraw(made, gone)
    answer = s["answer"]
    for t in {kinds_of[x] for x in gone}:
        before, after = (blocks.as_text([b for b in x if b.type == t]) for x in (made, left))
        answer = answer.replace(before, after)
    taken = [c | ({"of": "diagram"} if kinds_of[c["text"]] == "diagram" else {}) for c in checks["unsupported"] if c["text"] in gone]
    if arrows := sum("of" in c for c in taken):
        _step("verify", f"Arrows that no passage backs, left out: {arrows}")
    if entries := len(taken) - arrows:
        _step("verify", f"Entries that no passage backs, now Not covered: {entries}")
    kept = all(any(b.type == "compare_table" for b in x) for x in (made, left)) or not any(b.type == "compare_table" for b in made)
    count = lambda x: sum(len(blocks.statements(b)) for b in x if b.type == "diagram")  # noqa: E731
    loose = max(0, count(made) - count(left) - arrows)  # backed, and no longer in the picture, because an arrow between is gone
    return {"answer_blocks": blocks.dump(left), "answer": answer.replace("\n\n\n\n", "\n\n").strip(), "format": s["format"] | {"ok": s["format"]["ok"] and kept},
            "checks": checks | {"claims": checks["claims"] - len(taken) - loose, "supported": checks["supported"] - loose, "unsupported": [c for c in checks["unsupported"] if c["text"] not in gone], "withdrawn": taken}}


MAX_LABEL = 60


def suggest(s: State) -> State:
    """Up to three questions to ask next. The answer is saved and shown before this runs, so a failure here costs nothing else."""
    if not s["evidence"]:
        return {}
    cited = blocks.refs(blocks.read(s["answer_blocks"]))
    unused = [e for i, e in enumerate(s["evidence"], 1) if i not in cited]
    passages = _passages(unused + [e for i, e in enumerate(s["evidence"], 1) if i in cited], 500)
    try:
        found = models.ask_json("suggest", FollowUps, prompts.get("suggest"), f"Question: {s['question']}\n\nAnswer:\n{s['answer']}\n\nPassages:\n{passages}").follow_ups
    except Exception as e:
        _log.warning("suggest.failed", exc=e, component="agent", code=errors.classify(e).code)
        return {}
    # A suggestion must be about what was found, and must not ask the same thing twice.
    everything, asked, keep = " ".join(e["title"] + " " + e["text"] for e in s["evidence"]), [set(offline.terms(s["question"]))], []
    for label, q in ((" ".join(x.label.split()), " ".join(x.query.split())) for x in found):
        words = set(offline.terms(q))
        if not words or not q.endswith("?") or len(q) > 120 or offline.overlap(q, everything) < 0.6 or any(len(words & a) / len(words | a) > 0.7 for a in asked):
            continue
        asked.append(words)
        keep.append({"label": label if 0 < len(label) <= MAX_LABEL else textwrap.shorten(q, MAX_LABEL, placeholder="…"), "query": q})
    if keep:
        _step("suggest", "Questions to ask next", questions=[k["query"] for k in keep[:3]], follow_ups=keep[:3])  # a page that knows no labels reads the questions
    return {}


def sources_of(evidence: list[dict]) -> list[dict]:
    return [{"n": i, "document_id": e["document_id"], "title": e["title"], "doc_type": e["doc_type"], "page": e["page"],
             "section": e["section"], "text": e["text"][:1200]} for i, e in enumerate(evidence, 1)]
