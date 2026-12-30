"""An answer as typed blocks. The model fills in a small form, code makes the blocks from it, and the page decides how each block looks.

The form is not the block. A block names the document, the page and the passage behind each statement, and a model that had to write those would
get some wrong. It writes the number of a passage, and code looks up the rest. A number that no passage has is dropped here, before any model checks anything.
"""
import re
from collections.abc import Callable, Iterator
from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter, create_model
from pydantic_core import from_json

from .. import provenance
from .kinds import KINDS


class CitationRef(BaseModel):
    n: int                # the number of the passage in this answer, as in `sources`
    document_id: int
    page: int
    passage: str          # a hash of its text. The id of a passage changes when its book is read again, and this does not
    quote: str | None = None


class Said(BaseModel):
    """One statement with the passages behind it."""
    text: str
    citations: list[CitationRef] = []


class Summary(BaseModel):
    type: Literal["summary"] = "summary"
    sentences: list[Said]
    own: bool = False     # written by code, about the search and not about the subject, so there is nothing to cite


class CompareTable(BaseModel):
    type: Literal["compare_table"] = "compare_table"
    columns: list[str]
    rows: list[list[Said]]  # the first cell of a row says what is compared


class Definition(BaseModel):
    type: Literal["definition"] = "definition"
    term: str
    definition: str
    citations: list[CitationRef] = []


class PassageQuote(BaseModel):
    type: Literal["passage_quote"] = "passage_quote"
    text: str             # as it stands in the passage, never as a model wrote it
    document_id: int
    page: int
    title: str
    citations: list[CitationRef]


class Book(BaseModel):
    document_id: int
    title: str
    authors: list[str] = []
    year: int | None = None
    citations: list[CitationRef] = []


class BookList(BaseModel):
    type: Literal["book_list"] = "book_list"
    items: list[Book]


class Steps(BaseModel):
    type: Literal["steps"] = "steps"
    items: list[Said]


class Part(BaseModel):
    title: str
    start: int            # the place of its first sentence in the script


class Script(BaseModel):
    """What to say aloud. The sentences stand in one list, so that they are checked, cited and counted like those of a summary."""
    type: Literal["script"] = "script"
    sentences: list[Said]
    parts: list[Part] = []  # the beats of a long answer


class Arrow(Said):
    """One thing does something to another. `text` says it as a sentence, so that it is checked like one."""
    source: str
    label: str
    target: str


class Diagram(BaseModel):
    """How something works, as parts and arrows. The page draws it, and the arrows in words are its outline."""
    type: Literal["diagram"] = "diagram"
    arrows: list[Arrow]
    own: bool = False  # drawn by code from what is suggested. It is no statement of a page, so nothing checks or counts it


class Aid(BaseModel):
    """What helps to picture and to remember an answer. It comes from the model and from no page, so it says that, has no citation and is never counted as backed."""
    type: Literal["aid"] = "aid"
    analogy: str = ""
    mnemonic: str = ""


class Sum(BaseModel):
    text: str             # what is worked out
    sum: str              # the sum with its result, written by code


class Illustration(BaseModel):
    """An example with the reader's own numbers (illustration.py). Code did the sums. No page backs it, so it says that, has no citation and is never counted as backed."""
    type: Literal["illustration"] = "illustration"
    label: str
    yours: list[str]      # the numbers that the reader gave
    assumed: list[str] = []
    sums: list[Sum]


class Pick(BaseModel):
    """What the advisor suggests. It is a judgement and no statement of a page, so it has no citation and is never counted as backed."""
    option: str
    text: str
    first: str = ""           # the first step
    measures: list[str] = []  # what shows whether it works
    stop: str = ""            # when to stop
    look: str = ""            # written by code: when to decide again, from the time that the reader has
    opening: str = ""         # written by code: the first and the last line for the meeting
    closing: str = ""


class Number(Said):
    """Where a number in a briefing comes from: a page, or what the reader typed."""
    origin: Literal["page", "yours"]


class Has(BaseModel):
    """What the reader brings to a decision, such as a budget, and what code works out from it (numbers.given)."""
    text: str
    origin: Literal["yours", "derived"]


class Reason(Said):
    side: Literal["for", "against", ""] = ""  # a cost is no reason to do something, so the two are counted apart


class Brief(BaseModel):
    """A briefing for an executive. `so_what` and `reasons` come from pages and are checked. `pick` is a judgement, and `needs` is for the reader to fill in.
    `settled` is false until the check has read the reasons, and until then nobody shows the pick (executive.py)."""
    type: Literal["brief"] = "brief"
    mode: Literal["decision", "case", "explain", "risk"]
    so_what: Said | None = None
    reasons: list[Reason] = []
    given: list[Has] = []  # written by code from the reader's words
    say: list[Said] = []   # lines for the meeting, checked like the reasons
    pick: Pick | None = None
    open: str = ""         # written by code: why nothing is suggested
    needs: list[str] = []
    numbers: list[Number] = []
    settled: bool = False


class Point(Said):
    """One thing that the passages say on the question, and whether the reply has it."""
    about: Literal["what", "why", "limits"]
    said: Literal["yes", "partly", "no", "opposite"]


class Mistake(Said):
    """`text` is what the passages say, and `said` what the reader wrote instead, in the reader's words."""
    said: str


class Method(Said):
    """One step of the worked answer. The passages back `text`. `here` reads the made-up table and has no source."""
    here: str = ""
    reads: bool = False   # `text` says what the table holds. A page can not back that, so it stays without a citation when the check refuses it


class Mark(BaseModel):
    name: Literal["correct", "complete", "why", "limits", "clear", "data", "first", "reason", "cost", "numbers", "change", "payback"]  # the last six are for a decision
    score: int | None = None  # 0 to 4, worked out by code. None: not judged, and left out of the total
    reason: str


