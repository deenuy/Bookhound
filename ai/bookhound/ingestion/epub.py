"""EPUB files: reading order, contents, metadata, cover, text for the index and safe HTML for the reader.

One EPUB section can be very long, so its text is cut into pages of about 3,000 characters. The same page numbers
are used for search, citations and the reader.

A Mac can show an EPUB as a file when it is really a folder. Such a folder is read as the one book it is.
"""
import posixpath
import re
import warnings
import zipfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import nh3
from bs4 import BeautifulSoup, NavigableString, XMLParsedAsHTMLWarning

from .. import errors

# The lenient parser is deliberate. Real EPUB files are often not valid XML.
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

PAGE_CHARS = 3000
MAX_MEMBER = 60_000_000  # a small zip can unpack to something enormous
BLOCKS = ["p", "div", "section", "article", "li", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "tr", "figure", "figcaption", "dt", "dd", "table"]
IMAGES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp", ".svg": "image/svg+xml"}
FONT_SCRAMBLING = {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}
TAGS = {"p", "div", "span", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6", "a", "img", "br", "hr", "em", "strong", "b", "i", "u", "s", "sub", "sup",
        "small", "mark", "code", "pre", "kbd", "samp", "var", "blockquote", "cite", "q", "ul", "ol", "li", "dl", "dt", "dd", "table", "caption", "thead",
        "tbody", "tfoot", "tr", "th", "td", "figure", "figcaption", "aside", "abbr", "math", "mrow", "mi", "mo", "mn", "msup", "msub", "msubsup", "mfrac",
        "msqrt", "mroot", "mtext", "mover", "munder", "munderover", "mtable", "mtr", "mtd", "mstyle", "mspace"}
ATTRIBUTES = {"a": {"href"}, "img": {"src", "alt"}, "td": {"colspan", "rowspan"}, "th": {"colspan", "rowspan", "scope"}, "ol": {"start"}, "math": {"display"}}


@dataclass
class Epub:
    title: str = ""
    author: str = ""
    year: int | None = None
    publisher: str = ""
    isbn: str = ""
    sections: list[str] = field(default_factory=list)      # file names in reading order
    pages: list[tuple[int, str]] = field(default_factory=list)  # (section index, text)
    outline: list[dict] = field(default_factory=list)
    cover: str = ""

    def first_page(self, section: int) -> int | None:
        return next((n for n, (s, _) in enumerate(self.pages, 1) if s == section), None)


def block_text(soup: BeautifulSoup) -> str:
    """Text with paragraph breaks only where the document has them. Emphasis inside a sentence must not split it."""
    for t in soup(["script", "style", "nav", "head", "title"]):
        t.decompose()
    for br in soup("br"):
        br.replace_with("\n")
    for t in soup.find_all(BLOCKS):
        t.insert_before(NavigableString("\n\n"))
        t.insert_after(NavigableString("\n\n"))
    for s in soup.find_all(string=True):
        # Comments and the XML declaration are strings too. Copying them would turn them into visible text.
        if type(s) is NavigableString and s.strip() and not s.find_parent("pre"):
            s.replace_with(re.sub(r"\s+", " ", s))
    return re.sub(r"\n\s*\n+", "\n\n", soup.get_text()).strip()


def split_pages(text: str) -> list[str]:
    pages, buf = [], ""
    for para in text.split("\n\n"):
        if buf and len(buf) + len(para) > PAGE_CHARS:
            pages.append(buf)
            buf = ""
        buf = f"{buf}\n\n{para}".strip()
    return pages + [buf] if buf else pages


def is_unpacked(path: Path) -> bool:
    return path.suffix.lower() == ".epub" and path.is_dir() and (path / "META-INF/container.xml").is_file()


def files_in(folder: Path) -> list[Path]:
    """Links are left out, so nothing outside the folder can be reached through it."""
    return sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink() and not p.name.startswith("."))


def measure(path: Path) -> tuple[int, float]:
    """Size and time of the last change, for a file or an unpacked book."""
    stats = [p.stat() for p in files_in(path)] if path.is_dir() else [path.stat()]
    return sum(s.st_size for s in stats), max((s.st_mtime for s in stats), default=0.0)


