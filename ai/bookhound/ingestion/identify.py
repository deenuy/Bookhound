"""What is this file? A cascade: rules, then a decision model on the text, then the vision model on the page images.
Each step runs only when the one before it is unsure. The vision model is also asked when the title or authors are missing.

    rules -> decide_type -> look -> done
       |__________|___________________^

A LangGraph state machine, like the agent, because the order has branches and one of them must never be taken by accident:
no edge leads from a collection that opted out of AI to a model. It keeps no checkpoints. Postgres already knows the stage.

Every decision keeps its evidence, so a wrong label can be explained, corrected by the reader and counted in evals.
"""
import re
from datetime import date
from pathlib import Path
from typing import Literal, TypedDict

import openai
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from .. import prompts, tracing
from ..config import DOC_TYPES, TOPICS, settings
from ..llm import decide, models
from .extract import COPYRIGHT, Front

CONFIDENT = 0.75
HEAD = 3  # pages that say what a file is. A book is also known by its copyright and contents pages, which come later


class Identity(BaseModel):
    """The vision model fills this in from the first pages."""
    doc_type: Literal["book", "paper", "article", "report", "slides", "other"]
    confidence: float = Field(ge=0, le=1)
    evidence: list[str] = Field(description="What on the page shows the type, in a few words each", max_length=5)
    title: str
    authors: list[str] = []
    year: int | None = None
    publisher: str | None = None
    summary: str = Field(description="One or two plain sentences on what the document covers")
    topics: list[str] = Field(description="One to three topics from the allowed list", max_length=3)


# (type, weight, reason, pattern). Patterns for a book run on every front page, the others on the first three.
RULES = [
    ("paper", 4, "arXiv identifier", r"arxiv:\s*\d{4}\.\d{4,5}"),
    ("paper", 3, "abstract heading", r"^\s*abstract\b"),
    ("paper", 2, "proceedings or journal line", r"\b(proceedings of|conference on|journal of|transactions on|preprint)\b"),
    ("paper", 1, "DOI", r"\b10\.\d{4,9}/\S+"),
    ("book", 4, "ISBN", r"\bisbn(?:-1[03])?[:\s]*[\d-]{10,17}"),
    ("book", 3, "copyright page", r"all rights reserved|library of congress|no part of this publication"),
    ("book", 2, "table of contents with chapters", r"\bcontents\b[\s\S]{0,400}\bchapter\b|\bcontents\b[\s\S]{0,200}\n\s*1\s"),
    ("article", 3, "read time or post date", r"\b\d+\s*min(ute)?s? read\b|\bposted on\b|\bpublished on\b"),
    ("article", 2, "byline", r"^\s*by\s+[A-Z][a-z]+\s+[A-Z][a-z]+"),
    ("article", 1, "web address in header", r"^https?://"),
    ("report", 3, "executive summary", r"\bexecutive summary\b|\bkey findings\b"),
    ("report", 3, "report wording", r"\bwhite\s?paper\b|\bannual report\b|\bmarket guide\b|\btechnical report\b|\bprepared for\b"),
]


def by_rules(f: Front, ext: str = ".pdf") -> dict:
    text, front = "\n".join(f.texts[:HEAD]), "\n".join(f.texts)
    score = dict.fromkeys(DOC_TYPES, 0.0)
    why = {t: [] for t in DOC_TYPES}
    def add(t, w, reason):
        score[t] += w
        why[t].append(reason)
    for t, w, reason, pattern in RULES:
        if re.search(pattern, front if t == "book" else text, re.I | re.M):
            add(t, w, reason)
    if ext == ".epub":
        add("book", 3, "EPUB file")
    if f.publisher or f.isbn:
        add("book", 3, "publisher details in the file")
    if f.page_count >= 120:
        add("book", 3, f"{f.page_count} pages")
    elif 4 <= f.page_count <= 45 and re.search(r"^\s*(references|bibliography)\b", f.tail, re.I | re.M):
        add("paper", 2, "ends with references")
    if sum(o["title"].lower().startswith(("chapter", "part ")) for o in f.outline) >= 3:
        add("book", 3, "chapters in the outline")
    if f.landscape and len(front) / max(len(f.texts), 1) < 900:
        add("slides", 4, "landscape pages with little text")
    if f.page_count <= 12 and not any(score.values()) and len(text) > 800:
        add("article", 1, "short continuous text")
    best = max(score, key=score.get)
    total = sum(score.values())
    if not total:
        return {"doc_type": "other", "confidence": 0.0, "evidence": ["no known signals"]}
    # Confidence needs both agreement between signals and enough of them.
    return {"doc_type": best, "confidence": round(score[best] / total * min(score[best] / 4, 1), 2), "evidence": why[best]}


