"""Whether a book arrived whole. Counted by code from what was stored, so it costs no model call and gives the same answer twice.

It runs as the last step of every book, and its results are scores on the trace of that book. `bookhound eval ingestion` runs it again for
the whole library, and adds one question that only search can answer: does a sentence from a book lead back to its page?
"""
import re

from .. import db
from .passages import _CONTENTS, OVERLAP, WORDS, _layout

# The marks a book must reach. They were chosen before the first run, and a book that misses one is for a person to look at.
LEAST = {"pages with text": 0.8, "words kept": 0.99, "layout kept": 0.95, "readable": 0.99, "with a vector": 1.0}


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w{3,}", text.lower()))


def check(doc_id: int, ai: bool = True) -> dict:
    """{what: share from 0 to 1}, with the counts behind it. A share is None when there is nothing to measure."""
    pages = db.rows("SELECT page_no, text FROM pages WHERE document_id=%s ORDER BY page_no", (doc_id,))
    chunks = db.rows("SELECT page_no, section, text, embedding IS NOT NULL AS vector FROM chunks WHERE document_id=%s", (doc_id,))
    count = db.one("SELECT page_count AS n FROM documents WHERE id=%s", (doc_id,))["n"]
    stored: dict[int, str] = {}
    for c in chunks:
        stored[c["page_no"]] = f"{stored.get(c['page_no'], '')}\n{c['section']}\n{c['text']}"
    words = kept = lines = whole = 0
    for p in pages:
        if len(p["text"]) <= 40 or len(_CONTENTS.findall(p["text"])) > 4:  # an empty page, or a contents page, is left out on purpose
            continue
        there, here = _words(p["text"]), stored.get(p["page_no"], "")
        words, kept = words + len(there), kept + len(there & _words(here))
        page = p["text"].split("\n")
        special = [ln.rstrip() for ln, kind in zip(page, _layout(page)) if kind and ln.strip() and len(ln.split()) <= WORDS]
        lines, whole = lines + len(special), whole + sum(ln in set(here.split("\n")) for ln in special)
    n = len(chunks)
    shares = {
        "pages with text": sum(len(p["text"]) > 40 for p in pages) / max(count, 1),
        "words kept": kept / words if words else None,
        "layout kept": whole / lines if lines else None,
        "readable": 1 - sum("�" in c["text"] for c in chunks) / n if n else None,
        "with a vector": sum(c["vector"] for c in chunks) / n if n and ai else None,
        "with a chapter": sum(bool(c["section"]) for c in chunks) / n if n else None,
    }
    faults = [k for k, least in LEAST.items() if shares[k] is not None and shares[k] < least] + ([] if n else ["no passage"])
    faults += ["a passage is too long"] if any(len(c["text"].split()) > WORDS + OVERLAP + 5 for c in chunks) else []
    return {"shares": {k: None if v is None else round(v, 4) for k, v in shares.items()}, "pages": count, "passages": n, "lines of code and tables": lines, "faults": faults}
