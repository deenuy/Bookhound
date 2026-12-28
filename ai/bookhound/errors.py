"""Errors with stable codes. The reader sees the message for the code. The cause and the traceback go to the log only.

A new failure gets a code here, and a row in CODES. Codes are part of what the Add page and the logs show,
so do not rename one. `classify` turns any exception into a code, and `retry_later` lists the codes that are
the fault of a model or the database, so a document is not failed for them.
"""
import httpx
import openai
import psycopg
import pypdfium2
from psycopg_pool import PoolTimeout

# code: (HTTP status, message for the reader)
CODES = {
    "MODEL_UNAVAILABLE": (503, "The model service is not reachable. Check that Ollama is running, then try again."),
    "MODEL_TIMEOUT": (504, "The model took too long to answer. Try again, or ask a shorter question."),
    "BUDGET_REACHED": (402, "This month's AI budget is spent, so no more paid model calls are made. The owner can change it on the AI usage page."),
    "DATABASE_UNAVAILABLE": (503, "The database is not reachable. It will be tried again."),
    "FILE_DAMAGED": (422, "This file could not be opened. It may be damaged."),
    "FILE_UNREADABLE": (422, "Bookhound can not read this file. Check that its folder is still there and allowed."),
    "EPUB_DAMAGED": (422, "This EPUB is damaged. Its contents file is missing or can not be read."),
    "NO_TEXT": (422, "No text found in this file"),
    "OCR_UNAVAILABLE": (422, "This file is a scan and needs text recognition. Install Tesseract, or on a Mac use the standard install, then try again"),
    "READER_STOPPED": (422, "Reading this file stopped the worker every time it was tried. It was left out so that the other books can go on."),
    "DRM": (422, "This EPUB is protected by DRM and can not be read"),
    "INTERNAL": (500, "Something went wrong. Quote the reference when you ask for help."),
}
# A failure that is not the document's fault: the document is tried again later and the attempt is not counted.
# A model that runs out of time is counted, because one very long page can cause it every time.
RETRY_LATER = {"MODEL_UNAVAILABLE", "DATABASE_UNAVAILABLE", "BUDGET_REACHED"}


class AppError(ValueError):
    """Carries a code. `str(e)` is the reader's message, and `cause` is what went wrong, for the log.
    A ValueError, as FolderError is, so that code which catches ValueError keeps working."""

    def __init__(self, code: str = "INTERNAL", message: str | None = None, cause: BaseException | None = None):
        self.code = code if code in CODES else "INTERNAL"
        self.status = CODES[self.code][0]
        super().__init__(message or CODES[self.code][1])
        self.__cause__ = cause


def _connection_lost(e: psycopg.OperationalError) -> bool:
    """psycopg also uses OperationalError when Postgres refuses the data, such as a text too long to index. That is the document's fault."""
    return e.sqlstate is None or e.sqlstate.startswith(("08", "57P", "533"))


def classify(e: BaseException) -> AppError:
    """The code for any exception. Anything not recognised is INTERNAL, and is logged with its traceback."""
    if isinstance(e, AppError):
        return e
    if isinstance(e, openai.APITimeoutError | httpx.TimeoutException):
        return AppError("MODEL_TIMEOUT", cause=e)
    if isinstance(e, openai.APIConnectionError | httpx.ConnectError | httpx.RemoteProtocolError):
        return AppError("MODEL_UNAVAILABLE", cause=e)
    if isinstance(e, PoolTimeout) or (isinstance(e, psycopg.OperationalError) and _connection_lost(e)):
        return AppError("DATABASE_UNAVAILABLE", cause=e)
    if isinstance(e, pypdfium2.PdfiumError):
        return AppError("FILE_DAMAGED", cause=e)
    if isinstance(e, OSError):
        return AppError("FILE_UNREADABLE", cause=e)
    return AppError("INTERNAL", cause=e)