class Marks(BaseModel):
    """What an interviewer says to a reply. The model filled in which points the reply has, and code made the numbers from that (rubric.py)."""
    type: Literal["marks"] = "marks"
    question: str              # what was asked
    about: str = ""            # the question to the coach that this began with, so that the next search knows the subject
    points: list[Point] = []
    mistakes: list[Mistake] = []
    holds: list[str] = []      # sentences of the reply that the passages say too. They count, and "What was right" shows the points
    doubts: list[str] = []     # sentences of the reply that allow no exception, such as "we lose nothing", and that no page backs
    better: Said | None = None  # one sentence to say next time
    worked: list[Method] = []   # for a question with data
    result: str = ""            # what code worked out from the table
    marks: list[Mark] = []
    total: int | None = None
    most: int | None = None     # what the total is out of
    next: str | None = None     # the one question that follows
    next_about: str | None = None  # what it is about, when that decides which lines are marked (rubric.FITS)


class Abstain(BaseModel):
    type: Literal["abstain"] = "abstain"
    reason: str
    library_boundary: str  # what was searched, so that a gap in the library can be told from a search that went wrong


class Markdown(BaseModel):
    type: Literal["markdown"] = "markdown"
    text: str             # cites with [n], like every answer did before there were blocks
    citations: list[CitationRef] = []
    own: bool = False


Block = Annotated[Summary | CompareTable | Definition | PassageQuote | BookList | Steps | Script | Diagram | Aid | Illustration | Brief | Marks | Abstain | Markdown, Field(discriminator="type")]


class AnswerBlocks(BaseModel):
    blocks: list[Block]


ANY = TypeAdapter(list[Block])


# --- what the model fills in

class Sentence(BaseModel):
    text: str
    cites: list[int] = Field(min_length=1, max_length=4)


class Cell(BaseModel):
    of: str      # the thing it is about, written before the text. By its place in the row alone, entries ended up under the wrong thing
    text: str
    cites: list[int] = Field(max_length=3)


class Row(BaseModel):
    aspect: str
    cells: list[Cell] = Field(min_length=1, max_length=4)


class Table(BaseModel):
    rows: list[Row] = Field(min_length=1, max_length=5)


class Term(BaseModel):
    term: str
    text: str
    cites: list[int] = Field(min_length=1, max_length=4)


class Quote(BaseModel):
    passage: int
    text: str


TEACHING = ("Intuition", "Example", "Mechanism", "Math", "Trade-offs")  # somebody who sees the idea first can follow the formula later


class Beat(BaseModel):
    title: Literal[TEACHING]
    sentences: list[Sentence] = Field(min_length=2, max_length=5)


DESIGN = ("Requirements", "Estimates", "High-level design", "Deep dive", "Trade-offs", "Bottlenecks")  # the order in which an interviewer expects them


class DesignBeat(BaseModel):
    title: Literal[DESIGN]
    sentences: list[Sentence] = Field(min_length=1, max_length=4)


class ArrowIn(BaseModel):
    source: str
    label: str
    target: str
    cites: list[int] = Field(min_length=1, max_length=3)


class PickIn(BaseModel):
    option: str
    text: str
    first: str
    measures: list[str] = Field(max_length=3)
    stop: str


class EntryIn(BaseModel):
    text: str
    cites: list[int] = Field(max_length=3)


class OptionIn(BaseModel):
    """One option at a time, so that every option gets the same three lines. Row by row, a small model gave each row other options."""
    name: str
    benefit: EntryIn
    cost: EntryIn
    risk: EntryIn


class ReasonIn(Sentence):
    side: Literal["for", "against"]


MAX_NODES, MAX_LABEL = 9, 4  # parts in a diagram, and words on a part or an arrow. More can not be read at a glance


