"""The Ingestion page: the picture of the graph, the history of the books and the numbers."""
import pytest

from bookhound import db
from bookhound.ingestion import ingest, pipeline


@pytest.fixture
def shelf():
    """Five documents in an open collection, and one in a collection of someone else."""
    db.rows("INSERT INTO collections (name, members) VALUES ('pipe-open', '{}'), ('pipe-hers', '{ann}')")
    add = lambda title, stage, collection="pipe-open", more="": db.one(  # noqa: E731
        f"INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, doc_type, stage {', ' + more.split('=')[0] if more else ''}) "
        f"VALUES (%s,%s,%s,'.pdf',1000,0,%s,'book',%s {', ' + more.split('=', 1)[1] if more else ''}) RETURNING id", (f"pipe {title}", f"/none/{title}", collection, title, stage))["id"]
    ids = {"ready": add("Pipe 100% ready", "ready"), "gaps": add("Pipe with gaps", "ready", more="faults='{no passage}'"), "waits": add("Pipe that waits", "identified"),
           "works": add("Pipe in work", "extracted", more="lease_until=now() + interval '5 minutes'"), "hers": add("Pipe of Ann", "ready", "pipe-hers"), "silent": add("Pipe without text", "ready")}
    db.rows("INSERT INTO chunks (document_id, page_no, seq, text, tokens, embedding) VALUES (%s,1,0,'a',1,%s::halfvec), (%s,1,1,'b',1,NULL)", (ids["ready"], str([1.0] * 1024), ids["ready"]))
    yield ids
    db.rows("DELETE FROM documents WHERE collection LIKE 'pipe-%%'")
    db.rows("DELETE FROM collections WHERE name LIKE 'pipe-%%'")
    db.rows("DELETE FROM app_state WHERE key='step'")


def test_the_picture_is_the_graph_that_runs():
    found = {g["name"]: g for g in pipeline.graphs()}
    assert set(found) == {"ingestion", "identification"} and found["ingestion"]["file"] == "ai/bookhound/ingestion/ingest.py"
    edges = {(e["from"], e["to"]): e["conditional"] for e in found["ingestion"]["edges"]}
    assert edges["__start__", "read_all_pages"] and edges["read_all_pages", "split_passages"] is False and edges["embed_passages", "embed_passages"]
    assert {n for n in found["ingestion"]["nodes"] if not n.startswith("__")} == {n for n in ingest.GRAPH.nodes if not n.startswith("__")}


def test_history_says_what_became_of_each_book(shelf):
    r = pipeline.books("bob", q="pipe")
    by = {b["id"]: b for b in r["books"]}
    assert shelf["hers"] not in by and shelf["hers"] in {b["id"] for b in pipeline.books("ann", q="pipe")["books"]}
    assert r["books"][0]["id"] == shelf["works"] and by[shelf["works"]]["working"]  # what is in work comes first
    assert (by[shelf["ready"]]["passages"], by[shelf["ready"]]["vectors"], by[shelf["ready"]]["cover"]) == (2, 1, "none")
    assert "no passage" not in by[shelf["silent"]]["faults"] and [b["id"] for b in pipeline.books("bob", "incomplete", "pipe")["books"]] == [shelf["silent"], shelf["gaps"]]  # ready with no text is a gap, checked or not
    assert by[shelf["ready"]]["missing"] == list(pipeline.METADATA)
    assert r["counts"] == {"all": 5, "working": 1, "waiting": 1, "ready": 3, "incomplete": 2, "failed": 0}
    assert [b["id"] for b in pipeline.books("bob", "waiting", "pipe")["books"]] == [shelf["waits"]]
    assert [b["id"] for b in pipeline.books("bob", q="100% ready")["books"]] == [shelf["ready"]] and not pipeline.books("bob", q="Pipe _ gaps")["books"]
    assert pipeline.books("bob", "'; DROP TABLE x", "pipe")["counts"]["all"] == 5 and pipeline.books("bob", q="pipe", offset=5)["books"] == []


def test_the_step_shows_only_while_its_book_is_in_work(shelf):
    show = lambda id: (db.rows("INSERT INTO app_state VALUES ('step', jsonb_build_object('document', %s::int, 'name', 'embed_passages')) ON CONFLICT (key) DO UPDATE SET value=excluded.value", (id,)),  # noqa: E731
                       pipeline.books("bob", q="pipe")["step"])[1]
    assert show(shelf["works"])["name"] == "embed_passages" and show(shelf["ready"]) is None and show(shelf["hers"]) is None


def test_a_cover_is_told_apart(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline.settings(), "data_dir", tmp_path)
    (tmp_path / "covers").mkdir()
    (tmp_path / "front").mkdir()
    assert pipeline.cover(7) == "none"
    (tmp_path / "covers" / "7.jpg").write_bytes(b"same")
    assert pipeline.cover(7) == "drawn"
    (tmp_path / "front" / "7-1.jpg").write_bytes(b"same")
    assert pipeline.cover(7) == "own"
    (tmp_path / "front" / "7-1.jpg").write_bytes(b"else")
    assert pipeline.cover(7) == "drawn"


def test_numbers_count_what_the_reader_may_open(shelf):
    db.rows("UPDATE documents SET page_count=7 WHERE id=%s", (shelf["hers"],))
    bob, ann = pipeline.stats("bob", True), pipeline.stats("ann", False)
    assert ann["types"]["book"] == bob["types"]["book"] + 1 and ann["pages"] == bob["pages"] + 7 and "storage" not in ann
    assert bob["storage"]["files"] >= 6000 and bob["storage"]["database"] > bob["storage"]["vectors"] > 0


def test_a_book_keeps_the_day_on_which_it_could_first_be_asked(shelf):
    day = lambda: db.one("SELECT ready_at FROM documents WHERE id=%s", (shelf["ready"],))["ready_at"]  # noqa: E731
    first = day()
    db.rows("UPDATE documents SET stage='added' WHERE id=%s", (shelf["ready"],))
    db.rows("UPDATE documents SET stage='ready', updated_at=now() + interval '1 day' WHERE id=%s", (shelf["ready"],))
    assert first and day() == first
