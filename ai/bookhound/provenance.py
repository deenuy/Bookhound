"""What made an answer, kept with the answer. Without it nobody can tell later whether another prompt, model or library made the difference."""
import hashlib
import re

from . import db, log, prompts
from .config import settings
from .llm import models
from .retrieval import search

CHECKS = "4"  # a new number when a rule in measures.of_run, measures.labels or nodes.verify changes


PERSONAS = {"coach": ("coach_write", "coach_draw", "coach_example", "coach_shorten", "exercise", "exercise_check"), "interviewer": ("intent", "mark"),
            "exec": ("exec_aim", "exec_write", "coach_shorten", "exec_board"), "cfo": ("intent", "mark", "exec_mark", "exec_credit")}  # the prompts that a persona has beside the usual ones


REPLIES = {"interviewer": {}, "cfo": {"asked_by": "cfo"}}  # a reply is no answer. All are kept as `interviewer`, which is how every count leaves them out, and who asked stands beside it


def made_with(persona: str = "") -> dict:
    """Codes only. It costs a few milliseconds, because the stamp reads one column of each document."""
    s = settings()
    return {"app": log.VERSION, "chat": "offline" if models.is_offline() else s.chat_model, "embed": s.embed_name, "rerank": s.rerank_model, "decide": s.decision_model, "checks": CHECKS, "library": library(),
            "prompts": {n: prompts.label(n) for n in ("plan", "reflect", "write", "write_blocks", "verify", *PERSONAS.get(persona, ()))}, "search": {"rrf": search.RRF_K, "candidates": search.CANDIDATES, "rerank_depth": search.RERANK_DEPTH}} | ({"persona": "interviewer"} | REPLIES[persona] if persona in REPLIES else {"persona": persona} if persona else {})


def library() -> str:
    """Changes when a book is added, removed or replaced, or when one is read again by newer code."""
    return db.one("SELECT left(md5(coalesce(string_agg(sha256 || coalesce(read_version, 0), '' ORDER BY sha256), '')), 12) AS x FROM documents WHERE stage='ready'")["x"]


def passage(text: str) -> str:
    """Of the words in small letters, without signs and line breaks, so that a new reading which only changes the layout gives the same one."""
    return hashlib.sha256(" ".join(re.findall(r"\w+", text.lower())).encode()).hexdigest()[:16]


def questions(items: list[dict]) -> str:
    """The same for the same test questions with the same right results, in any order."""
    return hashlib.sha256("\n".join(sorted(repr(sorted((k, str(v)) for k, v in i.items())) for i in items)).encode()).hexdigest()[:12]
