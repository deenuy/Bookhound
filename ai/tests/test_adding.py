"""Folders, EPUB files and model setup: what a new user meets first."""
import shutil
import zipfile
from pathlib import Path

import pytest

from bookhound import db
from bookhound.ingestion import epub, folders, ingest
from bookhound.llm import models
from bookhound.config import settings
from bookhound.retrieval.search import Scope, search_passages

BOOK = "Books/field-guide.epub"


def test_epub_metadata_contents_and_type(library):
    d = db.one("SELECT * FROM documents WHERE file_ext='.epub'")
    assert (d["title"], d["doc_type"], d["authors"], d["year"], d["publisher"]) == ("A Field Guide to Agent Failures", "book", ["Morgan Sample"], 2026, "Sample Press")
    assert [o["title"] for o in d["outline"]] == ["Reading a trace", "Choosing a sample", "Closing the loop"]
    assert d["page_count"] > 3 and ingest.cover_path(d["id"]).stat().st_size > 5000


def test_emphasis_does_not_break_sentences(library):
    p = search_passages("ordered record of one run", Scope("me"))[0]
    assert "A trace is the ordered record of one run." in " ".join(p.text.split())


def test_epub_markup_stays_out_of_the_text(library):
    row = db.one("SELECT count(*) AS n, bool_or(p.text ~ 'xml version|<!--|DOCTYPE') AS leaked FROM pages p JOIN documents d ON d.id=p.document_id WHERE d.file_ext='.epub'")
    assert row["n"] > 0 and not row["leaked"]


def test_epub_html_is_safe_and_linked(library):
    path = library / BOOK
    one = epub.render(path, 1, 7)
    assert "/api/epub/7/image?name=OEBPS/images/trace.png" in one["html"] and "<em>trace</em>" in one["html"]
    two = epub.render(path, one["last"] + 1, 7)
    assert 'href="/read/7?page=1"' in two["html"] and "https://example.com/sampling" in two["html"]
    assert len(two["starts"]) == two["last"] - two["first"] + 1 > 1
    last = epub.render(path, two["last"] + 1, 7)
    assert "script" not in last["html"] and "never runs" not in last["html"]
    assert epub.render(path, 999, 7) is None


def test_only_images_leave_an_epub(library):
    assert epub.image(library / BOOK, "OEBPS/images/trace.png")[1] == "image/png"
    assert epub.image(library / BOOK, "OEBPS/book.opf") is None
    assert epub.image(library / BOOK, "../../etc/passwd.png") is None


def test_protected_epub_is_explained(library, tmp_path):
    p = tmp_path / "locked.epub"
    shutil.copy(library / BOOK, p)
    with zipfile.ZipFile(p, "a") as z:
        z.writestr("META-INF/encryption.xml", '<EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>')
    with pytest.raises(ValueError, match="DRM"):
        epub.load(p)


@pytest.fixture
def shelf(library, tmp_path):
    (tmp_path / "Shelf" / "Papers").mkdir(parents=True)
    (tmp_path / "Shelf" / "Papers" / "a.md").write_text("# Marmalade indexing\n\nMarmalade indexing is a joke term used only inside this test file and nowhere else at all.")
    (tmp_path / "Shelf" / "b.txt").write_text("A loose file about quince paste and nothing else, long enough to be kept as one passage.")
    yield tmp_path / "Shelf"
    folders.remove_folder(str((tmp_path / "Shelf").resolve()))


def test_added_folder_is_scanned_processed_and_removed(shelf):
    folders.add_folder(str(shelf))
    assert folders.scan_due_folder()
    ingest.process_documents()
    f = db.one("SELECT * FROM folders WHERE path=%s", (str(shelf),))
    assert (f["status"], f["files"]) == ("watching", 2)
    assert db.one("SELECT collection FROM documents WHERE title='Marmalade indexing'")["collection"] == "Shelf / Papers"
    assert not folders.scan_due_folder()  # not due again yet
    assert folders.remove_folder(str(shelf)) == 2 and (shelf / "b.txt").exists()


def test_removing_a_folder_keeps_documents_another_folder_still_covers(shelf):
    folders.add_folder(str(shelf))
    folders.add_folder(str(shelf / "Papers"))
    while folders.scan_due_folder():
        pass
    assert folders.remove_folder(str(shelf)) == 1
    folders.remove_folder(str(shelf / "Papers"))