# name: (type, what the writer is told). The order of a kind's fields is the order in which the reader sees them appear.
FIELDS = {
    "summary": (Annotated[list[Sentence], Field(min_length=1, max_length=3)], "the direct answer in one to three sentences, most important first"),
    "definition": (Term, "the `term` as the passages write it, and in `text` what it is, in one or two sentences"),
    "table": (Table, "two to five rows. `aspect` is what is compared in that row, in a few words, and `cells` has one short entry for each thing: `of` is the name of the thing, and `text` says something about that thing only, in under fifteen words. When no passage says it, write Not covered and cite nothing"),
    "steps": (Annotated[list[Sentence], Field(max_length=10)], "only when the question asks how to do something in order, or for the chapters or parts of a work: one short sentence each, in order. Otherwise empty"),
    "details": (Annotated[list[Sentence], Field(max_length=5)], "further points that a full answer needs and that are not said yet, one sentence each. Leave it empty when the answer is complete without them"),
    "quotes": (Annotated[list[Quote], Field(max_length=1)], "one sentence copied exactly from a passage, with the number of that `passage`, when its own words are worth reading. Otherwise empty"),
    "books": (list[int], "the numbers of the books that are really about what is asked, best first. Leave out a book that only mentions it"),
    "headline": (Sentence, "the direct answer in one sentence of at most 15 words"),
    "script": (Annotated[list[Sentence], Field(min_length=4, max_length=6)], "what to say aloud in half a minute, in four to six sentences: what it is, why it matters, how it works, and what it costs or where it fails"),
    "beats": (Annotated[list[Beat], Field(min_length=3, max_length=len(TEACHING))], "what to say aloud in two minutes, in four or five parts with sixteen to twenty sentences in all, in this order: Intuition is the idea in everyday words, Example is a case that a passage gives, Mechanism is how it works step by step, Math is the formula or the sum in words, and Trade-offs is what it costs or where it fails. Leave out Example or Math when no passage has one"),
    "design": (Annotated[list[DesignBeat], Field(min_length=2, max_length=len(DESIGN))], f"what to say aloud in two minutes about a design, in this order: {', '.join(DESIGN)}. Leave a part out when no passage backs it"),
    "diagram": (Annotated[list[ArrowIn], Field(max_length=10)], f"only when the passages say how something works from part to part: three to ten arrows that hang together in one picture. `source` and `target` name a part in one to three words, and the same part always with the same words. `label` is what the source does to the target, in at most {MAX_LABEL} words, so that source, label and target read as one sentence. Otherwise empty"),
    "analogy": (str, "one everyday picture that makes the idea easy to see, in one sentence of at most 15 words that begins with Think of. It is no fact about the subject, and it names no number, no book and no person. Empty when none fits well"),
    "mnemonic": (str, "three to six words that bring the main idea back to mind, such as Words find names, vectors find meaning. Empty when none fits"),
    "outline": (Annotated[list[Sentence], Field(max_length=5)], "only when `diagram` stays empty: the same in three to five short steps, from what goes in to what comes out, one sentence each"),
    "points": (Annotated[list[Sentence], Field(min_length=2, max_length=5)], "three to five short facts to remember under pressure, one short sentence each"),
    "so_what": (Sentence, "what the pages mean for the business, in one sentence of at most 18 words"),
    "reasons": (Annotated[list[ReasonIn], Field(min_length=1, max_length=5)], "three to five reasons that decide the question. `side` is `against` only when it says what doing it costs or what can go wrong with it. Everything else is `for`, also what goes wrong today without it. Two or three `for` first, the strongest first, and then one or two `against`. One sentence of at most 15 words each, easy to say in a meeting. Write fewer when the passages hold fewer"),
    "gains": (Annotated[list[ReasonIn], Field(min_length=1, max_length=5)], "three to five reasons that win a board over, the strongest first: failures and repairs that are avoided, money saved, time saved, trust. Each says what the spending brings, never how to spend less on it, and its `side` is `for`. The last one is the honest limit or cost, with `side` `against`. One sentence of at most 15 words each"),
    "means": (Annotated[list[Sentence], Field(min_length=1, max_length=4)], "two to four things that somebody in the business has to know about it, the most important first, one sentence of at most 15 words each"),
    "risks": (Annotated[list[Sentence], Field(min_length=1, max_length=4)], "two to four things that can go wrong, the worst first, one sentence of at most 15 words each. Say what it does to the business when a passage says so"),
    "options": (Annotated[list[OptionIn], Field(min_length=1, max_length=2)], "one or two ways to do it that the passages speak of: first what the question asks for, and then another way when the passages name one. `name` is two or three words. `benefit`, `cost` and `risk` say in under fifteen words what it brings, what it takes in money, work or time, and what can go wrong with it, each with its passages. When no passage says it, write Not covered and cite nothing. The page adds Small trial and Do nothing, so leave those out"),
    "pick": (PickIn, "your suggestion, which follows from the reasons. `option` is the name of one of the options, or Small trial, or Wait. `text` says what to do in one sentence of at most 18 words that names the option, without a reason. Suggest a small trial before the full work when a passage names a cost or a risk. `first` is the first step, in at most 12 words. `measures` are two or three results for customers, money or time that show whether it works, two to five words each. `stop` says in at most 15 words what would make you stop. No number in any of them, except one that the reader has"),
    "needs": (Annotated[list[str], Field(max_length=4)], "two to four facts that only this company knows and that decide it in money, customers or time, two to six words each, such as support requests each month or cost of one failure. Never a technical detail, an amount, a person or a date"),
    "say": (Annotated[list[Sentence], Field(max_length=4)], "three or four lines to say aloud in the meeting, at most 12 words each, in plain words. The first one says what the spending brings, and at most one names a cost or a limit. Each says one thing that its passages state"),
}


# How much a field may hold. The form decides how long an answer gets, because a small model fills what it is given and overlooks a wish for fewer words.
USUAL = {"summary": 3, "steps": 10, "details": 5, "quotes": 1, "table": 5}
SIZES = {"short": USUAL | {"summary": 2, "steps": 6, "details": 1, "quotes": 0, "table": 3}, "thorough": USUAL | {"steps": 12, "details": 9, "table": 7}}
Size = str | int  # "" is the usual one, a word is one of SIZES, and a number is the most sentences outside a table
COUNT = {1: "one sentence", 2: "one or two sentences", 3: "one to three sentences"}
IN_FULL = "every further point that the passages hold on the question and that is not said yet, one sentence each. Leave it empty when there is none"


def room(kind: str, size: Size = "") -> dict[str, int]:
    if not isinstance(size, int):
        return SIZES.get(size, USUAL)
    fields = KINDS[kind].fields
    first = min(size, 3) if "summary" in fields else min(size, 2)  # a definition may take two sentences
    rest = min(size - first, 9)
    return USUAL | {"summary": min(size, 3), "details": rest, "steps": 0 if "details" in fields else rest, "quotes": 0}


def _fields(kind: str, size: Size) -> list[str]:
    """A field without room is left out of the form, and not only told to stay empty."""
    has = room(kind, size)
    return [name for name in KINDS[kind].fields if has.get(name, 1)]


def form(kind: str, things: list[str] = (), size: Size = "") -> type[BaseModel]:
    """What the model has to fill in for this kind. A form with only the right fields can not come back with the wrong blocks.
    When the things compared are known, every row has one cell for each of them. Otherwise the names in the cells become the columns."""
    has = room(kind, size)
    fields = {name: (FIELDS[name][0], ...) for name in _fields(kind, size)}
    if has != USUAL:
        fields |= {name: (Annotated[list[Sentence], Field(min_length=1 if name == "summary" else 0, max_length=has[name])], ...) for name in ("summary", "steps", "details") if name in fields}
    if has["table"] != USUAL["table"] and "table" in fields:
        fields["table"] = (create_model("Table", rows=(Annotated[list[Row], Field(min_length=1, max_length=has["table"])], ...)), ...)
    if things and "table" in fields:
        cell = create_model("Cell", of=(Literal[tuple(things)], ...), text=(str, ...), cites=(Annotated[list[int], Field(max_length=3)], ...))
        row = create_model("Row", aspect=(str, ...), cells=(Annotated[list[cell], Field(min_length=len(things), max_length=len(things))], ...))
        fields["table"] = (create_model("Table", rows=(Annotated[list[row], Field(min_length=1, max_length=has["table"])], ...)), ...)
    if things and "options" in fields:
        one = create_model("OptionIn", __base__=OptionIn, name=(Literal[tuple(things)], ...))
        fields["options"] = (Annotated[list[one], Field(min_length=len(things), max_length=len(things))], ...)
    if kind == "navigational":
        return create_model("Books", **fields)
    return create_model("Answer", **fields, missing=(Annotated[list[str], Field(max_length=3)], ...))


