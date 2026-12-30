"""A friendly line before an answer and one after it.

Code writes both from the fixed lines below. No model is asked, so the first line is there as soon as the question is kept, and no prompt changes.
The lines travel beside the answer and never inside it. The check, the saved answer, a copy, an export and the evals do not have them.
They hold no fact, number, title or author, and they promise nothing about what the library holds.

Used only when the owner has turned on FEATURE_WARMTH and PERSONALISE_ASK, so that a reader can always turn it off.
"""
import re
import uuid
from dataclasses import dataclass
from typing import Literal

from .. import db, errors, log, tracing
from ..config import settings
from ..retrieval.search import Scope
from . import authors, guard, kinds
from .personal import Profile

_log = log.get()

WAIT = 20         # seconds without a word of the answer, after which the page says once that the work goes on
NAME_EVERY = 3    # the name stands in the first, fourth and seventh answer of a conversation. In every one it sounds like a machine
TOPIC_WORDS = 6

# A part in [ ] goes when its slot is empty. The first line of `ask` is the only compliment.
LINES = {
    "ask": ("Good question[, {name}]. Let me check {place}[ on {topic}].", "Let me see what {place} has[ on {topic}][, {name}].", "Sure[, {name}]. I'll look through {place}[ for {topic}].",
            "I'll look that up in {place}[, {name}].", "Right[, {name}]. Let me find the pages[ on {topic}].", "Let me look into that for you[, {name}]."),
    "sum": ("Sure[, {name}]. I'll look for the key points.", "Let me gather the main points[, {name}].", "I'll read for the main ideas[, {name}].", "Of course[, {name}]. Let me pull that together."),
    "cmp": ("Let me look at each side for you[, {name}].", "Sure[, {name}]. I'll check what {place} has on each.", "I'll look for how they differ[, {name}].", "Let me look them up together[, {name}]."),
    "list": ("Let me look along the shelves[, {name}].", "Sure[, {name}]. I'll check the catalogue.", "I'll see which ones fit[, {name}].", "Let me look for those[, {name}]."),
    "more": ("Sure[, {name}], digging into that now.", "Let me follow that up[, {name}].", "On it[, {name}].", "I'll look further into that[, {name}].", "Let me check that too[, {name}].", "Of course[, {name}]. One moment."),
    "plain": ("Let me check {place}[, {name}].", "I'll look that up[, {name}].", "I'll see what {place} has on this[, {name}].", "Let me look for that[, {name}]."),
    "ok": ("That is what I found in {place}.", "I hope that helps.", "You can ask me to go deeper on any part.", "If one part is unclear, ask me about it.", "That is the short tour. Ask on if you want more.", "I can look further if you want more on this."),
    "exec": ("Say the first line aloud once, and see whether it holds.", "The facts that only you know would make this stronger.", "Change the budget or the time, and I will look again.", "Try the question below before somebody asks it in the meeting."),
    "coach": ("Say it aloud once, and listen for the place where you stop.", "Now close it, and say it in your own words.", "Ask me to go deeper on any part.", "If one word is unclear, ask me about it before you use it."),
    "part": ("That is the part I could find. The rest is named above.", "Part of this is still open, as noted above.", "I found some of it. Other words may find the rest.", "That covers part of your question. You can ask about the rest separately."),
    "none": ("Other words may help. You can also name a book or an author.", "Try asking it another way, or start with a broader question.", "If you know a book that covers this, name it and ask again.", "A related question may lead there."),
    "care": ("Please read the note above before you rely on this.", "Not all of this is confirmed, so check the pages first.", "Take this one with care. The note above says why.", "Open the cited pages before you use this."),
    "time": ("Sorry, that took too long on my side.", "Sorry, I ran out of time on this one.", "Sorry, that was too slow.", "Sorry, the answer did not come in time."),
    "stop": ("Sorry, I could not finish this one.", "Sorry, something stopped me on the way.", "Sorry, this answer did not work out.", "Sorry, I had to stop before the end."),
    "next": ("Want to go on? Try one of these.", "Here is where you could go next.", "You could also ask:", "More on this:"),
    "wait": ("Still working on it.", "Still reading.", "This one takes a little longer.", "Still on it, thank you for waiting."),
}