@pytest.mark.parametrize("path", ["/", str(Path.home()), "relative/path", "/no/such/folder"])
def test_unsuitable_folders_are_refused(library, path):
    with pytest.raises(folders.FolderError):
        folders.add_folder(path)


def test_unplugged_drive_keeps_its_documents(shelf):
    folders.add_folder(str(shelf))
    folders.scan_due_folder()
    shutil.move(shelf, shelf.with_name("away"))
    db.rows("UPDATE folders SET scanned_at=NULL WHERE path=%s", (str(shelf),))
    folders.scan_due_folder()
    assert db.one("SELECT status FROM folders WHERE path=%s", (str(shelf),))["status"] == "missing"
    assert db.one("SELECT count(*) AS n FROM documents WHERE starts_with(path, %s)", (str(shelf),))["n"] == 2


def test_browse_stays_inside_home(library):
    assert folders.browse("/etc")["path"] == str(Path.home().resolve())


def test_worker_waits_for_models_instead_of_failing(shelf, monkeypatch):
    folders.add_folder(str(shelf))
    monkeypatch.setattr(models, "status", lambda: {"ready": False})
    monkeypatch.setattr(folders.time, "sleep", lambda s: None)
    turns = iter([False] * 5 + [True])
    folders.watch(stop=lambda: next(turns))
    assert folders.progress("me")["worker"] == "waiting for models"
    assert db.one("SELECT max(attempts) AS n FROM documents WHERE starts_with(path, %s)", (str(shelf),))["n"] == 0


def test_private_titles_stay_out_of_progress(library):
    shown = str(folders.progress("stranger")["recent"]) + str(folders.progress("stranger")["problems"])
    assert "Engagement" not in shown


def test_models_status_when_nothing_is_running(library, monkeypatch):
    for k, v in {"model_provider": "openai_compatible", "model_base_url": "http://127.0.0.1:9/v1"}.items():
        monkeypatch.setattr(settings(), k, v)
    s = models.status()
    assert (s["ready"], s["server"]) == (False, False) and {m["name"] for m in s["models"]} >= {settings().embed_model, settings().chat_model}


def test_an_unpacked_epub_is_one_book(library, tmp_path):
    book = tmp_path / "Shelf" / "unpacked.epub"
    with zipfile.ZipFile(library / BOOK) as z:
        z.extractall(book)
    (book / "OEBPS" / "extra.html").write_text("<p>A loose page that is not a document</p>")
    (book / "outside.png").symlink_to("/etc/hosts")
    assert ingest.add_documents(tmp_path)["added"] == 1
    assert ingest.add_documents(tmp_path)["unchanged"] == 1
    ingest.process_documents()
    d = db.one("SELECT * FROM documents WHERE path=%s", (str(book),))
    assert (d["stage"], d["title"], d["authors"]) == ("ready", "A Field Guide to Agent Failures", ["Morgan Sample"])
    assert epub.render(book, 1, 7)["html"] == epub.render(library / BOOK, 1, 7)["html"]
    assert epub.image(book, "OEBPS/images/trace.png") and epub.image(book, "outside.png") is None
    db.rows("DELETE FROM documents WHERE id=%s", (d["id"],))


def test_a_folder_that_only_looks_like_an_epub_is_walked(library, tmp_path):
    (tmp_path / "notes.epub").mkdir()
    (tmp_path / "notes.epub" / "one.md").write_text("# One\n\nA note in a folder with an odd name.")
    assert ingest.add_documents(tmp_path)["added"] == 1
    db.rows("DELETE FROM documents WHERE starts_with(path, %s)", (str(tmp_path),))


