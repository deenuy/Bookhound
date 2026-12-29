"""The Ingestion page: the picture of the graph, the history of the books and the numbers."""
import io

import pytest
from PIL import Image

from bookhound import db, evaluate, measures
from bookhound.agent import graph as answers
from bookhound.config import settings
from bookhound.ingestion import flow, identify, ingest, pipeline
from bookhound.ingestion.extract import Front
from bookhound.retrieval import search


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


def test_the_picture_is_the_graph_that_runs(monkeypatch):
    assert flow.check() == set()
    ids = {n["id"] for n in flow.picture()["nodes"]}
    assert all(a in ids and b in ids for a, b, *_ in flow.WAYS)
    assert all(len([w for w in flow.WAYS if w[0] == k]) >= 2 for k, n in flow.NODES.items() if n[0] == "choice")  # a decision has more than one way out
    without = [w for w in flow.WAYS if w[:2] != ("scanned", "split_passages")]
    monkeypatch.setattr(flow, "WAYS", without)
    assert flow.check() == {("read_text_layer", "split_passages")}  # a way that is not drawn is found
    monkeypatch.setattr(flow, "WAYS", [w for w in flow.WAYS if w[:2] != ("scanned", "split_passages")] + [("scanned", "split_passages", "", []), ("reflect", "verify", "", [])])
    assert flow.check() == {("reflect", "verify")}  # and so is one that is drawn and does not exist, in the graph of the answers too


def test_every_table_and_node_named_in_the_picture_exists():
    assert set(flow.USES) <= set(flow.NODES) and flow.BESIDE <= set(flow.NODES) and {tech for uses in flow.USES.values() for tech, _ in uses} <= set(flow.TECH)
    columns = {(r["t"], r["c"]) for r in db.rows("SELECT table_name AS t, column_name AS c FROM information_schema.columns WHERE table_schema='public'")}
    tables = {t for t, _ in columns}
    for tech, words in (use for uses in flow.USES.values() for use in uses if use[0] in ("postgres", "pgvector")):
        for name in words.split(", "):
            assert tuple(name.split(".")) in columns if "." in name else name in tables, name
    assert flow.in_graph() == {n for m in (ingest, identify, answers, search, evaluate) for n in m.GRAPH.get_graph().nodes if not n.startswith("__")} - {flow.INNER[0]}


@pytest.mark.parametrize("judge", ["", "another-model"])
def test_each_step_of_an_answer_shows_its_scores_and_what_is_off(judge, monkeypatch):
    monkeypatch.setattr(settings(), "judge_model", judge)
    monkeypatch.setattr(settings(), "model_provider", "openai_compatible")
    nodes = {n["id"]: n for n in flow.picture()["nodes"]}
    assert set(measures.STEPS) <= set(nodes) and {step for step, *_ in measures.SCORES.values()} <= {"", *measures.STEPS} and {when for _, when, _ in measures.SCORES.values()} == set(measures.WHEN)
    for name, (step, when, _) in measures.SCORES.items():
        assert not step or ("off" if when == "evaluator" and not judge else "langfuse", name) in nodes[step]["uses"]
    assert {k for k, n in nodes.items() if n["off"]} == (set() if judge else flow.EVALUATORS)


def test_the_ways_out_of_each_decision():
    assert ingest.after_text({"scans": [3]}) == "read_scanned_pages" and ingest.after_text({"scans": []}) == "split_passages"
    assert ingest.after_batch({"batch": ingest.EMBED_BATCH}) == "embed_passages" and ingest.after_batch({"batch": 0}) == "check_book"
    assert ingest.after_identity({"ai": False}) == "save_catalogue" and ingest.first_step({"stage": "embed", "ai": False}) == "check_book"