# Only questions whose subject stands in one place. Any other question gets a line without its subject.
TOPIC = re.compile(r"^(?:why (?:is|are) (?P<a>.+?) (?:so )?(?:important|useful|needed|necessary|hard|difficult)\b.*|what (?:is|are) (?P<b>.+?)|how (?:does|do) (?P<c>.+?) work"
                   r"|explain (?P<d>.+?)|tell me about (?P<e>.+?)|what (?:does|do) (?P<f>.+?) mean)\s*[?.!]*$", re.I)
WORD = re.compile(r"(?:[^\W\d_A-Z]+(?:-[^\W\d_A-Z]+)*|[A-Z]{2,5})")  # small letters, or a short name in capitals such as RAG
# With one of these it is a sentence and not a subject, or it is about somebody.
NOT_IN_TOPIC = set("a an and or but if when where why how what who whom whose which that than to for from with without by at as into about i me my mine we us our you your he him his she her they them their it its this these those is are was were be do does did not no used between".split())
GRAVE = re.compile(r"\b(?:di(?:e|es|ed|ying)|deaths?|dead|suicid\w*|self-harm|cancers?|tumou?rs?|ill(?:ness(?:es)?)?|diseases?|depress\w*|grie(?:f|v\w+)|mourn\w*|funerals?|miscarriages?|abus\w*|assault\w*|rape\w*|kill\w*|murder\w*|genocide\w*|holocaust|wars?|terroris\w*|tortur\w*|overdos\w*|divorc\w*)\b", re.I)

NAME = re.compile(r"[^\W\d_]+(?:[ '’-][^\W\d_]+)*")
NO_NAME = {"dr", "mr", "mrs", "ms", "mx", "prof", "professor", "sir", "admin", "administrator", "owner", "user", "guest", "root", "test", "the", "library", "bookhound", "me"}


@dataclass(frozen=True)
class Warmth:
    level: Literal["off", "light", "warm"] = "off"
    name: str = ""


OFF = Warmth()


def _name(text: str) -> str:
    text = " ".join(text.split())
    return text if 2 <= len(text) <= 20 and NAME.fullmatch(text) and text.lower() not in NO_NAME else ""


def called(p: Profile, user: str) -> str:
    """What to call this reader: the name they chose, or the first word of the name on their account. Never the name they sign in with."""
    if not p.use_name:
        return ""
    if p.call_me:
        return _name(p.call_me)
    account = db.one("SELECT name FROM accounts WHERE user_id=%s", (user,))
    return _name((account["name"].split() or [""])[0]) if account else ""


def is_on() -> bool:
    return settings().feature_warmth and settings().personalise_ask


def of(p: Profile, user: str) -> Warmth:
    if not is_on() or p.warmth == "off":
        return OFF
    return Warmth(p.warmth, called(p, user))


def topic(question: str, scope: Scope) -> str:
    """The subject in the reader's own words, or nothing when it could sound odd. A title or an author stays out, because the line would then speak of the library's content."""
    m = TOPIC.match(" ".join(question.split()))
    said = next(filter(None, m.groupdict().values()), "") if m else ""
    each = said.split()
    if not said or len(each) > TOPIC_WORDS or not all(WORD.fullmatch(w) for w in each) or NOT_IN_TOPIC & {w.lower() for w in each}:
        return ""
    known = authors.catalogue(scope)
    w = authors.title_words(said)
    if any(w[i:j] in known.titles for i in range(len(w)) for j in range(i + 2, len(w) + 1)) or any(x in known.surnames for x in authors.words(said)):
        return ""
    return said


