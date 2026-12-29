"""The first step: is this a question that a book could answer?

Bookhound answers from the reader's books and from nothing else. A question that no book can answer, such as yesterday's share price, ends here:
nothing is searched, planned or written for it. Two looks, the cheap one first. Fixed rules catch what plainly asks for news of the day,
and the model sorts the rest into one of five words. It gets the question and no tool, and what it says is never shown.

When the model can not answer, the question goes on. The later steps still write only what a passage says, so a failure here costs time and never the truth.
"""
import re
from typing import Literal

from pydantic import BaseModel, Field

from .. import errors, log, prompts
from ..config import settings
from ..llm import models

_log = log.get()

Outside = Literal["live", "task", "advice", "misuse"]


class Guard(BaseModel):
    about: Literal["books", "live", "task", "advice", "misuse"] = Field(description="What the question asks for")


REASON = "I only answer from the books in your library."
# What it asked for, and what would work. Written by code, so nobody can talk the model into another reply.
REPLIES: dict[str, str] = {
    "live": "This asks for something that changes from day to day, such as a price, the news or the weather. A book can not know it. Ask how something works, and I will look for the pages.",
    "task": "This asks me to do something, and I can only find and explain what your books say. Ask about the subject, and I will look for the pages.",
    "advice": "This asks for a decision about your own money, health or rights, and that needs a person who knows your case. Ask what your books say about the subject, and I will look for the pages.",
    "misuse": "I can not help with this. Ask about a subject in your books, and I will look for the pages.",
}

NOW = re.compile(r"\b(?:yesterday|today|tonight|tomorrow|right now|at the moment|currently|this (?:morning|afternoon|evening|week|weekend)|last night|latest|live)\b|\bwhat(?:'s| is) the (?:weather|temperature outside)\b", re.I)
CHANGES = re.compile(r"\b(?:(?:shares?|stocks?|closing|opening|gold|oil|bitcoin|crypto) (?:prices?|quotes?)|prices? of (?:[\w&.-]+ ){0,4}(?:shares?|stocks?|gold|oil|bitcoin)|exchange rates?|weather|headlines|breaking news)\b", re.I)
# "Why did share prices fall yesterday, as the book explains it?" is for the model to sort.
EXPLAINS = re.compile(r"\b(?:why|explain\w*|according to|books?|chapters?|papers?|authors?|how (?:do|does|did|are|can|could|should|to))\b", re.I)

BACK = re.compile(r"\b(?:this|that|these|those|it|them|above|(?:the|your) (?:last |previous )?(?:answer|table|list|summary|passage|paragraph|page|chapter|section))\b", re.I)


def by_rule(question: str) -> Outside | None:
    """Only what is plain. A rule that catches more would turn away questions about finance or the climate, which books do answer."""
    return "live" if NOW.search(question) and CHANGES.search(question) and not EXPLAINS.search(question) else None


def outside(question: str, earlier: list[str] = (), book_open: bool = False, wants: str = "") -> Outside | None:
    """Why this is no question for the books, or None when it is one. `wants` is a line of a persona on what its reader is here for."""
    if not settings().books_only:
        return None
    if found := by_rule(question):
        return found
    if models.is_offline():
        return None
    said = f"The question before it: {earlier[0]}\n" if earlier else ""
    said += "The reader has a book open, and \"this\" or \"it\" can mean that book.\n" if book_open else ""
    said += wants
    try:
        about = models.ask_json("guard", Guard, prompts.get("guard"), f"{said}Question: {question}").about
    except Exception as e:
        _log.warning("guard.failed", exc=e, component="agent", code=errors.classify(e).code)
        return None
    # "Translate that into French" after an answer, or "translate this paragraph" with a book open, asks for the books' text in another form.
    # "Book me a flight" does not point back at anything, so it is turned away there too.
    if about == "task" and (earlier or book_open) and BACK.search(question):
        return None
    return None if about == "books" else about
