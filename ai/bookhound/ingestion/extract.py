"""File in, pages out. The fast path reads the embedded text layer, the slow path (ocr.py) handles scans.

At 40,000 files the routing matters more than the parser. Running a layout model on every page would take
weeks on one machine, so it only runs where the text layer is missing or poor.

The first ten pages are read when a document is catalogued. They reach the title, copyright and contents pages of most
books. The rest is read later, and a page that needed text recognition is never read twice.
"""
import email
import email.policy
import io
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as raw
from bs4 import BeautifulSoup
from PIL import Image

from .. import errors
from . import epub, ocr


SUPPORTED = {".pdf", ".epub", ".txt", ".md", ".html", ".htm", ".eml"}
FRONT_PAGES = 10
LOOKED_AT = 3             # page images shown to a vision model
COPYRIGHT = re.compile(r"all rights reserved|library of congress|no part of this publication|\bisbn\b", re.I)
MIN_CHARS_PER_PAGE = 100  # below this, a page that is mostly a picture needs OCR


@dataclass
class Front:
    """What we know about a document from its first pages and its container."""
    page_count: int
    texts: list[str]
    images: list[bytes] = field(default_factory=list)
    outline: list[dict] = field(default_factory=list)
    meta_title: str = ""
    meta_author: str = ""
    headline: str = ""
    landscape: bool = False
    tail: str = ""
    year: int | None = None
    publisher: str = ""
    isbn: str = ""
    unread: set[int] = field(default_factory=set)  # pages, from 0, that are scans and could not be read yet
    reader: str = ""                               # what read the scanned pages, when there were any


def clean(text: str) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").replace("\ufffe", "").replace("\u00ad", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # rejoin hyphenated line ends
    return re.sub(r"[ \t]+", " ", text).strip()


def unscramble(text: str) -> str:
    """Some PDF files hold a name as UTF-8 and say it is something else, so that \u00ed arrives as two wrong characters. A soft hyphen is lost on the way as a zero."""
    if not re.search(r"[\u00c2\u00c3][\x00\u0080-\u00bf]", text):
        return text
    try:
        return text.replace("\x00", "\u00ad").encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def _page_text(pdf: pdfium.PdfDocument, i: int) -> str:
    page = pdf[i]
    tp = page.get_textpage()
    try:
        return clean(tp.get_text_bounded())
    finally:
        tp.close()
        page.close()


def _is_picture(pdf: pdfium.PdfDocument, i: int) -> bool:
    page = pdf[i]
    try:
        w, h = page.get_size()
        for o in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE], max_depth=3):
            left, bottom, right, top = o.get_bounds()
            if (right - left) * (top - bottom) > 0.5 * w * h:
                return True
        return False
    finally:
        page.close()


def _headline(pdf: pdfium.PdfDocument) -> str:
    """The largest run of type on page one. More reliable than PDF metadata, which is often a file name."""
    page = pdf[0]
    tp = page.get_textpage()
    try:
        n = min(tp.count_chars(), 3000)
        sizes = [round(raw.FPDFText_GetFontSize(tp.raw, i), 1) for i in range(n)]
        chars = [chr(raw.FPDFText_GetUnicode(tp.raw, i) or 32) for i in range(n)]
        by_size = Counter(s for s, c in zip(sizes, chars) if c.isalpha())
        for size in sorted(by_size, reverse=True):
            if by_size[size] >= 6:
                text = "".join(c if s == size or c.isspace() else "\x00" for s, c in zip(sizes, chars))
                text = max(text.split("\x00"), key=lambda t: sum(c.isalpha() for c in t))
                return re.sub(r"\s+", " ", text).strip()[:300]
        return ""
    finally:
        tp.close()
        page.close()


def _is_drawn(pdf: pdfium.PdfDocument, i: int) -> bool:
    page = pdf[i]
    try:
        return next(iter(page.get_objects(max_depth=1)), None) is not None
    finally:
        page.close()


