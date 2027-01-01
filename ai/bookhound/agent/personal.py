"""How a reader likes to be answered, as a few lines for the steps that plan and write.

The check of the answer never sees any of this, so a wish can not make a statement count as supported. Layout, citations, what may be
searched and when to refuse stay with the code. An empty profile adds nothing, and the prompts are then what they are without one.

What wins, from the strongest: the rules of the prompt, the question itself, a wish for this answer only, a persona, the saved profile.
Code settles this before the model reads anything, because a small model that is told two things does a little of both.

A profile belongs to one reader. It is used only when the owner has turned on PERSONALISE_ASK.
"""
import json
import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Annotated, Literal

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from .. import db, prompts, record

MOST = 300       # characters of each text that a reader may write. With the two choices this is about five sentences, which a small model still follows
PLANNING = 160   # characters of `about` for the planner, which has to stay quick

# A small model follows a sentence better than a number or a single word.
LENGTH = {"short": "Length: use the fewest words that answer the question.", "balanced": "Length: the direct answer first, then what is needed to understand it.",
          "thorough": "Length: cover every part of the question that the passages cover."}
DEPTH = {"everyday": "Depth: write for a reader who is new to the subject. Explain a term when it first comes up.", "balanced": "Depth: write for a working professional. Explain only uncommon terms.",
         "expert": "Depth: write for an expert. Leave out introductory basics."}
# When the reader's own words speak of the same thing, the choice from the list goes, so that the two can not disagree.
IN_WORDS = {"length": re.compile(r"\b(?:short(?:er)?(?! (?:sentences|words|paragraphs))|brief(?:ly)?|concise(?:ly)?|terse|long(?:er)?|detail(?:s|ed)?|thorough(?:ly)?|(?:one|two|three|four|five|six|\d+) (?:words|sentences?|paragraphs?|lines))\b", re.I),
            "depth": re.compile(r"\b(?:beginners?|experts?|laym[ae]n|basics|advanced|new to|simple terms|plain words)\b", re.I)}

# How many sentences somebody asks for. "Two sentences for each point" says nothing about the whole answer.
MANY = {w: n for n, w in enumerate("one two three four five six seven eight nine ten".split(), 1)}
COUNTED = rf"(?P<n>{'|'.join(MANY)}|\d{{1,2}})(?: \w+)? sentences?\b(?! (?:per|each|for each|a|in each|or more)\b)"
SENTENCES = re.compile(rf"(?<!at least )\b{COUNTED}", re.I)
BRIEF, FULL = re.compile(r"\b(?:short(?:er)?(?! (?:sentences|words|paragraphs))|brief(?:ly)?|concise(?:ly)?|terse)\b", re.I), re.compile(r"\b(?:long(?:er)?(?! (?:sentences|words|paragraphs))|detail(?:s|ed)?|thorough(?:ly)?)\b", re.I)
AGAINST = re.compile(r"\b(?:not|no|never|less|fewer|without|avoid|too)\b|n['\u2019]t\b", re.I)
# In a question, "long" and "short" are mostly about the subject, such as long documents. Only what can be nothing else counts.
ASKS_COUNT = re.compile(rf"\b(?:in|at most|no more than|using) (?:about |only |just |exactly |under |at most )?{COUNTED}", re.I)
ASKS_BRIEF, ASKS_FULL = re.compile(r"\b(?:briefly|in (?:short|brief|a nutshell|a few words))\b", re.I), re.compile(r"\b(?:in (?:\w+ )?detail|in[ -]depth|at length|thoroughly)\b", re.I)


class Profile(BaseModel):
    """What a reader typed. A name that is not known here is refused, and what is not set stays out of every prompt."""
    model_config = ConfigDict(extra="forbid")
    about: Annotated[str, StringConstraints(max_length=MOST)] = ""
    how_to_answer: Annotated[str, StringConstraints(max_length=MOST)] = ""
    length: Literal["short", "balanced", "thorough"] | None = None
    depth: Literal["everyday", "balanced", "expert"] | None = None
    # Only for the friendly lines around an answer, which code writes (warmth.py). `compile` leaves them out, so no model reads them.
    warmth: Literal["off", "light", "warm"] = "warm"
    use_name: bool = True
    call_me: Annotated[str, StringConstraints(max_length=20)] = ""

    @field_validator("about", "how_to_answer", "call_me")
    @classmethod
    def one_line(cls, v: str) -> str:
        """A text can not begin a new line, so it can not pass for one of the rules."""
        return " ".join(re.sub(r"[\x00-\x1f\x7f\u2028\u2029]", " ", v).split())


@dataclass(frozen=True)
class Notes:
    plan: str = ""   # added to the instructions of the planner
    write: str = ""  # added to the instructions of the writer
    size: str | int = ""  # how much the form of the answer has room for, see blocks.SIZES. Empty: as much as usual
    mark: str = ""   # tells two profiles apart, and is kept with the answer in place of the texts


@dataclass(frozen=True)
class Persona:
    note: str                        # one line, after the notes about the reader
    sets: frozenset[str] = frozenset()  # what it decides itself. The same part of the saved profile stays out


# The voice of an agent stands in its own prompt, such as prompts/coach_write, so there is no line for it here. It decides length and depth by the form.
PERSONAS: dict[str, Persona] = {who: Persona(note="", sets=frozenset({"length", "depth", "how_to_answer"})) for who in ("coach", "exec")}


