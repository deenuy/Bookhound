"""Which kind of question was asked, and which blocks its answer is made of.

This is the only list of its sort. The instructions for the writer, the form it fills in and the check of the result are all made from it.
Code decides the kind, from the words of the question and from what `authors` found. It changes how an answer looks and never what is searched.
"""
import re
from dataclasses import dataclass

from .authors import SUMMARISES, Named, words


@dataclass(frozen=True)
class Kind:
    allowed: tuple[str, ...]            # block types, in the order in which they are shown
    required: tuple[str, ...] = ()
    fields: tuple[str, ...] = ()        # what the model fills in, see blocks.FIELDS. Empty: code writes the answer
    prompt: str = "write_blocks"        # the instructions that go with the form, a name from prompts.CURRENT


SPOKEN = ("summary", "script", "illustration", "diagram", "steps", "aid", "markdown")
VERSUS = ("summary", "script", "compare_table", "illustration", "diagram", "aid", "markdown")
KINDS = {
    "topical": Kind(("summary", "steps", "passage_quote", "markdown"), ("summary",), ("summary", "steps", "details", "quotes")),
    "known_item": Kind(("summary", "passage_quote", "markdown"), ("summary",), ("summary", "details", "quotes")),
    "author_scoped": Kind(("summary", "passage_quote", "markdown"), ("summary",), ("summary", "details", "quotes")),
    "comparison": Kind(("summary", "compare_table", "markdown"), ("summary", "compare_table"), ("summary", "table")),
    "definition": Kind(("summary", "definition", "passage_quote", "markdown"), ("definition",), ("definition", "details", "quotes")),
    "summarize_doc": Kind(("summary", "steps", "markdown"), ("summary",), ("summary", "steps")),
    "navigational": Kind(("summary", "book_list", "markdown"), ("book_list",), ("books",)),
    "unanswerable": Kind(("abstain",), ("abstain",)),
    "chit_chat": Kind(("markdown",), ("markdown",)),
    # An answer to say aloud, for the interview coach (coach.py). `_plain` never chooses one of these.
    # `steps` is the picture in words, when no arrows hold together. Two things side by side have their table already.
    "spoken": Kind(SPOKEN, ("summary", "script"), ("headline", "script", "diagram", "analogy", "mnemonic", "points"), "coach_write"),
    "spoken_long": Kind(SPOKEN, ("summary", "script"), ("headline", "beats", "diagram", "analogy", "mnemonic", "points"), "coach_write"),
    "spoken_design": Kind(SPOKEN, ("summary", "script"), ("headline", "design", "diagram", "points"), "coach_write"),
    "spoken_versus": Kind(VERSUS, ("summary", "script", "compare_table"), ("headline", "script", "table", "diagram", "analogy", "mnemonic", "points"), "coach_write"),
    "spoken_versus_long": Kind(VERSUS, ("summary", "script", "compare_table"), ("headline", "beats", "table", "diagram", "analogy", "mnemonic", "points"), "coach_write"),
    # A briefing for an executive (executive.py): for a decision, to explain something, and on what can go wrong.
    "brief": Kind(("brief", "compare_table", "diagram", "markdown"), ("brief",), ("so_what", "reasons", "options", "pick", "needs", "say", "diagram"), "exec_write"),
    "brief_case": Kind(("brief", "compare_table", "diagram", "markdown"), ("brief",), ("so_what", "gains", "options", "pick", "needs", "say", "diagram"), "exec_write"),  # to win a board over
    "brief_explained": Kind(("brief", "markdown"), ("brief",), ("so_what", "means"), "exec_write"),
    "brief_risks": Kind(("brief", "markdown"), ("brief",), ("so_what", "risks", "needs"), "exec_write"),
    "marks": Kind(("marks",), ("marks",)),  # what the interviewer says to a reply (interviewer.py)
}  # A follow-up has no entry: it takes the kind of the question it stands for.

THING = r"(?:books?|papers?|titles?|documents?|articles?|reports?|slides)"
COMPARES = re.compile(r"\bcompar(?:e|es|ed|ing|ison)\b|\bdifferences?\s+between\b|\bdiffers?\b|\bversus\b|\bvs\b", re.I)
WHICH = re.compile(rf"^(?:(?:which|what|how many)\s+(?:of\s+(?:my|the)\s+)?(?:other\s+)?{THING}\b|(?:show|list|find|give|name)\s+(?:me\s+)?(?:(?:all|the|my|every|any|some|other)\s+)*{THING}\b"
                   rf"|(?:do\s+(?:i|we)\s+have|(?:is|are)\s+there)\s+(?:(?:any|a|some|other)\s+)*{THING}\b|what\s+(?:else\s+)?(?:has|have|did)\s+.{{2,60}}\s(?:written|write|published|publish)\b)", re.I)
WORK = re.compile(r"\b(?:chapters?|part|book|paper|report|article)\b", re.I)
DEFINES = re.compile(r"^(?:what\s+(?:is|are)\s+(?:an?\s+)?(?P<a>.+?)|define\s+(?:the\s+term\s+)?(?P<b>.+?)|what\s+does\s+(?P<c>.+?)\s+mean|(?:what\s+is\s+)?the\s+meaning\s+of\s+(?P<d>.+?))\s*[?.]*$", re.I)
NO_TERM = re.compile(r"^(?:the|your|my|our|their|his|her|its|this|that|these|those|some|good|best)\b|,|;|\b(?:and|or|when|why|how|for|if|used|to)\b", re.I)
GOES_ON = re.compile(r"^(?:and|so|then|or|but|what about|how about)\b", re.I)
TALK = re.compile(r"^(?:(?P<hello>hi|hello|hey|good (?:morning|afternoon|evening))|(?P<thanks>thanks?|thank you|many thanks|thanks a lot|thank you (?:very|so) much)|(?P<bye>bye|goodbye|good night))(?: there| bookhound)?[\s!.]*$", re.I)


