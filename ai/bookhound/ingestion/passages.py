"""From the text of a page to passages. Prose is packed by sentence. Code and tables keep their lines, because the layout is the meaning."""
import re
from collections.abc import Iterator

WORDS, OVERLAP = 260, 40   # about 350 and 55 tokens
READ_VERSION = 2           # raise it when books that were read before should be read again: a change to reading, OCR or splitting

_CONTENTS = re.compile(r"(\.\s?){6,}\d+")
_SENTENCE = re.compile(r"(?<=[.!?:])\s+|\n\s*\n")
_ROW = re.compile(r"^\s*\|.*\|\s*$")
_RULE = re.compile(r"^\s*\|[ :\-|]+\|\s*$")
_CODE = re.compile(r"""[{};]\s*$|^\s*[})\]]+[;,)]*\s*$|=>|->|[=!]==?\s|\w\(.*\)\s*[:;{]?\s*$|^\s*(//|/\*|\*/|@\w+|>>>|\$\s|\#include)|^\s*[\w.\[\]]+\s*[+\-*/]?=\s*\S
    |^\s*(def|class|import|from\s\S+\simport|return|elif|else:|try:|except|with\s.*:$|for\s.*:$|if\s.*:$|while\s.*:$|const|let|var|public|private|static|void|func|function|fn|package|SELECT|INSERT|CREATE|FROM|WHERE)\b""", re.X)


def _layout(lines: list[str]) -> list[str]:
    """`code`, `table` or an empty text for each line. One line that looks like code is a sentence about code, so it takes three."""
    kind = ["table" if _ROW.match(ln) else "" for ln in lines]
    if not any(_RULE.match(ln) for ln in lines):
        kind = [""] * len(lines)
    hits = [i for i, ln in enumerate(lines) if not kind[i] and ln.strip() and _CODE.search(ln)]
    run: list[int] = []
    for i in [*hits, len(lines) + 9]:
        if run and i - run[-1] > 2:  # one line between two lines of code belongs to the listing
            if len(run) >= 3:
                kind[run[0]:run[-1] + 1] = [kind[j] or "code" for j in range(run[0], run[-1] + 1)]
            run = []
        run.append(i)
    return kind


def _blocks(text: str) -> Iterator[tuple[str, list[str]]]:
    lines = text.split("\n")
    start, kind = 0, _layout(lines)
    for i in range(1, len(lines) + 1):
        if i == len(lines) or kind[i] != kind[start]:
            yield kind[start], lines[start:i]
            start = i


def split_page(text: str) -> list[str]:
    """Passages of about WORDS words. Neighbours share a few words of prose, or lines of code. A long table repeats its header."""
    if len(_CONTENTS.findall(text)) > 4:
        return []  # a contents page matches every query and answers none
    out: list[str] = []
    cur: list[tuple[str, str]] = []  # (what goes in front, words or a line)
    size = 0

    def flush(carry: list[tuple[str, str]]) -> None:
        nonlocal cur, size
        out.append("".join(gap + t for gap, t in cur).strip())
        cur, size = list(carry), sum(len(t.split()) for _, t in carry)

    for kind, lines in _blocks(text):
        if not kind:
            for sentence in _SENTENCE.split("\n".join(lines)):
                words = sentence.split()
                while len(words) > WORDS:  # a page without a single full stop
                    room = WORDS - size
                    cur.append((" ", " ".join(words[:room])))
                    words = words[room:]
                    flush([])
                if size + len(words) > WORDS:
                    flush([(" ", " ".join(" ".join(t for _, t in cur).split()[-OVERLAP:]))])
                if words:
                    cur.append((" ", " ".join(words)))
                    size += len(words)
            continue
        rule = next((i for i, ln in enumerate(lines) if _RULE.match(ln)), None) if kind == "table" else None
        header = [("\n", ln) for ln in lines[:rule + 1]] if rule is not None and rule < 4 else []
        for ln in lines:
            for at in range(0, max(len(ln.split()), 1), WORDS):  # one line can hold a whole minified file
                line = ln.rstrip() if len(ln.split()) <= WORDS else " ".join(ln.split()[at:at + WORDS])
                n = len(line.split())
                if size and size + n > WORDS:
                    tail = [t for t in cur[-4:] if t[0] == "\n"] if kind == "code" else header
                    flush(tail if sum(len(t.split()) for _, t in tail) + n <= WORDS else [])
                cur.append(("\n", line))
                size += n
        cur.append(("\n", ""))
    if cur and (size > 15 or not out):
        flush([])
    return [c for c in out if len(c) > 40]


def section_at(outline: list[dict], page: int) -> str:
    """The chapter and section that contain a page, for example `2 Ranking > 2.3 Fusion`."""
    trail: dict[int, str] = {}
    for o in outline:
        if o["page"] > page:
            break
        trail = {lv: t for lv, t in trail.items() if lv < o["level"]} | {o["level"]: o["title"]}
    return " > ".join(trail.values())


def without_heading(text: str, section: str) -> str:
    """The heading is stored as the section, so it is not repeated at the start of the passage."""
    title = section.split(" > ")[-1]
    return text[len(title):].lstrip() if title and text.lower().startswith(title.lower()) and len(text) > len(title) + 40 else text


_HEADING = re.compile(r"^((?:chapter|part|appendix)\s+(?:\d{1,2}|[A-Z]|[IVX]+)\b[.:]?.{0,80}|\d{1,2}(?:\.\d{1,2}){1,2}\.?\s+[A-Z][^.!?;|=]{2,80})$", re.I)


def headings(pages: list[str]) -> list[dict]:
    """A chapter list for a file that has none, from headings that carry a number. A line seen on many pages is a running header."""
    seen: dict[str, dict] = {}
    often: dict[str, int] = {}
    for n, text in enumerate(pages, 1):
        if len(_CONTENTS.findall(text)) > 4:
            continue
        for line in {ln.strip(): None for ln in text.split("\n")}:
            if (m := _HEADING.match(line)) and not re.search(r"\s\d+$|,$", line) and len(line.split()) <= 12:
                often[line] = often.get(line, 0) + 1
                number = re.match(r"\d+(?:\.\d+)*", line)
                seen.setdefault(line, {"level": number.group().count(".") + 1 if number else 1, "title": m.group(1), "page": n})
    found = [h for line, h in seen.items() if often[line] <= 3 or h["level"] == 1]
    return found if len(found) >= 3 else []