def test_history_says_what_became_of_each_book(shelf):
    r = pipeline.books("bob", q="pipe")
    by = {b["id"]: b for b in r["books"]}
    assert shelf["hers"] not in by and shelf["hers"] in {b["id"] for b in pipeline.books("ann", q="pipe")["books"]}
    assert r["books"][0]["id"] == shelf["works"] and by[shelf["works"]]["working"]  # what is in work comes first
    assert (by[shelf["ready"]]["passages"], by[shelf["ready"]]["vectors"], by[shelf["ready"]]["cover"]) == (2, 1, None)
    assert "no passage" not in by[shelf["silent"]]["faults"] and [b["id"] for b in pipeline.books("bob", "incomplete", "pipe")["books"]] == [shelf["silent"], shelf["gaps"]]  # ready with no text is a gap, checked or not
    assert by[shelf["ready"]]["missing"] == list(pipeline.METADATA)
    assert (by[shelf["ready"]]["authors"], by[shelf["ready"]]["year"]) == ([], None) and "collection" not in by[shelf["ready"]]
    assert r["counts"] == {"all": 5, "working": 1, "waiting": 1, "ready": 3, "incomplete": 2, "failed": 0}
    assert [b["id"] for b in pipeline.books("bob", "waiting", "pipe")["books"]] == [shelf["waits"]]
    assert [b["id"] for b in pipeline.books("bob", q="100% ready")["books"]] == [shelf["ready"]] and not pipeline.books("bob", q="Pipe _ gaps")["books"]
    assert pipeline.books("bob", "'; DROP TABLE x", "pipe")["counts"]["all"] == 5 and pipeline.books("bob", q="pipe", offset=5)["books"] == []


def test_the_last_processed_book_comes_first_and_waiting_ones_last(shelf):
    for name, hours in (("ready", 3), ("gaps", 1), ("silent", 2), ("waits", 0), ("works", 9)):
        db.rows("UPDATE documents SET updated_at=now() - %s * interval '1 hour' WHERE id=%s", (hours, shelf[name]))
    assert [b["id"] for b in pipeline.books("bob", q="pipe")["books"]] == [shelf[n] for n in ("works", "gaps", "silent", "ready", "waits")]


def test_the_step_shows_only_while_its_book_is_in_work(shelf):
    show = lambda id: (db.rows("INSERT INTO app_state VALUES ('step', jsonb_build_object('document', %s::int, 'name', 'embed_passages')) ON CONFLICT (key) DO UPDATE SET value=excluded.value", (id,)),  # noqa: E731
                       pipeline.books("bob", q="pipe")["step"])[1]
    assert show(shelf["works"])["name"] == "embed_passages" and show(shelf["ready"]) is None and show(shelf["hers"]) is None


@pytest.fixture
def disk(tmp_path, monkeypatch):
    """A data folder with nothing in it. put() writes a cover and, when given, the first page of a book."""
    monkeypatch.setattr(ingest.settings(), "data_dir", tmp_path)
    for name in ("covers", "front"):
        (tmp_path / name).mkdir()
    def put(id, cover=None, first_page=None):
        for path, data in ((f"covers/{id}.jpg", cover), (f"front/{id}-1.jpg", first_page)):
            if data:
                (tmp_path / path).write_bytes(data)
    return put


def picture(colour: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (600, 780), colour).save(out, "JPEG")
    return out.getvalue()


ROW = "SELECT cover_kind, catalogue_model, embed_model, extractor, updated_at, ready_at, announced, stage FROM documents WHERE id=%s"
row = lambda id: db.one(ROW, (id,))  # noqa: E731


def test_the_library_knows_what_made_each_book(library):
    """Every book that went through the pipeline says so, and the page reads it from the row."""
    done = db.rows("SELECT d.id, d.cover_kind, d.catalogue_model, d.embed_model, k.ai_enabled AS ai, d.type_source FROM documents d JOIN collections k ON k.name=d.collection WHERE d.stage='ready' AND d.type_source <> 'none'")
    assert len(done) > 10 and {d["cover_kind"] for d in done} == {"own", "drawn"}
    front = lambda id: ingest.settings().data_dir / "front" / f"{id}-1.jpg"  # noqa: E731
    for d in done:
        same = front(d["id"]).exists() and front(d["id"]).read_bytes() == ingest.cover_path(d["id"]).read_bytes()
        assert d["cover_kind"] == ("own" if same else "drawn") and d["catalogue_model"] == ""
        assert d["embed_model"] == ("offline-hash" if d["ai"] else None)