class _Folder:
    """An unpacked book, with the few methods of ZipFile that are used here."""
    def __init__(self, path: Path):
        self.files = {p.relative_to(path).as_posix(): p for p in files_in(path)}

    def __enter__(self): return self
    def __exit__(self, *_): return None
    def namelist(self) -> list[str]: return list(self.files)
    def size(self, name: str) -> int: return self.files[name].stat().st_size
    def read(self, name: str) -> bytes: return self.files[name].read_bytes()


def _open(path: Path) -> "zipfile.ZipFile | _Folder":
    return _Folder(Path(path)) if Path(path).is_dir() else zipfile.ZipFile(path)


def _read(z: "zipfile.ZipFile | _Folder", name: str) -> bytes:
    try:
        return _read_part(z, name)
    except KeyError:  # a part the book points to is missing
        raise errors.AppError("EPUB_DAMAGED") from None


def _read_part(z: "zipfile.ZipFile | _Folder", name: str) -> bytes:
    if (z.size(name) if isinstance(z, _Folder) else z.getinfo(name).file_size) > MAX_MEMBER:
        raise errors.AppError("EPUB_DAMAGED", "This EPUB has a part that is too large to open.")
    return z.read(name)


def _join(base: str, href: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(base), unquote(urlsplit(href).path)))


def load(path: Path) -> Epub:
    return _load(str(path), measure(path)[1])


@lru_cache(maxsize=4)
def _load(path: str, _mtime: float) -> Epub:
    from .extract import clean
    try:
        z = _open(path)
    except zipfile.BadZipFile as e:  # not a zip at all
        raise errors.AppError("EPUB_DAMAGED", cause=e) from None
    with z:
        names = set(z.namelist())
        if "META-INF/encryption.xml" in names:
            methods = set(re.findall(rb'EncryptionMethod[^>]*Algorithm="([^"]+)"', _read(z, "META-INF/encryption.xml")))
            if {m.decode() for m in methods} - FONT_SCRAMBLING:
                raise errors.AppError("DRM")
        container = re.search(r"""full-path\s*=\s*["']([^"']+)""", _read(z, "META-INF/container.xml").decode("utf-8", "replace"))
        if not container:  # without this file there is no way to find the book's text
            raise errors.AppError("EPUB_DAMAGED")
        opf_name = container.group(1)
        opf = BeautifulSoup(_read(z, opf_name), "html.parser")
        for tag in opf.find_all(re.compile(r"^(?!dc:)\w+:")):  # some tools write `opf:item`, which is the same element
            tag.name = tag.name.split(":", 1)[1]
        def meta(tag): return clean(t.get_text(" ", strip=True)) if (t := opf.find("dc:" + tag)) else ""
        book = Epub(title=meta("title"), author="; ".join(clean(a.get_text(" ", strip=True)) for a in opf.find_all("dc:creator")), publisher=meta("publisher"))
        if m := re.match(r"\D{0,3}(1[5-9]\d\d|20\d\d)\b", meta("date")):  # a template explains the form with a year of its own
            book.year = int(m.group(1))
        for i in opf.find_all("dc:identifier"):
            if m := re.search(r"97[89][\d-]{10,14}", i.get_text()):
                book.isbn = m.group(0)
        items = {i.get("id"): i for i in opf.find_all("item") if i.get("href")}
        cover_id = (opf.find("meta", attrs={"name": "cover"}) or {}).get("content")
        cover = next((i for i in items.values() if "cover-image" in (i.get("properties") or "")), items.get(cover_id))
        if cover and Path(cover["href"]).suffix.lower() in IMAGES:
            book.cover = _join(opf_name, cover["href"])
        heads = {}
        for ref in opf.find_all("itemref"):
            item = items.get(ref.get("idref"))
            name = _join(opf_name, item["href"]) if item else ""
            if name not in names:
                continue
            soup = BeautifulSoup(_read(z, name), "html.parser")
            head = soup.find(["h1", "h2"])
            index = len(book.sections)
            book.sections.append(name)
            heads[index] = clean(head.get_text(" ", strip=True)) if head else ""
            book.pages += [(index, clean(p)) for p in split_pages(block_text(soup))]
        book.outline = _contents(z, opf, opf_name, items, book) or [
            {"level": 0, "title": h[:200], "page": p} for i, h in heads.items() if h and (p := book.first_page(i))]
    if not book.pages:
        raise errors.AppError("NO_TEXT")
    return book