# What the question box shows. `personas` are the names under which its answers are kept, `asks` says that it puts questions to the reader, and `talk` is how long an answer can be.
# `also` are other names to type. `who` is how the page calls the one who asks, when it is not the interviewer, and `shows` offers the answer to its question.
# A new agent needs its line here, one in PERSONAS and its own graph. The page takes the list as it comes.
AGENTS = [{"id": "coach", "handle": "coach", "name": "Interview coach", "about": "Answers that you can say aloud, and then a question to check what you understood", "personas": ["coach", "interviewer"], "asks": True,
           "talk": [{"value": "short", "name": "30 seconds"}, {"value": "long", "name": "2 minutes"}]},
          {"id": "exec", "handle": "exec", "also": ["cxo", "cfo"], "name": "Executive advisor", "about": "A short briefing for a decision, and then a question that a CFO would ask", "personas": ["exec", "cfo"], "asks": True, "talk": [], "who": "your CFO", "shows": True}]
WRITERS = {"coach": "Interview coach", "interviewer": "Interview coach", "exec": "Executive advisor", "cfo": "CFO"}
HANDLE = re.compile(r"^\s*@(\w+)\b[\s,:]*")
HANDLES = {h: a["id"] for a in AGENTS for h in (a["handle"], *a.get("also", ()))}


def called(question: str) -> tuple[str, str]:
    """The question without a typed name such as `@coach`, and the id of the agent it calls. Without one the question stays as it is."""
    m = HANDLE.match(question)
    who = HANDLES.get(m[1].lower(), "") if m else ""
    rest = question[m.end():].strip() if who else ""
    return (rest, who) if len(rest) > 1 else (question, "")


def _quoted(label: str, text: str) -> str:
    return f"{label}, in their own words: {json.dumps(text, ensure_ascii=False)}"


def _block(lines: list[str]) -> str:
    return "\n" + prompts.get("reader", notes="\n".join(lines)) if lines else ""


def _sentences(text: str, says: re.Pattern = SENTENCES) -> int:
    """At most so many sentences, or 0 when no number is given."""
    m = says.search(text)
    return (MANY.get(m["n"].lower()) or int(m["n"])) if m else 0


def _size(length: str | None, own: str) -> str | int:
    """From the choice, or from the reader's own words when they speak of length. A wish that can be read in two ways changes nothing here, and the model still reads it."""
    if length:
        return "" if length == "balanced" else length
    if n := _sentences(own):
        return n
    brief, full = bool(BRIEF.search(own)), bool(FULL.search(own))
    return "" if brief == full or AGAINST.search(own) else "short" if brief else "thorough"


def size_for(question: str, notes: Notes) -> str | int:
    """What the question itself asks for wins over the wish of the reader. Without a wish the form is always the usual one."""
    if not notes.size:
        return ""
    return _sentences(question, ASKS_COUNT) or ("short" if ASKS_BRIEF.search(question) else "thorough" if ASKS_FULL.search(question) else notes.size)


def compile(saved: Profile | None, once: Profile | None = None, persona: str = "") -> Notes:
    """The notes for one answer. `once` holds only what is different for this answer. The same input always gives the same text."""
    role, now = PERSONAS[persona] if persona else None, once.model_dump(exclude_unset=True) if once else {}
    kept = (saved or Profile()).model_dump(exclude=set(role.sets) if role else set())
    p = Profile(**kept | now)
    chosen = {k: None if IN_WORDS[k].search(p.how_to_answer) and k not in now else getattr(p, k) for k in IN_WORDS}
    about = p.about if len(p.about) <= PLANNING else p.about[:PLANNING].rsplit(" ", 1)[0]
    lines = [_quoted("About the reader", p.about) if p.about else "", LENGTH.get(chosen["length"], ""), DEPTH.get(chosen["depth"], ""),
             _quoted("How they like to be answered", p.how_to_answer) if p.how_to_answer else "", role.note if role else ""]
    plan, write = _block([_quoted("About the reader", about)] if about else []), _block([x for x in lines if x])
    size = _size(chosen["length"], p.how_to_answer) if write else ""
    # Of what the model reads and the room it gets, and not of the profile, so a new version of the prompt is another mark.
    mark = sha256("\n".join((plan, write, prompts.label("reader"), persona, str(size))).encode()).hexdigest()[:12] if write else ""
    return Notes(plan, write, size, mark)


def load(user: str) -> tuple[Profile, str | None]:
    """The profile of this reader and when it was saved. One that a later version wrote and this one can not read counts as none."""
    r = db.one("SELECT profile, updated_at FROM reader_profiles WHERE user_id=%s", (user,))
    try:
        return (Profile.model_validate(r["profile"]), r["updated_at"].isoformat()) if r else (Profile(), None)
    except ValueError:
        return Profile(), None


def save(user: str, p: Profile) -> None:
    kept = p.model_dump(exclude_defaults=True)
    new = db.one("""INSERT INTO reader_profiles (user_id, profile) VALUES (%s,%s)
                    ON CONFLICT (user_id) DO UPDATE SET profile=EXCLUDED.profile, updated_at=now() RETURNING xmax = 0 AS x""", (user, Jsonb(kept)))["x"]
    record.memory("add" if new else "update", "preferences", user, fields=sorted(kept))


def forget(user: str) -> None:
    if db.rows("DELETE FROM reader_profiles WHERE user_id=%s RETURNING user_id", (user,)):
        record.memory("delete", "preferences", user)