def test_the_kind_of_a_cover_follows_the_cover(shelf, disk):
    id = shelf["ready"]
    disk(id, first_page=picture("#101B35"))
    ingest.write_cover(id)
    assert row(id)["cover_kind"] == "own"
    db.rows("UPDATE documents SET doc_type='paper' WHERE id=%s", (id,))  # a correction, or a new design: the cover is made again
    ingest.write_cover(id)
    assert row(id)["cover_kind"] == "drawn"
    db.rows("UPDATE documents SET stage='failed' WHERE id=%s", (shelf["waits"],))
    ingest._cover_anyway(shelf["waits"])
    assert row(shelf["waits"])["cover_kind"] == "drawn"
    by = {b["id"]: b["cover"] for b in pipeline.books("bob", q="pipe")["books"]}
    assert (by[id], by[shelf["waits"]], by[shelf["gaps"]]) == ("drawn", "drawn", None)


def test_a_cover_that_can_not_be_saved_keeps_its_old_kind(shelf, disk, monkeypatch):
    id = shelf["ready"]
    disk(id, first_page=picture("#101B35"))
    ingest.write_cover(id)
    db.rows("UPDATE documents SET doc_type='paper' WHERE id=%s", (id,))
    monkeypatch.setattr("pathlib.Path.replace", lambda *a: (_ for _ in ()).throw(OSError("full")))
    with pytest.raises(OSError):
        ingest.write_cover(id)
    assert row(id)["cover_kind"] == "own"


def test_reading_again_with_another_model_replaces_its_name(shelf, disk, monkeypatch):
    id, work = shelf["gaps"], {"id": shelf["gaps"], "title": "Pipe with gaps", "ai_enabled": True, "background": False}
    db.rows("INSERT INTO chunks (document_id, page_no, seq, text, tokens) VALUES (%s,1,0,'a',1)", (id,))
    found = {"evidence": [], "rules": {}, "doc_type": "book", "filled": [], "title": "Pipe with gaps", "type_source": "rules", "confidence": 1, "authors": [], "year": None,
             "publisher": None, "identifiers": {}, "summary": "", "topics": []}
    for name, helped in (("first-embedder", ["small-one", "vision-one"]), ("second-embedder", [])):
        monkeypatch.setattr(type(ingest.settings()), "embed_name", name)
        db.rows("UPDATE chunks SET embedding=NULL WHERE document_id=%s", (id,))
        ingest.save_catalogue({"doc": work, "front": Front(1, ["text"]), "found": found | {"models": helped}})
        ingest.embed_passages({"doc": work})
        assert (row(id)["embed_model"], row(id)["catalogue_model"]) == (name, ", ".join(helped))


def test_older_books_are_filled_in_once_and_only_with_what_is_recorded(shelf, disk):
    own, drawn, unknown, busy = shelf["ready"], shelf["gaps"], shelf["silent"], shelf["works"]
    disk(own, b"same", b"same")
    disk(drawn, b"made", b"page")
    db.rows("UPDATE documents SET type_source='rules', type_evidence='{\"filled\": []}' WHERE id=%s", (own,))
    db.rows("UPDATE documents SET type_source='vision', type_evidence='{\"filled\": [\"title\"]}' WHERE id=%s", (drawn,))
    db.rows("UPDATE documents SET cover_kind='drawn', embed_model='newer' WHERE id=%s", (busy,))
    disk(busy, b"same", b"same")
    notices = lambda: db.rows("SELECT * FROM notices ORDER BY id")  # noqa: E731
    before, told, everyone = {i: row(i) for i in shelf.values()}, notices(), db.rows("SELECT id, updated_at, ready_at, announced FROM documents ORDER BY id")
    profile = db.one("SELECT model FROM embedding_profile")["model"]
    assert ingest.fill_in_records() >= 2
    after = {i: row(i) for i in shelf.values()}
    assert [after[own][k] for k in ("cover_kind", "embed_model", "catalogue_model")] == ["own", profile, ""]
    assert [after[drawn][k] for k in ("cover_kind", "embed_model", "catalogue_model")] == ["drawn", None, None]  # a model helped, and nobody wrote down which
    assert after[unknown] == before[unknown] and after[busy] == before[busy]  # nothing recorded stays unknown, and what the pipeline wrote is kept
    assert notices() == told and db.rows("SELECT id, updated_at, ready_at, announced FROM documents ORDER BY id") == everyone
    assert ingest.fill_in_records() == 0 and {i: row(i) for i in shelf.values()} == after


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