def told(kind: str, things: list[str] = (), size: Size = "") -> str:
    """The same fields in words, for the instructions. The words and the limits of the form have to say the same."""
    has, said = room(kind, size), {name: FIELDS[name][1] for name in _fields(kind, size)}
    if "summary" in said:
        said["summary"] = said["summary"].replace(COUNT[3], COUNT[has["summary"]])
    if "table" in said and has["table"] != USUAL["table"]:
        said["table"] = said["table"].replace("two to five rows", {3: "two or three rows", 7: "two to seven rows"}[has["table"]])
    if "details" in said and size == "thorough":
        said["details"] = IN_FULL
    lines = [f"`{name}`: {text}." for name, text in said.items()]
    if things and "options" in KINDS[kind].fields:
        lines.append(f"The options are: {' | '.join(things)}.")
    elif things and "table" in KINDS[kind].fields:
        lines.append(f"The columns of the table are, in this order: {' | '.join(things)}.")
    elif "table" in KINDS[kind].fields:
        lines.append("Compare two to four things. Write the name of each in the same way in every row.")
    return "\n".join(lines)


MODES = {"brief": ("decision", "reasons"), "brief_case": ("case", "gains"), "brief_explained": ("explain", "means"), "brief_risks": ("risk", "risks")}  # what a briefing is for, and the field with its statements
# What an engineer would look up, and nobody at a board meeting has at hand. What it costs is another matter.
TECHNICAL = re.compile(r"\b(?:normali[sz]\w*|embedd\w*|vectors?|index\w*|algorithms?|scor(?:es?|ing)|rank\w*|tokens?|chunk\w*|(?:hyper)?parameters?|schemas?|latency|pipelines?|architecture|configur\w*|thresholds?|quer(?:y|ies)|APIs?)\b", re.I)
COSTS = re.compile(r"\b(?:costs?|price|budget|spend\w*|fees?|licen[cs]es?|salar\w+)\b", re.I)
ASPECTS = ("Benefit", "Cost", "Risk")
SMALL_TRIAL, DO_NOTHING = "Small trial", "Do nothing"
# Two options that every decision has. What stands there is true by what the words mean, so no page is needed and none is claimed.
ALWAYS_THERE = {SMALL_TRIAL: ("Shows what changes before most of the money is spent", "A part of the money and of the time", "Too few cases can mislead"),
                DO_NOTHING: ("No change", "Nothing new to pay", "Today's problems stay")}