def _scans(pdf: pdfium.PdfDocument, texts: list[str] | dict[int, str]) -> list[int]:
    """Little text alone is not a scan: slides are sparse too. A scan is a page-sized picture with little text.
    Some programs draw each letter as a shape. When most pages have no letter at all, every page with something on it is read like a scan."""
    pages = texts if isinstance(texts, dict) else dict(enumerate(texts))
    silent = {i for i, t in pages.items() if not t.strip()}
    drawn = silent if len(silent) > len(pages) / 2 else set()
    return [i for i, t in pages.items() if len(t) < MIN_CHARS_PER_PAGE and (_is_picture(pdf, i) or (i in drawn and _is_drawn(pdf, i)))]


def _best_reader(names: list[str]) -> str:
    """One name for the whole document. The vision model is named if it read any page, because opting out of AI must find it."""
    return next((n for n in names if n.startswith("vision:")), names[0] if names else "")


def pick_pages(texts: list[str], count: int) -> list[int]:
    """The pages worth looking at: the cover, the title page and the copyright page, which is rarely among the first three."""
    rights = next((i for i, t in enumerate(texts) if i > 1 and COPYRIGHT.search(t)), None)
    return sorted({*range(min(LOOKED_AT if rights is None else LOOKED_AT - 1, count)), *([] if rights is None else [rights])})


def read_front(path: Path, pages: int = FRONT_PAGES, ai: bool = False) -> Front:
    ext = path.suffix.lower()
    if ext == ".epub":
        book = epub.load(path)
        texts = [t for _, t in book.pages]
        return Front(len(texts), texts[:pages], _cover(epub.cover_bytes(path)), book.outline, book.title, book.author, tail=texts[-1],
                     year=book.year, publisher=book.publisher, isbn=book.isbn)
    if ext != ".pdf":
        all_pages, outline, title, author = _read_text_file(path)
        return Front(len(all_pages), all_pages[:pages], outline=outline, meta_title=title, meta_author=author, tail=all_pages[-1])
    pdf = pdfium.PdfDocument(path)
    try:
        n = len(pdf)
        texts = [_page_text(pdf, i) for i in range(min(pages, n))]
        scans, names = _scans(pdf, texts), []
        unread = set(scans)
        if scans and ocr.available():
            # A vision model takes many seconds a page, so it reads in phase 2, which gives way to questions.
            # Pages it should read stay marked as unread. A lone picture page, such as a cover, is not worth it.
            later = ai and ocr.can_look() and len(scans) > len(texts) / 2
            for i, text, name in ocr.read(path, scans):
                texts[i] = clean(text)
                if not later:
                    names.append(name)
                    unread.discard(i)
        images = []
        for i in pick_pages(texts, n):
            page = pdf[i]
            w, h = page.get_size()
            bitmap = page.render(scale=min(1000 / max(w, h), 3))
            buf = io.BytesIO()
            bitmap.to_pil().convert("RGB").save(buf, "JPEG", quality=82)
            images.append(buf.getvalue())
            bitmap.close()
            page.close()
        w, h = pdf.get_page_size(0)
        outline = []
        for b in pdf.get_toc(max_depth=3):
            dest = b.get_dest()
            if dest and dest.get_index() is not None:
                outline.append({"level": b.level, "title": clean(b.get_title())[:200], "page": dest.get_index() + 1})
        meta = pdf.get_metadata_dict(skip_empty=True)
        return Front(n, texts, images, outline,
                     clean(unscramble(meta.get("Title", ""))), clean(unscramble(meta.get("Author", ""))), _headline(pdf), w > h,
                     _page_text(pdf, n - 1), unread=unread, reader=_best_reader(names))
    finally:
        pdf.close()


def _cover(data: bytes | None) -> list[bytes]:
    if not data:
        return []
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
        img.thumbnail((1000, 1000))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=82)
        return [buf.getvalue()]
    except (OSError, Image.DecompressionBombError):  # a broken cover is replaced by a drawn one
        return []