def _pool(question: str, turn: int, document: bool) -> str | None:
    """Which lines fit. None when no line should stand there: a greeting has its own reply, and a question for no book is turned away at once."""
    q = question.strip()
    if kinds.small_talk(q) or (settings().books_only and guard.by_rule(q)):
        return None
    if GRAVE.search(q):
        return "plain"
    if kinds.COMPARES.search(q):
        return "cmp"
    if kinds.WHICH.search(q) and not document:
        return "list"
    if authors.SUMMARISES.search(q):
        return "sum"
    return "more" if turn else "ask"


def fill(line: str, **slots: str) -> str:
    """Drops each part in [ ] whose slot is empty, and fills in the rest."""
    line = re.sub(r"\[([^\]]*\{(\w+)\}[^\]]*)\]", lambda m: m[1] if slots.get(m[2]) else "", line)
    return re.sub(r"\{(\w+)\}", lambda m: slots[m[1]], line)


class Wrapper:
    """The lines of one answer. Which line it is follows from the conversation and the turn, so the same one never comes back within three answers."""

    def __init__(self, question: str, scope: Scope, w: Warmth, conversation: uuid.UUID, turn: int, persona: str = ""):
        self.fine = persona if persona in ("exec", "coach") else "ok"
        self.w, self.at = w, conversation.int + turn
        self.place = "this document" if scope.document_id else "this notebook" if scope.notebook_id else "your library"
        self.pool = _pool(question, turn, bool(scope.document_id))
        self.about = topic(question, scope) if self.pool == "ask" else ""
        self.name = w.name if turn % NAME_EVERY == 0 else ""

    def _line(self, pool: str) -> tuple[str, str]:
        lines = [(f"{pool}.{i}", x) for i, x in enumerate(LINES[pool], 1)]
        if pool == "ask" and self.w.level == "light":
            lines = lines[1:]  # without the compliment
        code, line = lines[self.at % len(lines)]
        return code, fill(line, name=self.name, topic=self.about, place=self.place)

    def opening(self) -> dict | None:
        if not self.pool:
            return None
        code, text = self._line(self.pool)
        return {"id": code, "text": text, "wait": self._line("wait")[1], "after": WAIT, "sorry": {"timeout": self._line("time")[1], "other": self._line("stop")[1]}}

    def closing(self, checks: dict, gaps: list[str]) -> dict | None:
        """By what came of it. Nothing after a question back to the reader, which has to stay the last word, and nothing after a question for no book."""
        if self.w.level != "warm" or not self.pool or checks.get("asked_back") or checks.get("outside"):
            return None
        pool = "none" if not checks["answered"] else "care" if checks.get("unsupported") or checks.get("withdrawn") or not checks.get("complete", True) else "part" if gaps else self.fine
        code, text = self._line(pool)
        return {"id": code, "text": text, "lead": self._line("next")[1]}


def _turn(rid: str, user: str) -> tuple[uuid.UUID, int]:
    """The conversation this answer belongs to, and how many came before it."""
    r = db.one("""SELECT r.thread_id AS first, (SELECT count(*) FROM agent_runs o WHERE o.user_id=r.user_id AND o.id<>r.id AND (o.id=r.thread_id OR o.thread_id=r.thread_id))::int AS before
                  FROM agent_runs r WHERE r.id=%s AND r.user_id=%s""", (rid, user))
    return (r["first"], r["before"]) if r and r["first"] else (uuid.UUID(rid), 0)


def wrap(question: str, scope: Scope, w: Warmth, rid: str, keep: bool = True, persona: str = "") -> Wrapper | None:
    """The lines for this answer, or None. A failure here costs a friendly word and never the answer."""
    if w.level == "off":
        return None
    try:
        return Wrapper(question, scope, w, *(_turn(rid, scope.user) if keep else (uuid.UUID(rid), 0)), persona)
    except Exception as e:
        _log.warning("warmth.failed", exc=e, component="agent", code=errors.classify(e).code)
        return None


def codes(w: Warmth, opening: dict | None, closing: dict | None) -> dict:
    """For the trace: which lines were shown, and never what they say."""
    return {k: tracing.Code(v) for k, v in {"warmth": w.level, "opener": (opening or {}).get("id"), "closer": (closing or {}).get("id")}.items() if v} if w.level != "off" else {}
