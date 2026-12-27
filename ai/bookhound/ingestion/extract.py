"""File in, pages out. The fast path reads the embedded text layer, the slow path (ocr.py) handles scans.

At 40,000 files the routing matters more than the parser. Running a layout model on every page would take
weeks on one machine, so it only runs where the text layer is missing or poor.
"""
import email
import email.policy
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as raw
from bs4 import BeautifulSoup
from PIL import Image

from . import epub, ocr

SUPPORTED = {".pdf", ".epub", ".txt", ".md", ".html", ".htm", ".eml"}
MIN_CHARS_PER_PAGE = 100  # below this, a page that is mostly a picture needs OCR


@dataclass
class Front:
    """What we know about a document from its first three pages and its container."""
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


def clean(text: str) -> str:
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").replace("\ufffe", "").replace("\u00ad", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # rejoin hyphenated line ends
    return re.sub(r"[ \t]+", " ", text).strip()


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


def read_front(path: Path, pages: int = 3) -> Front:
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
        images = []
        for i in range(min(pages, n)):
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
        texts = [_page_text(pdf, i) for i in range(min(pages, n))]
        if sum(map(len, texts)) < MIN_CHARS_PER_PAGE and _is_picture(pdf, 0) and ocr.available():
            texts = [clean(t) for t in ocr.engine()[1](path, range(len(texts)))]
        return Front(n, texts, images, outline,
                     clean(meta.get("Title", "")), clean(meta.get("Author", "")), _headline(pdf), w > h,
                     _page_text(pdf, n - 1))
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
        raise ValueError("No text found in this file")
    return pages, outline, title, author


def read_pages(path: Path) -> tuple[list[str], str]:
    """All page texts plus the name of the extractor that produced them."""
    if path.suffix.lower() == ".epub":
        return [t for _, t in epub.load(path).pages], "epub"
    if path.suffix.lower() != ".pdf":
        return _read_text_file(path)[0], "text"
    pdf = pdfium.PdfDocument(path)
    try:
        texts = [_page_text(pdf, i) for i in range(len(pdf))]
        # Little text alone is not a scan: slides are sparse too. A scan is a page-sized picture with little text.
        scanned = [i for i, t in enumerate(texts) if len(t) < MIN_CHARS_PER_PAGE and _is_picture(pdf, i)]
    finally:
        pdf.close()
    if len(scanned) > len(texts) / 2:
        name, read = ocr.engine()
        return [clean(t) for t in read(path, range(len(texts)))], name
    return _strip_running_lines(texts), "pdfium"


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
