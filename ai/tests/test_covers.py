import io

from PIL import Image, ImageDraw

from bookhound import db
from bookhound.ingestion import covers, ingest


def page(fill: str, block: str | None = None) -> bytes:
    img = Image.new("RGB", (800, 1000), fill)
    if block:
        ImageDraw.Draw(img).rectangle((0, 500, 800, 1000), fill=block)
    out = io.BytesIO()
    img.save(out, "JPEG")
    return out.getvalue()


BOOK = {"title": "A Book", "doc_type": "book", "file_ext": ".pdf", "authors": ["Riley Example"], "year": 2026, "topics": ["Databases"]}


def test_a_designed_cover_is_kept_and_a_text_page_is_not():
    white, half, dark = page("white"), page("white", "#7A2E3A"), page("#101B35")
    assert covers.make(BOOK, dark) == (dark, "own") and covers.make(BOOK, half) == (half, "own")
    assert covers.make(BOOK, white)[0] != white and covers.make(BOOK, white)[1] == covers.make(BOOK, None)[1] == "drawn"


def test_a_paper_is_always_drawn_and_an_epub_cover_is_always_kept():
    dark, white = page("#101B35"), page("white")
    assert covers.make(BOOK | {"doc_type": "paper"}, dark)[1] == "drawn"
    assert covers.make(BOOK | {"file_ext": ".epub"}, white) == (white, "own")


def test_a_title_the_font_can_not_write_keeps_its_first_page():
    white = page("white")
    assert covers.make(BOOK | {"title": "\u6df1\u5c64\u5b66\u7fd2", "doc_type": "paper"}, white) == (white, "own")


def test_drawing_is_repeatable_and_takes_any_title():
    a = ("Reciprocal Rank Fusion: a short note", "paper", ["A", "B", "C"], 2009, ["Search and retrieval"])
    assert covers.draw(*a) == covers.draw(*a)
    for title in ("", "x" * 400, "word " * 120, ": ", "A: B: C"):
        assert Image.open(io.BytesIO(covers.draw(title, "other", [], None, []))).size == covers.SIZE


def test_text_on_covers_has_enough_contrast():
    def light(rgb):
        r, g, b = ((v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4) for v in (x / 255 for x in rgb))
        return .2126 * r + .7152 * g + .0722 * b
    for name in covers.FAMILIES:
        c = covers.colours(name)
        for text, on in (("label", "paper"), ("title", "paper"), ("detail", "paper"), ("detail", "pill"), ("title", "ring")):
            assert (light(c[on]) + .05) / (light(c[text]) + .05) >= 4.5, (name, text, on)


def test_every_topic_has_a_colour():
    from bookhound.config import TOPICS
    assert not [t for t in TOPICS if covers.family([t]) == "grey"]


def test_a_correction_shows_on_the_cover(library):
    d = db.one("SELECT id, title FROM documents WHERE doc_type='paper' LIMIT 1")
    before = ingest.cover_path(d["id"]).read_bytes()
    db.rows("UPDATE documents SET title='Another title' WHERE id=%s", (d["id"],))
    ingest.write_cover(d["id"])
    assert ingest.cover_path(d["id"]).read_bytes() != before
    db.rows("UPDATE documents SET title=%s WHERE id=%s", (d["title"], d["id"]))
    assert ingest.redraw_covers() > 10 and ingest.cover_path(d["id"]).read_bytes() == before