def test_background_work_gives_way_to_questions(library, tmp_path):
    (tmp_path / "late.md").write_text("# Arrived late\n\n" + "Some words about waiting for a turn. " * 30)
    ingest.add_documents(tmp_path)
    db.rows("INSERT INTO model_calls (purpose, model, latency_ms) VALUES ('write','test',1)")
    def stage(): return db.one("SELECT stage, attempts, lease_until FROM documents WHERE starts_with(path, %s)", (str(tmp_path),))
    try:
        assert ingest.process_documents(background=True) == 0 and stage()["stage"] == "added"
        ingest.run_stage("identify", ingest.claim("identify"))
        # A question that arrives in the middle of a book costs it no attempt.
        doc = ingest.claim("extract")
        ingest.run_stage("extract", doc)
        doc = ingest.claim("embed") | {"background": True}
        ingest.run_stage("embed", doc)
        assert stage() == {"stage": "extracted", "attempts": 0, "lease_until": None}
    finally:
        db.rows("DELETE FROM model_calls WHERE model='test'")
    ingest.process_documents(background=True)
    assert stage()["stage"] == "ready"
    db.rows("DELETE FROM documents WHERE starts_with(path, %s)", (str(tmp_path),))


def _book(path, buyer="", more=0):
    text = "".join(f"Page {i} says that the {w} keeper wrote down the weather, the tide and the {w} boats.\n\n" for i in range(60) for w in ("old", "young"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# The Harbour Handbook\n\n" + buyer + "\n\n" + text + "One more chapter about lamps and ropes. " * more)


@pytest.mark.parametrize("backwards", [False, True])
def test_extra_copies_are_set_aside_and_other_versions_stay(library, tmp_path, monkeypatch, backwards):
    """The first copy that is found stays. The order of folders differs between file systems, so both directions are tried."""
    from bookhound.config import settings

    def walk(root, real=ingest.os.walk):
        for folder, dirs, files in real(root):
            dirs.sort(reverse=backwards)
            yield folder, dirs, files
    monkeypatch.setattr(ingest.os, "walk", walk)
    aside = tmp_path / "duplicate"
    monkeypatch.setattr(settings(), "duplicates_dir", str(aside))
    _book(tmp_path / "A" / "book.md")
    _book(tmp_path / "B" / "book.md")                        # the same bytes
    _book(tmp_path / "C" / "again.md", buyer="Sold to Sam")  # the same edition, bought twice
    _book(tmp_path / "D" / "longer.md", more=3000)           # another version
    counts = ingest.add_documents(tmp_path)
    assert (counts["added"], counts["set_aside"]) == (3, 1)
    ingest.process_documents()
    left = {r["path"] for r in db.rows("SELECT path FROM documents WHERE starts_with(path, %s)", (str(tmp_path),))}
    assert len(left) == 2 and str(tmp_path / "D" / "longer.md") in left
    moved = sorted(p.relative_to(aside).as_posix() for p in aside.rglob("*.md"))
    assert len(moved) == 2 and moved == (["A/book.md", "B/book.md"] if backwards else ["B/book.md", "C/again.md"]) and len((aside / "moved.csv").read_text().splitlines()) == 3
    assert len(list(tmp_path.rglob("*.md"))) == 4                                  # nothing was deleted
    assert ingest.add_documents(tmp_path)["added"] == 0                            # and the folder is not read again
    db.rows("DELETE FROM documents WHERE starts_with(path, %s)", (str(tmp_path),))


def test_no_file_moves_unless_the_owner_asked_or_when_it_has_notes(library, tmp_path, monkeypatch):
    from bookhound.config import settings
    _book(tmp_path / "in" / "book.md")
    _book(tmp_path / "in" / "copy.md")
    assert ingest.add_documents(tmp_path)["set_aside"] == 0 and len(list(tmp_path.rglob("*.md"))) == 2
    elsewhere = tmp_path / "other" / "duplicate"
    monkeypatch.setattr(settings(), "duplicates_dir", str(elsewhere))
    assert ingest.add_documents(tmp_path)["set_aside"] == 0  # not next to the duplicates folder
    monkeypatch.setattr(settings(), "duplicates_dir", str(tmp_path / "duplicate"))
    ingest.process_documents()
    _book(tmp_path / "in" / "again.md", buyer="Sold to Sam")
    ingest.add_documents(tmp_path)
    d = db.one("SELECT id FROM documents WHERE path=%s", (str(tmp_path / "in" / "again.md"),))
    db.rows("INSERT INTO events (user_id, document_id, kind) VALUES ('me', %s, 'open')", (d["id"],))
    ingest.process_documents()
    assert (tmp_path / "in" / "again.md").exists()
    db.rows("DELETE FROM documents WHERE starts_with(path, %s)", (str(tmp_path),))