def split_authors(text: str) -> list[str]:
    """Names in reading order. Knows "Doe, Jane; Roe, Sam", "Doe, Jane" and "Jane Doe, Sam Roe & Kim Poe"."""
    def turn(name: str) -> str:
        last, _, first = (x.strip() for x in name.partition(","))
        return f"{first} {last}" if first and "," not in first and not re.match(r"(jr|sr|ph\.?d|md|inc|ltd|llc)\b", first, re.I) else name
    text = text.strip(" ;,")
    if ";" in text:
        names = [turn(n.strip()) for n in text.split(";")]
    elif re.fullmatch(r"[^\s,&]+,\s*[^\s,&]+(\s+[^\s,&]+)?", text) and " and " not in text:
        names = [turn(text)]
    else:
        names = re.split(r"[,&]| and ", text)
    # Export tools leave their own file name in this field, such as "welcome.html".
    return [n for x in names if (n := x.strip()) and not re.search(r"\.(x?html?|docx?|pdf|indd|tex)$|^(unknown|admin|user|author)$", n, re.I)][:12]


def _title(f: Front, path: Path) -> tuple[str, bool]:
    """The title, and whether the document itself gave it. A file name is only a stand-in."""
    meta = f.meta_title
    # Some shops add the buyer to the title: "A Book (for Sam Reader)". It stays when the file name has it too, as in "(for Beginners)".
    if (m := re.search(r"\s*\(for [^)]*\)?$", meta)) and m[0].strip().lower() not in path.stem.lower():
        meta = meta[:m.start()]
    number = not re.search(r"[^\W\d_]", meta) and meta not in path.stem  # an order number, but not a book called "1984"
    bad = not meta or number or len(meta) < 5 or re.search(r"\.(docx?|pdf|tex|indd|dvi|x?html?)$|^microsoft word|^untitled|^\(?anonymous", meta, re.I)
    if not bad:
        return meta, True
    return (f.headline, True) if len(f.headline) >= 6 else (re.sub(r"[_\-.]+", " ", path.stem).strip(), False)


def _topics(text: str) -> list[str]:
    low = text.lower()
    hits = {t: sum(len(re.findall(r"\b" + re.escape(k), low)) for k in keys) for t, keys in TOPICS.items()}
    ranked = sorted((t for t in hits if hits[t] >= 2), key=lambda t: -hits[t])
    return ranked[:3]


def valid_isbn(text: str) -> str:
    """The digits when the check digit is right, otherwise nothing. Scans and page numbers produce many near misses."""
    s = re.sub(r"[^\dXx]", "", text).upper()
    if len(s) == 13 and s.isdigit() and s[:3] in ("978", "979"):
        return s if sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(s)) % 10 == 0 else ""
    if re.fullmatch(r"\d{9}[\dX]", s):
        return s if sum((10 if c == "X" else int(c)) * (10 - i) for i, c in enumerate(s)) % 11 == 0 else ""
    return ""


def _year(f: Front, head: str) -> int | None:
    """The copyright line names the edition. Other years near the front are often of works it mentions."""
    now = date.today().year + 1
    marked = [int(y) for t in f.texts for y in re.findall(r"(?:\u00a9|\(c\)|copyright)\D{0,20}((?:19|20)\d\d)\b", t, re.I)]
    return f.year or max((y for y in marked if 1900 < y <= now), default=None) or \
        max((y for y in map(int, re.findall(r"\b(19[6-9]\d|20[0-4]\d)\b", head[:4000])) if y <= now), default=None)


BOILERPLATE = re.compile(r"""(\.\s?){6,}|rights\ reserved|copyright|\u00a9|\bisbn|trademark|warrant(y|ies)|liab(le|ility)|reproduced|permission|disclaim|accuracy\ of
    |early\ (release|access)|bulk|(quantity|special)\ (sales\ )?discounts?|may\ be\ purchased|sales\ promotion|errata|revision\ history|table\ of\ contents|library\ of\ congress|cataloging""", re.I | re.X)


class State(TypedDict, total=False):
    front: Front
    path: Path
    ai: bool        # false when the collection opted out: no step that calls a model can be reached
    found: dict     # the catalogue entry so far


