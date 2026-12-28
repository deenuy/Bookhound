"""The Ingestion page: the picture of the graph, the history of the books and the numbers."""
import pytest

from bookhound import db
from bookhound.ingestion import ingest, pipeline


@pytest.fixture
def shelf():
    """Four documents in an open collection, and one in a collection of someone else."""
    db.rows("INSERT INTO collections (name, members) VALUES ('pipe-open', '{}'), ('pipe-hers', '{ann}')")
    add = lambda title, stage, collection="pipe-open", more="": db.one(  # noqa: E731
        f"INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title, doc_type, stage {', ' + more.split('=')[0] if more else ''}) "
        f"VALUES (%s,%s,%s,'.pdf',1000,0,%s,'book',%s {', ' + more.split('=', 1)[1] if more else ''}) RETURNING id", (f"pipe {title}", f"/none/{title}", collection, title, stage))["id"]
    ids = {"ready": add("Pipe 100% ready", "ready"), "gaps": add("Pipe with gaps", "ready", more="faults='{no passage}'"), "waits": add("Pipe that waits", "identified"),
           "works": add("Pipe in work", "extracted", more="lease_until=now() + interval '5 minutes'"), "hers": add("Pipe of Ann", "ready", "pipe-hers")}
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
    assert by[shelf["ready"]]["missing"] == list(pipeline.METADATA)
    assert r["counts"] == {"all": 4, "working": 1, "waiting": 1, "ready": 2, "incomplete": 1, "failed": 0}
    assert [b["id"] for b in pipeline.books("bob", "waiting", "pipe")["books"]] == [shelf["waits"]]
    assert [b["id"] for b in pipeline.books("bob", q="100% ready")["books"]] == [shelf["ready"]] and not pipeline.books("bob", q="Pipe _ gaps")["books"]
    assert pipeline.books("bob", "'; DROP TABLE x", "pipe")["counts"]["all"] == 4 and pipeline.books("bob", q="pipe", offset=4)["books"] == []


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
    before, ann = pipeline.stats("bob", True), pipeline.stats("ann", False)
    assert ann["types"]["book"] == before["types"]["book"] + 1 and ann["added"]["d7"] == before["added"]["d7"] + 1 and "storage" not in ann
    assert before["storage"]["files"] >= 5000 and before["storage"]["database"] > before["storage"]["vectors"] > 0 and sum(d["n"] for d in before["days"]) == before["added"]["d30"]
    # Read again later, a book keeps the day on which it could first be asked
    db.rows("UPDATE documents SET ready_at = now() - interval '10 days' WHERE id=%s", (shelf["ready"],))
    db.rows("UPDATE documents SET stage='added' WHERE id=%s", (shelf["ready"],))
    db.rows("UPDATE documents SET stage='ready', updated_at=now() WHERE id=%s", (shelf["ready"],))
    after = pipeline.stats("bob", False)["added"]
    assert (after["d7"], after["d14"]) == (before["added"]["d7"] - 1, before["added"]["d14"])