def _read_text_file(path: Path) -> tuple[list[str], list[dict], str, str]:
    """Mail, web pages and plain files. Long text is cut into pages of about 3,000 characters."""
    sections: list[tuple[str, str]] = []
    title = author = ""
    if path.suffix.lower() == ".eml":
        msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
        title, author = str(msg["subject"] or "(no subject)"), str(msg["from"] or "")
        body = msg.get_body(("plain", "html"))
        text = body.get_content() if body else ""
        if body and body.get_content_type() == "text/html":
            text = epub.block_text(BeautifulSoup(text, "html.parser"))
        # People search mail by sender, recipient and attachment name, so those are part of the text.
        names = ", ".join(a.get_filename() or "unnamed" for a in msg.iter_attachments())
        head = "\n".join(f"{h}: {msg[h]}" for h in ("From", "To", "Cc", "Date", "Subject") if msg[h])
        sections = [("", f"{head}{chr(10) + 'Attachments: ' + names if names else ''}\n\n{text}")]
    elif path.suffix.lower() in (".html", ".htm"):
        soup = BeautifulSoup(path.read_bytes(), "html.parser")
        for t in soup(["footer"]):
            t.decompose()
        title = soup.title.get_text(strip=True) if soup.title else ""
        sections = [("", epub.block_text(soup))]
    else:
        text = path.read_text("utf-8", "replace")
        if m := re.search(r"^#\s+(.+)$", text, re.M):
            title = m.group(1).strip()
        sections = [("", text)]
    pages, outline = [], []
    for _, text in sections:
        if text := re.sub(r"\n\s*\n+", "\n\n", clean(text)):
            pages += epub.split_pages(text)
    if not pages:
        raise errors.AppError("NO_TEXT")
    return pages, outline, title, author


def read_text(path: Path, reader: str = "") -> tuple[list[str], list[int], str]:
    """The text that is in the file itself, the pages (from 0) that are pictures and have to be read, and the name of the extractor.
    `reader` is what read scanned pages of this document earlier."""
    if path.suffix.lower() == ".epub":
        return [t for _, t in epub.load(path).pages], [], "epub"
    if path.suffix.lower() != ".pdf":
        return _read_text_file(path)[0], [], "text"
    pdf = pdfium.PdfDocument(path)
    try:
        texts = [_page_text(pdf, i) for i in range(len(pdf))]
        scans = _scans(pdf, texts)
    finally:
        pdf.close()
    # With scans, the running lines go later, when every page has its text
    return texts if scans else _strip_running_lines(texts), scans, reader if reader.startswith("vision:") else "pdfium"


def read_scans(path: Path, texts: list[str], scans: list[int], ai: bool = False, kept: dict[int, str] | None = None, reader: str = "",
               save: Callable[[int, str, str], None] = lambda i, text, by: None) -> tuple[list[str], str]:
    """Reads the pages that are pictures, and returns every page and the name of the extractor.

    `kept` holds pages, from 0, that were stored earlier, and `reader` is what read them. A scanned page found there is
    not read again. `save` is called after each scanned page, so a long scan resumes where it stopped.
    """
    texts, kept = list(texts), kept or {}
    mostly = len(scans) > len(texts) / 2
    names = [reader] if reader else []
    todo = [i for i in scans if i not in kept]
    for i in set(scans) - set(todo):
        texts[i] = kept[i]
    if todo and (mostly or ocr.available()):  # a scan with nothing to read it fails here, and says what to install
        for i, text, name in ocr.read(path, todo, vision=ai and mostly):
            texts[i] = clean(text)
            names.append(name)
            save(i, texts[i], _best_reader(names))
    by = _best_reader(names)
    return _strip_running_lines(texts), by if mostly or by.startswith("vision:") else "pdfium"


def _strip_running_lines(texts: list[str]) -> list[str]:
    """Drops headers and footers: lines at a page edge that repeat across the document once the page number is ignored."""
    if len(texts) < 5:
        return texts
    def key(line): return re.sub(r"^\d+\s*|\s*\d+$", "#", line.strip().lower())  # only the page number may vary
    seen = Counter()
    for t in texts:
        lines = [x for x in t.split("\n") if x.strip()]
        seen.update({key(x) for x in lines[:2] + lines[-2:]})
    repeated = {k for k, c in seen.items() if c >= max(4, len(texts) * 0.3) and len(k) < 120}
    out = []
    for t in texts:
        lines = t.split("\n")
        edge = {i for i in range(len(lines)) if i < 2 or i >= len(lines) - 2}
        out.append("\n".join(x for i, x in enumerate(lines) if not (i in edge and key(x) in repeated)).strip())
    return out