def _contents(z, opf, opf_name: str, items: dict, book: Epub) -> list[dict]:
    """The publisher's own contents list: the EPUB 3 nav document, or the older NCX."""
    out = []
    def add(level, title, base, href):
        name = _join(base, href)
        if name in book.sections and title and (page := book.first_page(book.sections.index(name))):
            out.append({"level": level, "title": re.sub(r"\s+", " ", title)[:200], "page": page})
    nav = next((i for i in items.values() if "nav" in (i.get("properties") or "").split()), None)
    if nav and (name := _join(opf_name, nav["href"])) in z.namelist():
        soup = BeautifulSoup(_read(z, name), "html.parser")
        toc = soup.find("nav", attrs={"epub:type": "toc"}) or soup.find("nav")
        for a in toc.find_all("a", href=True) if toc else []:
            add(len(a.find_parents("ol")) - 1, a.get_text(" ", strip=True), name, a["href"])
    ncx = next((i for i in items.values() if i.get("media-type") == "application/x-dtbncx+xml"), None)
    if not out and ncx and (name := _join(opf_name, ncx["href"])) in z.namelist():
        for point in BeautifulSoup(_read(z, name), "html.parser").find_all("navpoint"):
            if point.find("content") and point.find("text"):
                add(len(point.find_parents("navpoint")), point.find("text").get_text(" ", strip=True), name, point.find("content").get("src", ""))
    # Several entries can point into one section, so page numbers may repeat. They must not go backwards.
    return sorted(out, key=lambda o: o["page"])


def cover_bytes(path: Path) -> bytes | None:
    book = load(path)
    if not book.cover or book.cover.endswith(".svg"):
        return None
    with _open(path) as z:
        return _read(z, book.cover) if book.cover in z.namelist() else None


def image(path: Path, name: str) -> tuple[bytes, str] | None:
    """Only images leave the archive. Scripts, styles and anything else stay inside it."""
    kind = IMAGES.get(Path(name).suffix.lower())
    with _open(path) as z:
        return (_read(z, name), kind) if kind and name in z.namelist() else None


def render(path: Path, page: int, doc_id: int) -> dict | None:
    """The whole section that contains a page, as sanitised HTML in the reader's own typography."""
    book = load(path)
    if not 1 <= page <= len(book.pages):
        return None
    index = book.pages[page - 1][0]
    name, numbers = book.sections[index], [n for n, (s, _) in enumerate(book.pages, 1) if s == index]
    with _open(path) as z:
        soup = BeautifulSoup(_read(z, name), "html.parser")
    body = soup.body or soup
    for svg in body("svg"):  # publishers often wrap the cover in an svg
        pic = svg.find("image")
        href = (pic.get("xlink:href") or pic.get("href")) if pic else None
        if href:
            svg.replace_with(soup.new_tag("img", src=href, alt=""))
    for img in body("img"):
        src = img.get("src") or ""
        img["src"] = f"/api/epub/{doc_id}/image?name={quote(_join(name, src))}" if src and not urlsplit(src).scheme else ""
    for a in body("a", href=True):
        if urlsplit(a["href"]).scheme in ("http", "https"):
            continue
        target = _join(name, a["href"]) if urlsplit(a["href"]).path else name
        to = book.first_page(book.sections.index(target)) if target in book.sections else None
        if to:
            a["href"] = f"/read/{doc_id}?page={to}"
        else:
            del a["href"]
    html = nh3.clean(body.decode_contents(), tags=TAGS, attributes=ATTRIBUTES, url_schemes={"http", "https"}, clean_content_tags={"script", "style", "title"})
    return {"html": html, "first": numbers[0], "last": numbers[-1], "starts": [" ".join(book.pages[n - 1][1].split()[:8]) for n in numbers]}
