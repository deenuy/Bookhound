"""Text recognition for scans. Uses the best engine that is installed.

docling    keeps tables and layout, needs the `ocr` extra and about 2 GB
ocrmac     Apple's own text recognition, installed by default on a Mac
tesseract  used when the command is on the PATH
"""
import importlib.util
import io
import shutil
import subprocess
from collections.abc import Callable, Iterable
from pathlib import Path

import pypdfium2 as pdfium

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


def _docling(path: Path, pages: Iterable[int]) -> list[str]:
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    pages = list(pages)
    converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=PdfPipelineOptions(do_ocr=True))})
    doc = converter.convert(path, page_range=(pages[0] + 1, pages[-1] + 1)).document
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