def rules(s: State) -> dict:
    f, path = s["front"], s["path"]
    text, head = "\n".join(f.texts), "\n".join(f.texts[:HEAD])
    first = by_rules(f, path.suffix.lower()) if path.suffix.lower() != ".eml" else {"doc_type": "email", "confidence": 1.0, "evidence": ["mail file"]}
    ids = {k: m.group(1) for k, p in {"arxiv": r"arxiv:\s*(\d{4}\.\d{4,5})", "doi": r"\b(10\.\d{4,9}/[^\s,;]+)"}.items() if (m := re.search(p, head, re.I))}
    isbns = [f.isbn, *re.findall(r"isbn(?:-1[03])?(?:\s*\([^)]{1,20}\))?[:\s]*([\dXx-]{10,17})", text, re.I)]
    if isbn := next((v for i in isbns if (v := valid_isbn(i))), ""):
        ids["isbn"] = isbn
    title, named = _title(f, path)
    # The first real paragraph. Contents, copyright pages and sales notes are not a description.
    paragraph = next((p for t in f.texts for p in re.split(r"\n\s*\n|(?<=\.)\n", t) if len(p) > 200 and not BOILERPLATE.search(p)), "")
    authors = split_authors(f.meta_author)
    return {"found": {**first, "type_source": "rules", "title": title, "year": _year(f, head), "authors": authors, "publisher": f.publisher or None,
                      "summary": re.sub(r"\s+", " ", paragraph)[:300].strip(), "topics": _topics(head), "identifiers": ids,
                      "rules": {k: first[k] for k in ("doc_type", "confidence")}, "filled": [],
                      "missing": [k for k, gone in (("title", not named), ("authors", not authors)) if gone]}}


def decide_type(s: State) -> dict:
    f = s["front"]
    if d := decide.doc_type(s["path"].name, f.page_count, "\n".join(f.texts[:HEAD])):
        return {"found": s["found"] | {"doc_type": d[0], "confidence": round(d[1], 2), "evidence": ["decision model on the first pages"], "type_source": "decision"}}
    return {}


def look(s: State) -> dict:
    """The vision model reads the cover, title and copyright pages. It decides the type only when the rules could not."""
    f, found = s["front"], s["found"]
    rights = next((t for t in f.texts[HEAD:] if COPYRIGHT.search(t)), "")
    try:
        seen = models.ask_json(
            "identify", Identity, prompts.get("identify", topics=", ".join(TOPICS)),
            f"File name: {s['path'].name}\nPages in file: {f.page_count}\nRules suggest: {found['rules']['doc_type']} ({found['rules']['confidence']})\n"
            f"Text of the first pages:\n{chr(10).join(f.texts[:HEAD])[:3000]}\n{rights[:1500]}", f.images)
    except (ValueError, openai.APIStatusError) as e:  # an answer that can not be used. A lost connection is raised, and tried again
        return {"found": found | {"evidence": [*found["evidence"], f"the vision model gave no usable answer ({type(e).__name__})"]}}
    new = {"summary": seen.summary, "topics": [t for t in seen.topics if t in TOPICS]}
    if _unsure(s):
        new |= {"doc_type": seen.doc_type, "confidence": seen.confidence, "evidence": seen.evidence, "type_source": "vision",
                "title": seen.title.strip(), "authors": seen.authors, "year": seen.year, "publisher": seen.publisher}
    else:  # the rules were sure, so only the gaps are filled
        new |= {k: v for k, v in (("title", seen.title.strip()), ("authors", seen.authors)) if k in found["missing"]}
        new |= {k: getattr(seen, k) for k in ("year", "publisher") if not found[k]}
    new = {k: v for k, v in new.items() if v}  # an empty answer never replaces something that was found
    return {"found": found | new | {"filled": sorted(new)}}


def _unsure(s: State) -> bool:
    return settings().vision_mode == "always" or s["found"]["confidence"] < CONFIDENT


def after_rules(s: State) -> str:
    mode = settings().vision_mode
    return "decide_type" if s["ai"] and s["found"]["confidence"] < CONFIDENT and mode != "always" else after_decide(s)


def after_decide(s: State) -> str:
    if not s["ai"] or models.is_offline() or settings().vision_mode == "off":
        return END
    gaps = s["found"]["missing"] and s["front"].images and s["found"]["doc_type"] != "email"
    return "look" if _unsure(s) or gaps else END


def build():
    g = StateGraph(State)
    for node in (rules, decide_type, look):
        g.add_node(node.__name__, tracing.step(node))
    g.add_edge(START, "rules")
    g.add_conditional_edges("rules", after_rules, ["decide_type", "look", END])
    g.add_conditional_edges("decide_type", after_decide, ["look", END])
    g.add_edge("look", END)
    return g.compile()


GRAPH = build()


def identify(f: Front, path: Path, ai_enabled: bool = True) -> dict:
    return GRAPH.invoke({"front": f, "path": path, "ai": ai_enabled})["found"]
