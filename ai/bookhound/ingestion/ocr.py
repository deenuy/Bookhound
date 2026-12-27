"""Text recognition for scans. Uses the best engine that is installed.

docling    keeps tables and layout, needs the `ocr` extra and about 2 GB
ocrmac     Apple's own text recognition, installed by default on a Mac
tesseract  used when the command is on the PATH

A vision model (OCR_MODEL) can read the page as well. It is better at tables and formulas, but it can drop or invent
sentences without saying so. Its text is used only where the engine above saw nearly the same words.
"""
import importlib.util
import io
import logging
import re
import shutil
import subprocess
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from functools import lru_cache
from pathlib import Path

import openai
import pypdfium2 as pdfium

from ..config import settings
from ..llm import models

log = logging.getLogger("bookhound")

SCALE = 2.5  # about 180 dpi


def _images(path: Path, pages: Iterable[int]):
    pdf = pdfium.PdfDocument(path)
    try:
        for i in pages:
            page = pdf[i]
            yield page.render(scale=SCALE).to_pil().convert("RGB")
            page.close()
    finally:
        pdf.close()


@lru_cache
def _converter():
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=PdfPipelineOptions(do_ocr=True))})


def _docling(path: Path, pages: Iterable[int]) -> list[str]:
    pages = list(pages)
    doc = _converter().convert(path, page_range=(pages[0] + 1, pages[-1] + 1)).document
    return [doc.export_to_markdown(page_no=i + 1) for i in pages]


def _ocrmac(path: Path, pages: Iterable[int]) -> list[str]:
    from ocrmac import ocrmac
    return ["\n".join(line[0] for line in ocrmac.OCR(img, recognition_level="accurate").recognize()) for img in _images(path, pages)]


def _tesseract(path: Path, pages: Iterable[int]) -> list[str]:
    out = []
    for img in _images(path, pages):
        buf = io.BytesIO()
        img.save(buf, "PNG")
        r = subprocess.run(["tesseract", "-", "-", "--dpi", "180"], input=buf.getvalue(), capture_output=True, timeout=180, check=True)
        out.append(r.stdout.decode("utf-8", "replace"))
    return out


def engine() -> tuple[str, Callable[[Path, Iterable[int]], list[str]]]:
    if importlib.util.find_spec("docling"):
        return "docling", _docling
    if importlib.util.find_spec("ocrmac"):
        return "ocrmac", _ocrmac
    if shutil.which("tesseract"):
        return "tesseract", _tesseract
    raise RuntimeError("This file is a scan and needs text recognition. Install Tesseract, or on a Mac use the standard install, then try again")


def available() -> bool:
    try:
        return bool(engine())
    except RuntimeError:
        return False


def agree(a: str, b: str, least: float = 0.8) -> bool:
    """Whether two readings hold nearly the same words. Words missing from either one count against it."""
    x, y = (Counter(re.findall(r"\w{3,}", t.lower())) for t in (a, b))
    return (x & y).total() >= least * max(x.total(), y.total())


def _look(path: Path, page: int) -> str | None:
    """The vision model's reading, or None when the model could not give one."""
    buf = io.BytesIO()
    next(_images(path, [page])).save(buf, "JPEG", quality=88)
    try:
        return models.read_page(buf.getvalue())
    except openai.OpenAIError as e:  # the classical reading is good enough to go on with
        log.warning("%s could not read page %s of %s: %s", settings().ocr_model, page + 1, path.name, e)
        return None


def can_look() -> bool:
    """Whether a vision model is set up to read scans."""
    return bool(settings().ocr_model) and not models.is_offline()


def read(path: Path, pages: Iterable[int], vision: bool = False) -> Iterator[tuple[int, str, str]]:
    """Page index, text and the name of the reader. One page at a time, so each can be saved before the next is started."""
    name, classical = engine()
    vision = vision and can_look()
    for i in pages:
        text = classical(path, [i])[0]
        seen = _look(path, i) if vision else None
        if seen and agree(seen, text):
            yield i, seen, f"vision:{settings().ocr_model}"
        else:
            yield i, text, name
