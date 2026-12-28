"""ISBN 10 and 13. A book is compared in both forms, so an ISBN 10 in the library matches the same book listed as ISBN 13."""
import re


def _digits(text: str) -> str:
    return re.sub(r"[\s-]", "", text).upper()


def _check13(s: str) -> bool:
    return sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(s)) % 10 == 0


def _check10(s: str) -> bool:
    return bool(re.fullmatch(r"\d{9}[\dX]", s)) and sum((10 if c == "X" else int(c)) * (10 - i) for i, c in enumerate(s)) % 11 == 0


def isbn13(text: str) -> str:
    """The 13-digit form when the check digit is right, otherwise an empty string."""
    s = _digits(text)
    if len(s) == 10 and _check10(s):
        core = "978" + s[:9]
        return core + str((10 - sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(core)) % 10) % 10)
    if len(s) == 13 and s.isdigit() and s[:3] in ("978", "979") and _check13(s):
        return s
    return ""


def isbn10(isbn: str) -> str:
    """The ISBN 10 of a 978 ISBN 13, or an empty string for a 979 one, which has none."""
    if not isbn.startswith("978"):
        return ""
    core = isbn[3:12]
    check = (11 - sum((10 - i) * int(c) for i, c in enumerate(core)) % 11) % 11
    return core + ("X" if check == 10 else str(check))


def forms(text: str) -> set[str]:
    """Both forms of one ISBN, for comparison. Empty when the text is not a valid ISBN."""
    s13 = isbn13(text)
    return {s13, isbn10(s13)} - {""} if s13 else set()


def find(text: str) -> list[str]:
    """Every valid ISBN in a piece of text, as ISBN 13. Used on web pages, where the words are data."""
    found = re.findall(r"(?<![\dX])(?:97[89][\d -]{10,16}\d|\d{9}[\dXx])(?![\dX])", text)
    return sorted({x for x in (isbn13(f) for f in found) if x})