BECAUSE = re.compile(r",?\s+(?:because|since)\b.*$", re.I | re.S)
MONTHS = re.compile(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\b")
NUMBERS = re.compile(r"\s*\[(\d+(?:\s*,\s*\d+)*)\]")
# "Vector search alone misses product names" is a fault of what is there today, so it speaks for a change. Models put it on the wrong side.
WITHOUT = re.compile(r"\b(?:alone|by itself|on its own|without (?:it|them|this))\b", re.I)
ALREADY = re.compile(r"\b(?:nothing|as is|status quo|no change|small trial|pilot)\b", re.I)
NO_AID = re.compile(r"\d|NOT_FOUND|\b(?:passages?|books?|sources?|authors?|librar(?:y|ies)|pages?|according)\b", re.I)
NOTHING = re.compile(r"^(?:not covered|not (?:stated|mentioned|specified|discussed)|none|n/?a|-|)\.?$", re.I)


def _name(x: str) -> str:
    """"B-Trees" and "b-tree" are one thing."""
    return " ".join(w.removesuffix("s") for w in re.findall(r"[\w+#]+", x.lower()))


def _label(x: str) -> str:
    """A few plain words. What could mean something to the program that draws goes, and so do numbers of passages."""
    return " ".join(re.sub(r"[^\w\s.,%+/'’-]", " ", NUMBERS.sub("", x)).split()).rstrip(".,")


# "Vector search misses exact names Lexical search" is no sentence: the label has an object of its own already.
JOINS = re.compile(r"\b(?:to|into|with|from|by|for|in|of|as|on|at|onto|through|over|against|between|than|and|via|inside|up)$", re.I)
BEFORE_VERB = re.compile(r"^(?:is|are|also|then|first|only|both|can|directly|often|later|not|does|do)\b", re.I)


def reads_as_one(label: str) -> bool:
    """Whether a label leads on to the thing at the end of its arrow."""
    n = len(label.split())
    return n == 1 or bool(JOINS.search(label)) or (n == 2 and bool(BEFORE_VERB.match(label)))


def _connected(arrows: list[Arrow]) -> Diagram | None:
    """The largest group of arrows that hang together, when there are at least two. Loose parts beside it would explain nothing."""
    groups: list[tuple[set[str], list[Arrow]]] = []
    for a in arrows:
        touched = [g for g in groups if g[0] & {a.source, a.target}]
        groups = [g for g in groups if g not in touched] + [({a.source, a.target}.union(*(g[0] for g in touched)), [x for g in touched for x in g[1]] + [a])]
    best = max((g[1] for g in groups), key=len, default=[])
    return Diagram(arrows=[a for a in arrows if a in best]) if len(best) > 1 else None


class Maker:
    """Makes blocks from a form, also from half a form while it is written. `invalid` counts the citations and quotes that were dropped.
    `uneven` says that a row of the table has an entry for something that is no column, or two for one column, or that nothing is compared."""

    def __init__(self, evidence: list[dict]):
        self.evidence, self.invalid, self.uneven = evidence, 0, False

    def cite(self, n: int, quote: str | None = None) -> CitationRef:
        e = self.evidence[n - 1]
        return CitationRef(n=n, document_id=e["document_id"], page=e["page"], passage=provenance.passage(e["text"]), quote=quote)

    def said(self, x) -> Said | None:
        """The text without numbers in brackets, which a model writes out of habit. They count as citations."""
        if not isinstance(x, dict) or not isinstance(x.get("text"), str) or not (text := " ".join(NUMBERS.sub("", x["text"]).split())):
            return None
        asked = [n for n in x.get("cites") or [] if isinstance(n, int)] + [int(n) for g in NUMBERS.findall(x["text"]) for n in g.split(",")]
        there = [n for n in dict.fromkeys(asked) if 1 <= n <= len(self.evidence)]
        self.invalid += len(set(asked)) - len(there)
        return Said(text=text, citations=[self.cite(n) for n in there])

    def all_said(self, xs) -> list[Said]:
        out: list[Said] = []
        for s in filter(None, map(self.said, xs if isinstance(xs, list) else [])):
            if s.text.lower() not in {o.text.lower() for o in out}:
                out.append(s)
        return out

    def quote(self, x) -> PassageQuote | None:
        """Only words that stand in the passage, taken from the passage itself. Line breaks and hyphens of the page do not count as a difference."""
        if not isinstance(x, dict) or not isinstance(x.get("text"), str) or not isinstance(n := x.get("passage"), int):
            return None
        want = [w.lower() for w in re.findall(r"\w+", NUMBERS.sub("", x["text"]))]
        if len(want) < 5:
            return None
        for k in ([n] if 1 <= n <= len(self.evidence) else []) + [i for i in range(1, len(self.evidence) + 1) if i != n]:
            text = self.evidence[k - 1]["text"]
            have = list(re.finditer(r"\w+", text))
            at = next((i for i in range(len(have) - len(want) + 1) if all(have[i + j][0].lower() == w for j, w in enumerate(want))), None)
            if at is not None:
                end = have[at + len(want) - 1].end()
                words = " ".join((text[have[at].start():end] + (text[end] if text[end:end + 1] in tuple(".!?") else "")).split())
                e = self.evidence[k - 1]
                return PassageQuote(text=words, document_id=e["document_id"], page=e["page"], title=e["title"], citations=[self.cite(k, words)])
        self.invalid += 1
        return None

    def table(self, t, things: list[str]) -> CompareTable | None:
        if not isinstance(t, dict):
            return None
        all_cells = [c for r in t.get("rows") or [] if isinstance(r, dict) for c in r.get("cells") or [] if isinstance(c, dict) and isinstance(c.get("text"), str) and isinstance(c.get("of"), str)]
        names: dict[str, str] = {}
        for c in all_cells:
            names.setdefault(_name(c["of"]), " ".join(c["of"].split()))
        columns, rows = list(things) or [c for n, c in names.items() if n], []
        self.uneven = not 2 <= len(columns) <= 4
        place = {_name(c): i for i, c in enumerate(columns)}
        for r in t.get("rows") or []:
            if not isinstance(r, dict) or not isinstance(r.get("aspect"), str):
                continue
            cells: list[Said | None] = [None] * len(columns)
            for c in r.get("cells") or []:
                if not isinstance(c, dict) or not isinstance(c.get("text"), str):
                    continue  # still being written
                i = place.get(_name(str(c.get("of", ""))))
                if i is None or cells[i]:
                    self.uneven = True
                    continue
                said = self.said(c)
                cells[i] = Said(text="Not covered") if said is None or NOTHING.match(said.text) else said
            if any(c and c.citations for c in cells):  # a row in which nothing is covered says nothing
                rows.append([Said(text=NUMBERS.sub("", r["aspect"]).strip()), *(c or Said(text="Not covered") for c in cells)])
        return CompareTable(columns=["", *columns], rows=rows) if rows and columns else None

    def options(self, xs) -> CompareTable | None:
        """The options of a briefing side by side, with the two that are always there."""
        found: dict[str, dict] = {}
        for x in xs if isinstance(xs, list) else []:
            if isinstance(x, dict) and isinstance(x.get("name"), str) and (name := _label(x["name"])) and "NOT_FOUND" not in name and not ALREADY.search(name):
                found.setdefault(name[:1].upper() + name[1:], x)

        def entry(x) -> Said:
            said = self.said(x)
            return said if said and said.citations and not NOTHING.match(said.text) else Said(text="Not covered")
        rows = [[Said(text=a), *(entry(x.get(a.lower())) for x in found.values()), *(Said(text=t[i]) for t in ALWAYS_THERE.values())] for i, a in enumerate(ASPECTS)]
        return CompareTable(columns=["", *found, *ALWAYS_THERE], rows=rows) if found and any(c.citations for r in rows for c in r) else None

    def script(self, f: dict) -> Script | None:
        """One run of sentences, from a short script or from the beats of a long one. The parts get their usual order, whatever the model did."""
        order = DESIGN if f.get("design") else TEACHING
        beats = sorted((b for b in f.get("beats") or f.get("design") or [] if isinstance(b, dict) and b.get("title") in order), key=lambda b: order.index(b["title"]))
        out, parts = self.all_said(f.get("script")), []
        for b in beats:
            known = {s.text.lower() for s in out}
            if said := [s for s in self.all_said(b.get("sentences")) if s.text.lower() not in known]:
                parts.append(Part(title=" ".join(b["title"].split()), start=len(out)))
                out += said
        return Script(sentences=out, parts=parts) if out else None

    def diagram(self, xs) -> Diagram | None:
        """The arrows that keep the limits and hang together. One that breaks a limit goes, because half a label says something else."""
        names, out = {}, []
        for x in xs if isinstance(xs, list) else []:
            if not isinstance(x, dict) or not all(isinstance(x.get(k), str) for k in ("source", "label", "target")):
                continue  # still being written
            source, label, target = (_label(x[k]) for k in ("source", "label", "target"))
            if not all((source, label, target)) or any(len(t.split()) > MAX_LABEL for t in (source, label, target)) or "NOT_FOUND" in f"{source}{label}{target}":
                continue
            a, b = _name(source) or source, _name(target) or target
            if a == b or len(names.keys() | {a, b}) > MAX_NODES or any((_name(o.source) or o.source, _name(o.target) or o.target) == (a, b) for o in out):
                continue
            source, target = names.get(a, source), names.get(b, target)
            if (s := self.said({"text": f"{source} {label} {target}.", "cites": x.get("cites")})) and s.citations:
                names |= {a: source, b: target}
                out.append(Arrow(text=s.text[:1].upper() + s.text[1:], citations=s.citations, source=source, label=label, target=target))
        return _connected(out)

    def aid(self, f: dict) -> Aid | None:
        """A picture and a phrase to remember. One that is too long, has a number or speaks of the library goes, because it would read like a statement of a page."""
        def fine(x, most: int) -> str:
            x = " ".join(NUMBERS.sub("", x).split()).strip(" \"“”") if isinstance(x, str) else ""
            return x if x and len(x.split()) <= most and not NO_AID.search(x) else ""
        analogy, mnemonic = fine(f.get("analogy"), 25), fine(f.get("mnemonic"), 10)
        return Aid(analogy=analogy, mnemonic=mnemonic) if analogy or mnemonic else None

    def brief(self, kind: str, f: dict) -> Brief | None:
        """The parts of a briefing. A reason inside the suggestion has no citation, so it is cut off there and has to stand among the reasons."""
        if kind not in MODES:
            return None
        mode, field = MODES[kind]
        so_what, line = self.said(f.get("so_what")), lambda x: " ".join(NUMBERS.sub("", x).split()) if isinstance(x, str) else ""
        sides = {" ".join(NUMBERS.sub("", x["text"]).split()).lower(): x.get("side") for x in f.get(field) or [] if isinstance(x, dict) and isinstance(x.get("text"), str)}
        reasons = [Reason(text=r.text, citations=r.citations, side="for" if WITHOUT.search(r.text) else side if (side := sides.get(r.text.lower())) in ("for", "against") else "") for r in self.all_said(f.get(field)) if not so_what or r.text.lower() != so_what.text.lower()]
        known = {x.text.lower() for x in [*reasons, *([so_what] if so_what else [])]}
        say = [x for x in self.all_said(f.get("say")) if x.text.lower() not in known]
        if not so_what and not reasons:
            return None
        p = f.get("pick") if isinstance(f.get("pick"), dict) else {}
        option, text = line(p.get("option")), BECAUSE.sub("", line(p.get("text")))
        ends = lambda x: x if not x or x[-1] in ".!" else f"{x}."  # noqa: E731
        pick = Pick(option=option, text=ends(text), first=ends(line(p.get("first"))), measures=[m.rstrip(" .") for x in p.get("measures") or [] if (m := line(x)) and len(m.split()) <= 8], stop=ends(line(p.get("stop")))) if option and text and "NOT_FOUND" not in option + text else None
        needs = [n.rstrip(" .") for x in f.get("needs") or [] if (n := line(x)) and len(n.split()) <= 10 and not re.search(r"\d", n) and not MONTHS.search(n) and "NOT_FOUND" not in n and (not TECHNICAL.search(n) or COSTS.search(n))]
        return Brief(mode=mode, so_what=so_what, reasons=reasons, pick=pick, needs=list(dict.fromkeys(needs)), say=say)

    def make(self, kind: str, f: dict, things: list[str] = ()) -> list[Block]:
        self.invalid, self.uneven, out = 0, False, []
        if said := self.all_said(f.get("summary") or ([f["headline"]] if f.get("headline") else [])):
            out.append(Summary(sentences=said))
        if (d := f.get("definition")) and (s := self.said(d)) and isinstance(d.get("term"), str) and d["term"].strip():
            term = NUMBERS.sub("", d["term"]).strip()
            out.append(Definition(term=term[:1].upper() + term[1:], definition=s.text, citations=s.citations))
        if b := self.brief(kind, f):
            out.append(b)
        if t := self.table(f.get("table"), list(things)):
            out.append(t)
        if t := self.options(f.get("options")):
            out.append(t)
        if steps := self.all_said(f.get("steps")):
            out.append(Steps(items=steps))
        if script := self.script(f):
            out.append(script)
        arrows = f.get("diagram")
        if KINDS[kind].prompt == "coach_write" and isinstance(arrows, list):  # somebody says these arrows aloud
            arrows = [a for a in arrows if not isinstance(a, dict) or not isinstance(a.get("label"), str) or reads_as_one(_label(a["label"]))]
        if drawing := self.diagram(arrows):
            out.append(drawing)
        if aid := self.aid(f):
            out.append(aid)
        before = {s.text.lower() for b in out for s in statements(b)}
        if more := [s for s in self.all_said(f.get("details") or f.get("points")) if s.text.lower() not in before]:
            out.append(Markdown(text="\n".join(f"- {s.text} {_marks(s.citations)}".rstrip() for s in more), citations=[c for s in more for c in s.citations]))
        out += [q for x in (f.get("quotes") or []) if (q := self.quote(x))]
        order = KINDS[kind].allowed
        return sorted(out, key=lambda b: order.index(b.type) if b.type in order else len(order))


def half(text: str) -> dict:
    """A form that is still being written, as far as it goes. Nothing yet is an empty form."""
    try:
        f = from_json(text, allow_partial="trailing-strings")
    except ValueError:
        return {}
    return f if isinstance(f, dict) else {}


def without(x, says_nothing: Callable[[str], bool]):
    """The form without the sentences that say nothing about the subject. A cell keeps its place, because the columns count on it."""
    if isinstance(x, dict):
        return {k: [c if not says_nothing(c["text"]) else c | {"text": "", "cites": []} for c in v] if k == "cells" else without(v, says_nothing) for k, v in x.items()}
    return [without(v, says_nothing) for v in x if not (isinstance(v, dict) and says_nothing(str(v.get("text", ""))))] if isinstance(x, list) else x


def texts(x) -> Iterator[str]:
    """Every text of a form, in the order in which it is read."""
    if isinstance(x, dict):
        if isinstance(x.get("text"), str):
            yield x["text"]
        for v in x.values():
            yield from texts(v)
    elif isinstance(x, list):
        for v in x:
            yield from texts(v)


def joined(made: list[Block]) -> list[Block]:
    """The answers to the parts of a question as one answer: one summary first, and then the rest in the usual order."""
    first = Summary(sentences=[s for b in made if isinstance(b, Summary) for s in b.sentences])
    order = KINDS["topical"].allowed
    return [first] + sorted((b for b in made if not isinstance(b, Summary)), key=lambda b: order.index(b.type))


def markdown(text: str, evidence: list[dict], own: bool = False) -> Markdown:
    m = Maker(evidence)
    return Markdown(text=text, own=own, citations=[m.cite(n) for n in dict.fromkeys(int(n) for g in NUMBERS.findall(text) for n in g.split(",")) if 1 <= n <= len(evidence)])


# --- what the rest of the program asks of blocks

def _marks(citations: list[CitationRef]) -> str:
    return "".join(f"[{c.n}]" for c in citations)


def _once(xs: list[Said]) -> list[CitationRef]:
    """Every passage behind these statements, each one time and in the order in which they are read."""
    return list({c.n: c for x in xs for c in x.citations}.values())


def _cited(text: str, citations: list[CitationRef]) -> str:
    """The numbers stand before the full stop, where every answer has them."""
    if not (marks := _marks(citations)):
        return text
    end = text[-1] if text[-1] in ".!?" else ""
    return f"{text.removesuffix(end)} {marks}{end}"


def _entry(t: CompareTable, row: list[Said], i: int) -> str:
    """What a cell says, together with the thing and the aspect it says it about."""
    return f"{t.columns[i]}, {row[0].text}: {row[i].text}"


def misplaced(t: CompareTable) -> dict[str, str]:
    """Entries that begin with the name of another column, and that name. "TF-IDF adds up the counts" under BM25 is true of its passage, so a model that compares the two lets it pass."""
    names, out = [_name(c) for c in t.columns], {}
    for row in t.rows:
        for i in range(1, len(row)):
            begins = [k for k in range(1, len(names)) if names[k] and f"{_name(row[i].text)} ".startswith(f"{names[k]} ")]
            if begins and (k := max(begins, key=lambda k: len(names[k]))) != i:
                out[_entry(t, row, i)] = t.columns[k]
    return out


def withdraw(made: list[Block], wrong: set[str]) -> list[Block]:
    """The answer without the table entries and the arrows that their passages do not back. An entry says "Not covered" in its place, and an arrow goes, with what it alone held on to the picture. A row, a table or a diagram in which nothing is left goes."""
    out = []
    for b in made:
        if isinstance(b, CompareTable):
            rows = [[Said(text="Not covered") if i and _entry(b, row, i) in wrong else c for i, c in enumerate(row)] for row in b.rows]
            whole = DO_NOTHING in b.columns  # there every line belongs to the picture, also one that the books leave open
            if not (rows := [r for r in rows if whole or any(c.citations for c in r)]) or not any(c.citations for r in rows for c in r):
                continue
            b = CompareTable(columns=b.columns, rows=rows)
        elif isinstance(b, Diagram) and not b.own and not (b := _connected([a for a in b.arrows if a.text not in wrong])):
            continue
        out.append(b)
    return out


def statements(b: Block) -> list[Said]:
    """The statements of a block that need a passage behind them. A quotation was compared with its passage by code, and a book list with the catalogue."""
    if getattr(b, "own", False):
        return []
    if isinstance(b, Summary | Script):
        return b.sentences
    if isinstance(b, Definition):
        return [Said(text=f"{b.term}: {b.definition}", citations=b.citations)]
    if isinstance(b, Steps):
        return b.items
    if isinstance(b, Diagram):
        return [Said(text=a.text, citations=a.citations) for a in b.arrows]
    if isinstance(b, Brief):  # not the pick: it is a judgement, and counting it as backed would be wrong
        return [*([b.so_what] if b.so_what else []), *b.reasons, *b.say]
    if isinstance(b, Marks):
        return [Said(text=x.text, citations=x.citations) for x in [*b.points, *b.mistakes, *([b.better] if b.better else []), *b.worked]]
    if isinstance(b, CompareTable):
        return [Said(text=_entry(b, row, i), citations=c.citations) for row in b.rows for i, c in enumerate(row) if i and c.text != "Not covered" and not (b.columns[i] in ALWAYS_THERE and not c.citations)]
    return []


MARK_NAMES = {"correct": "Correct", "complete": "Complete", "why": "Explains why", "limits": "Names limits", "clear": "Clear to listen to", "data": "Reads the data",
              "first": "Decision first", "reason": "Business reason", "cost": "Cost of a mistake", "numbers": "Numbers right", "change": "Says what would change your mind", "payback": "How it pays back"}
MARKED = "A model compared your reply with the passages, and it can be wrong."
FROM_TABLE = "(from the made-up table)"
DOUBTED = "This allows no exception, and no page that was read backs it."
SHOWN = "These points come from the pages. No reply was marked."


def _marked(b: Marks) -> str:
    line = lambda s: f"- {_cited(s.text, s.citations)}"  # noqa: E731
    parts = [f"**{b.question}**" + (f"\n\n{b.total} of {b.most}" if b.most else ""), "\n".join(f"- {MARK_NAMES[m.name]}: {'not judged' if m.score is None else f'{m.score} of 4'}. {m.reason}" for m in b.marks)]
    for title, lines in (("What was right", [line(p) for p in b.points if p.said == "yes"]), ("What is missing" if b.marks else "What the pages say", [line(p) + (" You said a part of it." if p.said == "partly" else "") for p in b.points if p.said in ("no", "partly")]),
                         ("What to correct", [line(p) for p in b.points if p.said == "opposite"] + [f"{line(m)} You wrote “{m.said}”" for m in b.mistakes] + [f"- {DOUBTED} You wrote “{x}”" for x in b.doubts]),
                         ("Say this next time", [line(b.better)] if b.better else []), ("The worked answer", [f"{line(w)} {w.here}".rstrip() + (f" {FROM_TABLE}" if w.text and not w.citations else "") for w in b.worked] + ([f"- {b.result}"] if b.result else [])),
                         ("Next question", [b.next] if b.next else [])):
        if lines:
            parts.append(f"**{title}**\n\n" + "\n".join(lines))
    return "\n\n".join([p for p in parts if p] + [MARKED if b.marks else SHOWN])


REMEMBER = "To help you remember, not from your library"
SUGGESTED = "Suggested from the pages below. The decision is yours."
HEADS = {"decision": ("So what", "Why"), "case": ("Bottom line for the business", "What it brings"), "explain": ("Bottom line for the business", "What it means"), "risk": ("So what", "What can go wrong")}


PLAN = "The plan as a picture"
SAID_ALOUD = 12  # words of a line for the meeting
AGAINST, HAVE, SAY = "What speaks against it", "What you have", "Say it in the meeting"
UNSURE = "No page can say whether that is enough. A quote or a small trial can."


def _briefed(b: Brief) -> str:
    first, second = HEADS[b.mode]
    p = b.pick if b.settled else None
    plan = [f"First: {p.first}" if p.first else "", f"Measure: {', '.join(p.measures)}." if p.measures else "", f"Stop when: {p.stop}" if p.stop else "", p.look] if p else []
    parts = ["\n\n".join(filter(None, [f"**Recommendation**\n\n{p.text}", "\n".join(f"- {x}" for x in plan if x), SUGGESTED])) if p else b.open, f"**{first}**\n\n{_cited(b.so_what.text, b.so_what.citations)}" if b.so_what else ""]
    side = lambda against: [_cited(r.text, r.citations) for r in b.reasons if (r.side == "against") == against]  # noqa: E731
    for title, lines in ((second, side(False)), (AGAINST, side(True)), (HAVE, [f"{g.text}, {'your input' if g.origin == 'yours' else 'worked out from it'}" for g in b.given] + ([UNSURE] if b.given else [])), ("Inputs needed from you", b.needs), (SAY, list(filter(None, [p and p.opening, *(_cited(x.text, x.citations) for x in b.say), p and p.closing]))), ("Where the numbers come from", [f"{n.text}, your input" if n.origin == "yours" else f"{n.text} {_marks(n.citations)}" for n in b.numbers])):
        parts.append(f"**{title}**\n\n" + "\n".join(f"- {x}" for x in lines) if lines else "")
    return "\n\n".join(filter(None, parts))


def as_text(blocks: list[Block]) -> str:
    """The answer as Markdown, for everything that reads text: copying, exports, the search in old answers, the evaluators and older clients."""
    out = []
    for b in blocks:
        if isinstance(b, Summary):
            out.append(" ".join(_cited(s.text, s.citations) for s in b.sentences))
        elif isinstance(b, Script):
            begins = {p.start: f"\n\n**{p.title}**\n\n" for p in b.parts}
            out.append("".join(f"{begins.get(i, ' ')}{s.text}" for i, s in enumerate(b.sentences)).strip() + (f"\n\nSources: {marks}" if (marks := _marks(_once(b.sentences))) else ""))
        elif isinstance(b, Definition):
            out.append(f"**{b.term}**: {_cited(b.definition, b.citations)}")
        elif isinstance(b, Steps):
            out.append("\n".join(f"{i}. {_cited(s.text, s.citations)}" for i, s in enumerate(b.items, 1)))
        elif isinstance(b, CompareTable):
            line = lambda cells: "| " + " | ".join(c.replace("|", "\\|") for c in cells) + " |"  # noqa: E731
            out.append("\n".join([line(b.columns), line(["---"] * len(b.columns)), *(line([_cited(c.text, c.citations) for c in r]) for r in b.rows)]))
        elif isinstance(b, PassageQuote):
            out.append(f"“{b.text}” [{b.citations[0].n}]")
        elif isinstance(b, BookList):
            out.append("\n".join("- " + ", ".join(filter(None, [b2.title, "by " + " and ".join(b2.authors[:3]) if b2.authors else "", str(b2.year or "")])) + "".join(f" [{c.n}]" for c in b2.citations) for b2 in b.items))
        elif isinstance(b, Diagram):
            out.append(f"**{PLAN if b.own else 'How it fits together'}**\n\n" + "\n".join(f"- {_cited(a.text, a.citations)}" for a in b.arrows))
        elif isinstance(b, Illustration):
            out.append(f"**{b.label}**\n\n" + "\n".join(f"- {x}" for x in [*(f"{y} (yours)" for y in b.yours), *(f"{a} (assumed)" for a in b.assumed), *(f"{s.text}: {s.sum}" for s in b.sums)]))
        elif isinstance(b, Aid):
            out.append(f"**{REMEMBER}**\n\n" + "\n".join(f"- {x}" for x in (b.analogy, b.mnemonic) if x))
        elif isinstance(b, Brief):
            out.append(_briefed(b))
        elif isinstance(b, Marks):
            out.append(_marked(b))
        elif isinstance(b, Abstain):
            out.append(f"{b.reason} {b.library_boundary}".strip())
        else:
            out.append(b.text)
    return "\n\n".join(filter(None, out))


def refs(blocks: list[Block]) -> set[int]:
    """The numbers of all passages that the answer cites."""
    return {c.n for b in blocks for x in [b, *getattr(b, "sentences", []), *getattr(b, "items", []), *getattr(b, "arrows", []), *(statements(b) if isinstance(b, Marks | Brief) else []), *(c for r in getattr(b, "rows", []) for c in r)] for c in getattr(x, "citations", [])}


def read(raw: list[dict] | None) -> list[Block]:
    return ANY.validate_python(raw or [])


def dump(blocks: list[Block]) -> list[dict]:
    return ANY.dump_python(blocks, exclude_none=True)
