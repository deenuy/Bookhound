"""What moves between the steps of the graph, and the shapes the model must answer in."""
from typing import Any, TypedDict

from pydantic import BaseModel, Field

from ..retrieval.search import Scope
from ..tools import ToolCall
from .authors import Named
from .personal import Notes


class Plan(BaseModel):
    question: str = Field(description="The question rewritten to stand alone, using the conversation if needed")
    simple: bool = Field(description="True when one search is clearly enough")
    # A part may be asked alone. "Techniques recommended" without its subject was answered from passages about anything.
    parts: list[str] = Field(description="What a complete answer must cover, one short phrase each. Each one names its subject, so that it can be understood without the question", max_length=5)
    calls: list[ToolCall] = Field(min_length=1, max_length=4)


class Reflection(BaseModel):
    missing: list[str] = Field(description="Parts the passages do not cover yet. Empty when ready to write")
    calls: list[ToolCall] = Field(default=[], max_length=3)


class Verdict(BaseModel):
    claim: int
    supported: bool
    reason: str = Field(description="Under fifteen words")


class Verdicts(BaseModel):
    verdicts: list[Verdict]


class FollowUp(BaseModel):
    label: str = Field(description="The same question in two to six words, for a small button")
    query: str = Field(description="The whole question, which stands alone and ends with a question mark")


class FollowUps(BaseModel):
    follow_ups: list[FollowUp] = Field(description="Questions to ask next, at most three. Empty when nothing is left to ask")


class State(TypedDict, total=False):
    question: str
    asked: str  # the words of the reader, before a name was corrected and the question was made to stand alone
    history: list[dict]
    scope: Scope
    page: int | None
    earlier: list[str]  # the questions of this conversation, newest first
    outside: str | None  # why this is no question for the books, a word from guard.Outside
    named: Named | None  # whose words the question asks for
    started: float
    checked: float  # when the last check of the answer ended
    simple: bool
    parts: list[str]
    calls: list[ToolCall]
    notes: list[str]
    tried: list[str]
    evidence: list[dict]
    rounds: int
    first_found: int  # passages after the first round, so that the gain of the later ones can be told
    revisions: int
    kind: str  # which kind of question it is, a name from kinds.KINDS
    answer: str  # the same as the blocks, as Markdown. Everything that reads text uses this
    answer_blocks: list[dict]
    format: dict  # fallback: the form could not be filled in. invalid: citations and quotes that were dropped. ok: the blocks fit the kind
    draft: str  # the answer as the model wrote it, without the lines that code adds
    gaps: list[str]  # parts that were asked by themselves and are not covered
    checks: dict
    follow_ups: bool
    personal: Notes  # how this reader likes to be answered
    long: bool  # two minutes of speech and not half a minute, for the interview coach
    before: list[str]  # what the interviewer asked in this conversation, newest first
    open: Any  # the question that a reply is for, an interviewer.Open
    reply: str  # what the reader wrote to it
    read_as: str  # question or explanation
    reading: str  # how the reply used the data of the question: right, wrong or not_used
    change: str  # the words of the reply that say what would change the decision
    options: list[dict]  # questions that could come next
    door: str  # one more line for the guard, from a persona
    cover: str  # one more line for the planner, from a persona
    leave: str  # one more line for `reflect`: what is no gap in the library
    most_rounds: int  # fewer rounds of research than graph.MAX_ROUNDS, from a persona
    purpose: str  # one more line for the writer, from a persona
    ending: str  # the same, behind the passages, where a small model still has it in mind when it starts to write
    aim: str  # what a briefing is for, a word from executive.Aim
    given: list[dict]  # the budget, the people and the time that the reader named (numbers.given)
    typed: str  # the words of the reader in this conversation. When it is there, every number of the answer needs an origin (numbers.py)
    known: list[dict]  # the passages of the same answer in its other length, so that nothing is searched twice
    counted: list[tuple[str, float]]  # the numbers that the reader brought for an example, such as ("documents", 100)
    example: dict  # that example, worked out for the first draft (illustration.py)
    picture: bool  # the question asks how something works, so the answer needs a diagram
    drawn: bool  # the one try to draw it after the answer was written is used
    shortened: bool  # the one try to make sentences easier to say is used