def small_talk(question: str) -> str | None:
    """The reply to a greeting or a thank you, which nobody has to search a library for."""
    if not (m := TALK.match(question.strip())):
        return None
    return "Hello. Ask about anything in your library, and the answer shows the pages it comes from." if m["hello"] else "You are welcome." if m["thanks"] else "Goodbye."


def _plain(question: str, n: Named | None, document: bool) -> str:
    q = question.strip()
    if small_talk(q):
        return "chit_chat"
    if COMPARES.search(q):
        return "comparison"
    if WHICH.search(q) and not document:
        return "navigational"
    if SUMMARISES.search(q) and (document or (n and n.titles) or WORK.search(q)):
        return "summarize_doc"
    known = n and n.status == "known"
    if known and n.people:
        return "author_scoped"
    if known:
        return "known_item"
    if (m := DEFINES.match(q)) and (term := next(filter(None, m.groupdict().values()))) and len(term.split()) <= 6 and not NO_TERM.search(term):
        return "definition"
    return "known_item" if document else "topical"


def of(asked: str, question: str, n: Named | None, document: bool = False, earlier: list[str] = ()) -> str:
    """`asked` is what the reader typed and `question` the same as the planner made it stand alone. The first word on it is the reader's.
    A follow-up such as "and for papers?" takes the kind of the question before it."""
    kind = _plain(asked, n, document)
    if kind != "topical":
        return kind
    if (kind := _plain(question, n, document)) == "topical" and earlier and GOES_ON.match(asked.strip()):
        before = _plain(earlier[0], None, document)
        return kind if before in ("chit_chat", "author_scoped") else before
    return kind


TO_DO = re.compile(r"\b(?:ways?|methods?|approach(?:es)?|options?|techniques?|strateg(?:y|ies)|steps?|tools?|reasons?|algorithms?|how|used|needed)\s+to\b", re.I)  # "ways to copy a file" compares nothing with a file
PAIR = [re.compile(p, re.I) for p in (
    r"\bbetween\s+(?P<a>.+?)\s+and\s+(?P<b>.+?)(?=\s+(?:in|when|for|with|on|as|according|under|from)\b|[?.,;]|$)",
    r"(?P<a>(?:[\w-]+\s+){0,2}[\w-]+)\s+(?:versus|vs\.?)\s+(?P<b>[\w-]+(?:\s+[\w-]+){0,2}?)(?=\s+(?:in|when|for|with|on|as|according|under|from)\b|[?.,;:]|$)",
    r"\bcompare\s+(?:how\s+)?(?P<a>.+?)\s+(?:and|with|to)\s+(?P<b>.+?)(?=\s+(?:in|when|for|on|as|according|under|from|explain|explains|describe|describes|define|defines|see|treat|handle)\b|[?.,;]|$)",
    r"\bhow\s+(?:do|does|is|are)\s+(?P<a>.+?)\s+(?:and|differ(?:ent)?\s+from|compare(?:d)?\s+(?:to|with))\s+(?P<b>.+?)(?=\s+(?:differ|compare|in|when|for|on|as)\b|[?.,;]|$)")]


def compared(question: str, n: Named | None = None, asked: str = "") -> list[str]:
    """The things a question compares, which become the columns of the table. Empty when they can not be told for certain: then the model names them.
    `asked` is what the reader typed. "B-trees vs LSM-trees" names both, and the planner may have made something longer of it."""
    if asked and not GOES_ON.match(asked.strip()) and (things := compared(asked, n)):
        return things
    if n and n.status == "known" and len(n.people) > 1:
        return n.people[:4]
    for p in PAIR:
        if (m := p.search(question)) and not TO_DO.search(m[0]):
            both = [re.sub(r"^(?:an?|the|how|using)\s+", "", m[k].strip(" \"“”'"), flags=re.I) for k in "ab"]
            if all(0 < len(x.split()) <= 5 and words(x) for x in both) and both[0].lower() != both[1].lower():
                return [x[:1].upper() + x[1:] for x in both]
            return []
    return []


def subject(question: str, n: Named | None) -> str:
    """What the books that are asked for should be about. Empty for "which books did she write?"."""
    left = WHICH.sub(" ", question)
    if n:
        for name in (*n.people, n.asked):
            left = re.sub(re.escape(name), " ", left, flags=re.I) if name else left
    drop = set("a an the in my our your i we do does did have has had is are was were be there any all about on of by from for with to that which who library collection cover covers covering covered discuss discusses "
               "mention mentions explain explains explaining deal deals talk talks teach teaches write writes wrote written publish published author authors book books paper papers title titles he she they his her their them me us and or best should can could read".split())
    return " ".join(w for w in re.findall(r"[\w+#.-]+", left) if w.lower().strip(".") not in drop).strip()


def problems(kind: str, blocks: list[dict], things: list[str] = ()) -> list[str]:
    """What the answer lacks for its kind, in words that the model gets back for a second try. Empty when the form is right."""
    k, there = KINDS[kind], [b["type"] for b in blocks]
    out = [f"{t} is missing" for t in k.required if t not in there] + [f"{t} does not belong here" for t in dict.fromkeys(there) if t not in k.allowed]
    if "summary" in there and there[0] != "summary":
        out.append("summary has to come first")
    for b in blocks:
        if b["type"] == "compare_table":
            text = " ".join(words(" ".join([*b["columns"], *(c["text"] for row in b["rows"] for c in row)])))
            out += [f"the table says nothing about {t}" for t in things if (w := words(t)) and w[-1] not in text]
    return out
