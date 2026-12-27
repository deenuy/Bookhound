"""What is this file? A cascade: rules, then a decision model on the text, then the vision model on the page images.
Each step runs only when the one before it is unsure.

Every decision keeps its evidence, so a wrong label can be explained, corrected by the reader and counted in evals.
"""
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .. import prompts
from ..config import DOC_TYPES, TOPICS, settings
from ..llm import decide, models
from .extract import Front

CONFIDENT = 0.75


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


# (type, weight, reason, pattern). Patterns run on the first three pages unless stated otherwise.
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
    text = "\n".join(f.texts)
    score = dict.fromkeys(DOC_TYPES, 0.0)
    why = {t: [] for t in DOC_TYPES}
    def add(t, w, reason):
        score[t] += w
        why[t].append(reason)
    for t, w, reason, pattern in RULES:
        if re.search(pattern, text, re.I | re.M):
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
    if f.landscape and sum(map(len, f.texts)) / max(len(f.texts), 1) < 900:
        add("slides", 4, "landscape pages with little text")
    if f.page_count <= 12 and not any(score.values()) and len(text) > 800:
        add("article", 1, "short continuous text")
    best = max(score, key=score.get)
    total = sum(score.values())
    if not total:
        return {"doc_type": "other", "confidence": 0.0, "evidence": ["no known signals"]}
    # Confidence needs both agreement between signals and enough of them.
    return {"doc_type": best, "confidence": round(score[best] / total * min(score[best] / 4, 1), 2), "evidence": why[best]}


def _title(f: Front, path: Path) -> str:
    meta = f.meta_title
    bad = not meta or len(meta) < 5 or re.search(r"\.(docx?|pdf|tex|indd|dvi)$|^microsoft word|^untitled|^\(?anonymous", meta, re.I)
    if not bad:
        return meta
    return f.headline if len(f.headline) >= 6 else re.sub(r"[_\-.]+", " ", path.stem).strip()


def _topics(text: str) -> list[str]:
    low = text.lower()
    hits = {t: sum(len(re.findall(r"\b" + re.escape(k), low)) for k in keys) for t, keys in TOPICS.items()}
    ranked = sorted((t for t in hits if hits[t] >= 2), key=lambda t: -hits[t])
    return ranked[:3]


def identify(f: Front, path: Path, ai_enabled: bool = True) -> dict:
    text = "\n".join(f.texts)
    rules = by_rules(f, path.suffix.lower()) if path.suffix.lower() != ".eml" else {"doc_type": "email", "confidence": 1.0, "evidence": ["mail file"]}
    found = {k: m.group(1) for k, p in {
        "arxiv": r"arxiv:\s*(\d{4}\.\d{4,5})", "doi": r"\b(10\.\d{4,9}/[^\s,;]+)", "isbn": r"isbn(?:-1[03])?[:\s]*([\d-]{10,17})"}.items()
        if (m := re.search(p, text, re.I))}
    if f.isbn:
        found["isbn"] = f.isbn
    years = [int(y) for y in re.findall(r"\b(19[6-9]\d|20[0-4]\d)\b", text[:4000])]
    # The first real paragraph. Contents and copyright pages are not a description.
    paragraph = next((p for t in f.texts for p in re.split(r"\n\s*\n|(?<=\.)\n", t) if len(p) > 200 and not re.search(r"(\.\s?){6,}|rights reserved", p)), "")
    out = {**rules, "type_source": "rules", "title": _title(f, path), "year": f.year or max(years, default=None),
           "authors": [a.strip() for a in re.split(r"[;,]| and ", f.meta_author) if a.strip()][:12], "publisher": f.publisher or None,
           "summary": re.sub(r"\s+", " ", paragraph)[:300].strip(), "topics": _topics(text), "identifiers": found,
           "rules": {k: rules[k] for k in ("doc_type", "confidence")}}
    mode = settings().vision_mode
    if ai_enabled and rules["confidence"] < CONFIDENT and mode != "always" and (d := decide.doc_type(path.name, f.page_count, text)):
        out |= {"doc_type": d[0], "confidence": round(d[1], 2), "evidence": ["decision model on the first pages"], "type_source": "decision"}
    if ai_enabled and not models.is_offline() and mode != "off" and (mode == "always" or out["confidence"] < CONFIDENT):
        seen = models.ask_json(
            "identify", Identity,
            prompts.get("identify", topics=", ".join(TOPICS)),
            f"File name: {path.name}\nPages in file: {f.page_count}\nRules suggest: {rules['doc_type']} ({rules['confidence']})\n"
            f"Text of the first pages:\n{text[:3000]}", f.images)
        out |= seen.model_dump(exclude={"topics", "title"}) | {"type_source": "vision"}
        out["title"] = seen.title.strip() or out["title"]
        out["topics"] = [t for t in seen.topics if t in TOPICS] or out["topics"]
    return out
