"""The instructions given to the language model, one folder for each step and one file for each version.

A file holds exactly what the model reads. `{tools}` is a value filled in by the caller, and a literal brace is written twice.
Git keeps the history. A second file is for the time when two versions are compared, or when going back must be one line.
"""
import re
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).parent

# The version in use. Change a line only after `bookhound eval answers` says the new one is better.
CURRENT = {
    "guard": "v1",         # is this a question that a book could answer. Only with BOOKS_ONLY
    "plan": "v1",          # split the question and choose tools
    "reflect": "v1",       # is anything missing
    "write": "v1",         # the answer, with citations. v2 asks for lists, tables and code, and was less reliable (decision 42)
    "write_blocks": "v1",  # the answer as a form, which code turns into blocks. `write` is asked when that fails twice
    "coach_write": "v2",   # the same form for an answer that is said aloud. Only with FEATURE_PERSONA_AGENTS
    "coach_draw": "v1",    # the picture alone, when an answer that needs one came without it
    "coach_example": "v1", # which sums explain a subject with the reader's own numbers. Code works them out
    "coach_shorten": "v1", # long sentences of such an answer again, easier to say
    "exec_aim": "v1",      # what a briefing is for, when fixed rules can not tell
    "exec_write": "v2",    # the same form for a briefing on a decision, for the executive advisor
    "exec_board": "v2",    # the questions that a CFO asks after a briefing
    "exec_mark": "v3",     # which points of the passages the reply to such a question has
    "exec_credit": "v1",   # does the reply really say those points, and do they answer the question
    "exercise": "v2",      # a practical question with made-up data, and three plain ones, after an answer of the coach
    "exercise_check": "v1",  # does a row of that data say the opposite of the pages
    "intent": "v1",        # does the reader explain something to the interviewer, or ask a question
    "mark": "v2",          # which points of the passages does an explanation have, and which of its sentences are right
    "pick_books": "v1",    # which of the books found are about what was asked
    "verify": "v2",        # does each passage support its claim
    "suggest": "v2",       # what to ask next
    "identify": "v1",      # what a file is, from its first pages
    "progress": "v1",      # what the ingestion report means, for the owner
    "analyse": "v1",       # where an answer went wrong first, read later by the evaluation pipeline
    "judge": "v1",         # is an answer right, asked of another model than the writer
    "reader": "v1",        # how this reader likes to be answered, added to `plan` and `write`. Only with PERSONALISE_ASK
    "find_books": "v1",    # which books do these web search results name
    "draft_golden": "v1",  # questions for a person to review
}


def _template(name: str) -> str:
    return (HERE / name / f"{CURRENT[name]}.md").read_text(encoding="utf-8").removesuffix("\n")


def get(name: str, **values: str) -> str:
    """The current text with its values filled in. A value is never read as a template, whatever it contains."""
    return _template(name).format(**values)


def label(name: str) -> str:
    """Version and fingerprint, such as `v1 3f2a9c1b`. The fingerprint shows when a file was edited without a new version."""
    return f"{CURRENT[name]} {sha256(_template(name).encode()).hexdigest()[:8]}"


@contextmanager
def trying(choices: dict[str, str]) -> Iterator[None]:
    """Uses other versions for the length of one eval. It changes the whole process, so the running app never calls it."""
    for name, version in choices.items():
        if name not in CURRENT or not re.fullmatch(r"\w+", version) or not (HERE / name / f"{version}.md").is_file():
            there = ", ".join(sorted(f"{p.parent.name}={p.stem}" for p in HERE.glob("*/*.md")))
            raise ValueError(f"There is no prompt {name}={version}. There are {there}")
    before = CURRENT.copy()
    CURRENT.update(choices)
    try:
        yield
    finally:
        CURRENT.update(before)


for _name in CURRENT:  # a missing file stops the start, and is not discovered halfway through a question
    _template(_name)
