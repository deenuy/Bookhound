"""Covers. A book keeps its own. Papers, and files whose first page is only text, get a drawn one, so that a shelf reads at a glance.

Drawing uses no model, and the same document always gets the same cover. The label says what kind of document it is,
the colour follows its topic, and nothing is shown that is not known. The design comes from the curriculum covers in KAbot.
"""
import io
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).with_name("fonts")
SIZE = (600, 750)
DRAWN = {"paper", "article", "email"}  # these never have a designed first page
KIND = {"book": "BOOK", "paper": "PAPER", "article": "ARTICLE", "report": "REPORT", "slides": "SLIDES", "email": "EMAIL", "other": "DOCUMENT"}

# A light surface and a dark accent for each family. Text on them has a contrast of at least 4.5 to 1, which a test checks.
FAMILIES = {
    "blue": ("#EBF0F6", "#33587E", ("Search and retrieval", "Recommender systems")),
    "violet": ("#EFEDF6", "#474584", ("Language models", "Agents")),
    "green": ("#E9F1EC", "#3A6650", ("Machine learning", "Evaluation", "Mathematics and statistics")),
    "gold": ("#FBF2E2", "#7A5A14", ("Data engineering", "Databases", "Distributed systems")),
    "clay": ("#F7EEE8", "#8A4C32", ("Software engineering", "Cloud and infrastructure")),
    "rose": ("#F8ECF0", "#8A4760", ("Security and privacy", "Computer vision")),
    "brown": ("#FAECE7", "#6F5238", ("Product and leadership", "Business and finance")),
    "grey": ("#EFEFF1", "#4A4A4E", ()),
}
INK = (20, 18, 16)


def family(topics: list[str]) -> str:
    return next((name for t in topics for name, (_, _, members) in FAMILIES.items() if t in members), "grey")


def is_designed(first_page: bytes, text: str) -> bool:
    """Whether a first page looks like a cover. A cover is filled with colour or pictures, a text page is mostly paper."""
    img = Image.open(io.BytesIO(first_page)).convert("RGB")
    img.thumbnail((500, 500))
    hue, saturation, light = img.convert("HSV").split()
    filled = sum(1 for s, v in zip(saturation.tobytes(), light.tobytes()) if v < 200 or s > 40) / (img.width * img.height)
    return filled > (0.35 if len(text) > 900 else 0.12)


def make(doc: dict, first_page: bytes | None, text: str = "") -> tuple[bytes, str]:
    """The document's own cover when it has one, and otherwise a drawn one, with which of the two it is: own or drawn.
    An EPUB names its cover, so that is always used."""
    own = first_page and (doc["file_ext"] == ".epub" or (doc["doc_type"] not in DRAWN and is_designed(first_page, text)))
    if own or (first_page and not _can_write(doc["title"])):
        return first_page, "own"
    return draw(doc["title"], doc["doc_type"], doc.get("authors") or [], doc.get("year"), doc.get("topics") or []), "drawn"


@lru_cache
def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / f"{name}.ttf"), size)


def _can_write(text: str) -> bool:
    """Inter has no Chinese, Japanese or Arabic letters, for example. The first page is a better cover than empty boxes."""
    font = _font("Inter-Regular", 40)
    missing = bytes(font.getmask("\U0010FFFF"))
    return all(ord(c) < 128 or c.isspace() or bytes(font.getmask(c)) != missing for c in text)


def _mix(a, b, t: float) -> tuple[int, ...]:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def colours(name: str) -> dict[str, tuple]:
    paper, accent = (tuple(bytes.fromhex(h[1:])) for h in FAMILIES[name][:2])
    return {"paper": paper, "ring": _mix(paper, accent, .28), "line": _mix(paper, accent, .18), "pill": _mix(paper, accent, .14),
            "label": accent, "title": _mix(accent, INK, .35), "detail": _mix(accent, INK, .15)}


def _wrap(d: ImageDraw.ImageDraw, text: str, font, width: int, most: int) -> tuple[list[str], bool]:
    """Lines that fit, and whether all of the text did."""
    lines, line = [], ""
    for word in text.split():
        while d.textlength(word, font=font) > width:  # a long identifier or address
            cut = next(n for n in range(len(word) - 1, 0, -1) if d.textlength(word[:n], font=font) <= width)
            lines, line, word = lines + ([line] if line else []) + [word[:cut]], "", word[cut:]
        if line and d.textlength(f"{line} {word}", font=font) > width:
            lines, line = lines + [line], word
        else:
            line = f"{line} {word}".strip()
    lines += [line] if line else []
    if len(lines) <= most:
        return lines, True
    last = lines[most - 1]
    while last and d.textlength(last + "...", font=font) > width:
        last = last[:-1]
    return lines[:most - 1] + [last.rstrip(" ,:.") + "..."], False


def draw(title: str, doc_type: str, authors: list[str], year: int | None, topics: list[str]) -> bytes:
    (w, h), s = SIZE, 2  # drawn at twice the size and reduced, which gives clean edges
    c, margin, width = colours(family(topics)), 46 * s, (w - 92) * s
    img = Image.new("RGB", (w * s, h * s), c["paper"])
    d = ImageDraw.Draw(img)
    x, y, r = w * s * .78, h * s * .72, w * s * .55
    for i in range(4):
        q = r - i * r / 5
        d.ellipse((x - q, y - q, x + q, y + q), outline=c["ring"], width=2 * s)

    d.text((margin, margin), KIND[doc_type] + (f"  \u00b7  {year}" if year else ""), font=_font("Inter-SemiBold", 23 * s), fill=c["label"])

    main, _, rest = (" ".join(title.split()) or "Untitled").partition(": ")
    most = 4 if rest else 6
    for size in range(56, 33, -3):  # the largest size that needs no more than the lines there are
        font = _font("Inter-SemiBold", size * s)
        lines, fits = _wrap(d, main, font, width, most)
        if fits and len(lines) * size < 230:
            break
    y = margin + 48 * s
    for line in lines:
        d.text((margin, y), line, font=font, fill=c["title"])
        y += round(size * 1.14) * s
    if rest:
        y += 8 * s
        for line in _wrap(d, rest, _font("Inter-Regular", 29 * s), width, 4)[0]:
            d.text((margin, y), line, font=_font("Inter-Regular", 29 * s), fill=c["detail"])
            y += 37 * s
    if authors:
        names = authors[0] if len(authors) == 1 else f"{authors[0]} and {authors[1]}" if len(authors) == 2 else f"{authors[0]} and {len(authors) - 1} others"
        y += 16 * s
        for line in _wrap(d, names, _font("Inter-SemiBold", 25 * s), width, 2)[0]:
            d.text((margin, y), line, font=_font("Inter-SemiBold", 25 * s), fill=c["label"])
            y += 32 * s

    if topics:
        bottom = h * s - margin
        font = _font("Inter-SemiBold", 22 * s)
        d.line((margin, bottom - 66 * s, w * s - margin, bottom - 66 * s), fill=c["line"], width=s)
        d.rounded_rectangle((margin, bottom - 46 * s, margin + d.textlength(topics[0], font=font) + 40 * s, bottom), radius=23 * s, fill=c["pill"])
        d.text((margin + 20 * s, bottom - 23 * s), topics[0], font=font, fill=c["detail"], anchor="lm")
    out = io.BytesIO()
    img.resize(SIZE, Image.LANCZOS).save(out, "JPEG", quality=90)
    return out.getvalue()
