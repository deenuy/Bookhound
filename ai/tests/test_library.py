import pytest

from bookhound import db, evals
from bookhound.ingestion import ingest, ocr
from bookhound.retrieval import recommend
from bookhound.agent import NOT_FOUND, ask
from bookhound.retrieval.search import Scope, describe_matches, read_pages, search_library, search_passages


def doc(title):
    return db.one("SELECT * FROM documents WHERE title ILIKE %s", (title + "%",))


def test_types_are_identified(library):
    got = {r["title"]: r["doc_type"] for r in db.rows("SELECT title, doc_type FROM documents")}
    assert got["Practical Retrieval Systems"] == "book"
    assert got["Recommendations for a Single Reader"] == "paper"
    assert got["Postgres is a good enough job queue"] == "article"
    assert got["State of Enterprise Search"] == "report"
    assert got["Eval workshop"] == "slides"


def test_scan_is_read_or_reported(library):
    r = db.one("SELECT * FROM documents WHERE path LIKE '%%scanned-copy.pdf'")
    if ocr.available():
        assert r["stage"] == "ready" and "SKIP LOCKED" in db.one("SELECT text FROM pages WHERE document_id=%s", (r["id"],))["text"]
    else:
        assert "scan" in r["error"]


def test_adding_again_changes_nothing(library):
    c = ingest.add_documents(library)
    assert c["added"] == 0 and c["unchanged"] > 5


def test_private_collection_is_invisible_to_others(library):
    for mode in ("hybrid", "keyword", "meaning"):
        assert all("Engagement" not in p.title for p in search_passages("Harbour Street stairway claimant", Scope("stranger"), mode=mode))
    assert not [d for d in search_library("engagement letter", Scope("stranger")) if "Engagement" in d["title"]]
    d = doc("Engagement letter")
    assert read_pages(d["id"], 1, 1, Scope("stranger")) == []


def test_ai_opt_out_keeps_keyword_search_and_nothing_else(library):
    d = doc("Engagement letter")
    assert "Engagement" in search_passages("Harbour Street stairway", Scope("lawyer"))[0].title
    assert d["front_embedding"] is None
    assert db.one("SELECT count(embedding) AS n FROM chunks WHERE document_id=%s", (d["id"],))["n"] == 0
    r = ask("Which stairway did the Harbour Street claimant fall on?", Scope("lawyer"))
    assert all("Engagement" not in s["title"] for s in r["sources"])


def test_results_explain_themselves(library):
    p = search_passages("reciprocal rank fusion", Scope("me"))[0]
    assert set(p.why["words"]) == {"reciprocal", "rank", "fusion"} and p.why["keyword_rank"] == 1


def test_half_a_title_finds_the_document(library):
    top = search_library("practical retr", Scope("me"))[0]
    assert top["title"] == "Practical Retrieval Systems" and top["match"] == "name"


def test_agent_cites_and_abstains(library):
    r = ask("Why does reciprocal rank fusion use ranks instead of scores?", Scope("me"))
    assert any(s["cited"] and s["page"] == 7 for s in r["sources"]) and not r["checks"]["unsupported"]
    assert ask("How do I prune an apple tree in winter?", Scope("me"))["answer"].startswith(NOT_FOUND)


def test_changed_model_is_refused(library, monkeypatch):
    from bookhound.config import settings
    monkeypatch.setattr(settings(), "model_provider", "openai_compatible")
    with pytest.raises(RuntimeError, match="regenerate-embeddings"):
        db.check_embedding_profile()


def test_recommendations_have_reasons_and_skip_opened(library):
    d = doc("Practical Retrieval")
    db.rows("INSERT INTO events (user_id, document_id, kind) VALUES ('rec', %s, 'read')", (d["id"],))
    recs = recommend.recommend("rec", 5)
    assert recs and all(r["reason"] and r["id"] != d["id"] for r in recs)
    assert all("Engagement" not in r["title"] for r in recs)


def test_recommendations_survive_documents_with_nothing_in_common(library, monkeypatch):
    """Which documents are explored depends on the day and on ids, so an unrelated one can be left without any reason."""
    d = doc("Practical Retrieval")
    db.rows("INSERT INTO events (user_id, document_id, kind) VALUES ('unrelated', %s, 'read')", (d["id"],))
    others = db.rows(f"SELECT {recommend.DOCUMENT_COLUMNS} FROM documents d WHERE d.id <> %s", (d["id"],))
    for similarity in (-0.2, 0.0, 0.000001):
        monkeypatch.setattr(recommend, "similar_documents", lambda *_: [o | {"similarity": similarity} for o in others])
        assert all(r["reason"] for r in recommend.recommend("unrelated", 5))


def test_retrieval_floor(library):
    m = evals.retrieval()["metrics"]["hybrid"]
    assert m["recall@10"] >= 0.95


def test_turning_ai_off_deletes_vectors(library):
    ingest.set_ai("Slides", False)
    d = doc("Eval workshop")
    assert d["front_embedding"] is None
    ingest.set_ai("Slides", True)
    ingest.process_documents()
    assert doc("Eval workshop")["front_embedding"] is not None


def test_email_is_searchable_by_sender_and_content(library):
    p = search_passages("lighting engineer inspection Dana", Scope("me"))[0]
    assert (p.doc_type, p.title) == ("email", "Moving the expert's site visit")


@pytest.mark.parametrize("query, name, user, cause", [
    ("cross encoder", "Practical Retrieval", "me", "shown"),
    ("queue", "scanned-copy", "me", "processing failed"),
    ("slip and fall", "Engagement letter", "lawyer", "different words, AI off"),
    ("anything", "no such file anywhere", "me", "not in the library"),
])
def test_diagnosis_names_the_stage_that_lost_the_document(library, query, name, user, cause):
    from bookhound.retrieval.diagnose import diagnose
    if cause == "processing failed":
        db.rows("UPDATE documents SET stage='failed', failed_stage='extract' WHERE path LIKE '%%scanned-copy.pdf'")
    assert diagnose(query, name, user)["cause"] == cause


def test_diagnosis_does_not_reveal_hidden_documents(library):
    from bookhound.retrieval.diagnose import diagnose
    hidden, absent = diagnose("claimant", "Engagement letter", "stranger"), diagnose("claimant", "zzz missing", "stranger")
    assert hidden == absent
    assert db.one("SELECT cause FROM search_reports WHERE looking_for='Engagement letter' AND user_id='stranger'")["cause"] == "no permission"


def test_reports_close_when_search_improves(library):
    from bookhound.retrieval.diagnose import diagnose
    ingest.set_ai("Articles", False)
    db.rows("INSERT INTO search_reports (user_id, query, looking_for, cause) VALUES ('me', 'SKIP LOCKED', 'Postgres is a good', 'ranked too low')")
    assert evals.reports()["metrics"]["fixed now"] >= 1
    ingest.set_ai("Articles", True)
    ingest.process_documents()
    assert diagnose("SKIP LOCKED", "Postgres is a good", "me", record=False)["cause"] == "shown"


def test_search_can_say_nothing_was_found(library):
    assert search_passages("zebra xylophone quokka", Scope("me")) == []


def test_quotes_mean_exactly_this(library):
    assert all("rank fusion" in p.text.lower() for p in search_passages('"rank fusion"', Scope("me")))
    assert search_passages('"fusion rank"', Scope("me")) == []
    assert all("fusion" not in p.text.lower() for p in search_passages("ranking -fusion", Scope("me")))


def test_memory_belongs_to_one_reader_and_respects_later_permission_changes(library):
    from bookhound.tools import ToolCall, run
    ask("Why does reciprocal rank fusion use ranks instead of scores?", Scope("reader"))
    call = ToolCall(tool="recall_answers", why="earlier question", query="reciprocal fusion")
    evidence, note = run(call, Scope("reader"))
    assert evidence == [] and "reciprocal rank fusion" in note.lower()
    assert "Nothing asked" in run(call, Scope("someone else"))[1]
    db.rows("UPDATE collections SET members='{nobody}' WHERE name='Books'")
    assert "Nothing asked" in run(call, Scope("reader"))[1]
    db.rows("UPDATE collections SET members='{}' WHERE name='Books'")


@pytest.mark.parametrize("typed", ["CV-2026-00417", "CV 2026 00417", "2026-00417", "00417"])
def test_docket_numbers_match_however_they_are_typed(library, typed):
    d = db.one("SELECT id FROM documents WHERE title='Notes on chunk size'")
    db.rows("INSERT INTO chunks (document_id, page_no, seq, text, tokens) VALUES (%s, 1, 900, 'Court file CV-2026-00417 was opened in March.', 9) ON CONFLICT DO NOTHING", (d["id"],))
    assert search_passages(typed, Scope("me"), mode="keyword")[0].text.startswith("Court file CV-2026-00417")


def test_trace_shows_the_reasoning_behind_a_position(library):
    from bookhound.retrieval.diagnose import diagnose
    t = diagnose("reciprocal rank fusion", "Practical Retrieval", "me", record=False)["trace"]
    terms = {x["word"]: x for x in t["lexical"]["terms"]}
    assert terms["reciprocal"]["in_document"] and terms["reciprocal"]["idf"] > 0 and t["lexical"]["rank"] == 1
    assert t["semantic"]["rank"] >= 1 and set(t["positions"]) == {"keyword", "meaning", "hybrid"}
    assert t["fusion"]["score"] == pytest.approx(t["fusion"]["from_keyword"] + t["fusion"]["from_meaning"], abs=1e-4)
    assert t["fusion"]["keyword_share"] == 1  # it has every word


def test_no_trace_for_a_document_that_must_stay_hidden(library):
    from bookhound.retrieval.diagnose import diagnose
    assert diagnose("claimant", "Engagement letter", "stranger", record=False)["trace"] is None


def test_results_say_how_much_more_a_document_holds(library):
    q, me = "retrieval", Scope("me")
    ids = list({p.document_id for p in search_passages(q, me)})
    about = describe_matches(q, ids, me)
    assert set(about) == set(ids)
    book = about[doc("Practical Retrieval")["id"]]
    real = db.one("SELECT count(*) AS n FROM chunks WHERE document_id=%s AND fts @@ plainto_tsquery('english', %s)", (book["id"], q))["n"]
    assert book["passages"] == real > 1 and 1 <= book["chapters"] <= book["passages"]
    assert describe_matches("zebra", ids, me)[book["id"]]["passages"] == 0
    private = doc("Engagement letter")["id"]
    assert describe_matches("claimant", [private], Scope("stranger")) == {} and describe_matches("claimant", [private], Scope("lawyer"))


def _scan(path, pages=3):
    """A PDF whose pages are only pictures, each with different words."""
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.load_default(40)
    imgs = []
    for n in range(1, pages + 1):
        img = Image.new("RGB", (1240, 1754), "white")
        for i, line in enumerate((f"Chapter {n} of the harbour logbook", "The keeper wrote the weather down", "every morning before the boats left")):
            ImageDraw.Draw(img).text((120, 200 + 80 * i), line, fill="black", font=font)
        imgs.append(img)
    imgs[0].save(path, save_all=True, append_images=imgs[1:], resolution=150)


@pytest.fixture
def scan(library, tmp_path, monkeypatch):
    """A scan of twelve pages, and a list of the pages that text recognition was asked to read."""
    asked = []
    def engine(_, pages):
        pages = list(pages)
        asked.extend(pages)
        return [f"Chapter {i + 1} of the harbour logbook. The keeper wrote the weather down every morning before the boats left." for i in pages]
    monkeypatch.setattr(ocr, "engine", lambda: ("fake", engine))
    _scan(tmp_path / "logbook.pdf", 12)
    ingest.add_documents(tmp_path, "Scans")
    yield asked
    db.rows("DELETE FROM documents WHERE starts_with(path, %s)", (str(tmp_path),))
    db.rows("UPDATE collections SET ai_enabled=true WHERE name='Scans'")


def _logbook():
    return db.one("SELECT * FROM documents WHERE collection='Scans'")


def test_no_scanned_page_is_read_twice(scan):
    ingest.run_stage("identify", ingest.claim("identify"))
    assert scan == list(range(10)) and _logbook()["stage"] == "identified"
    ingest.process_documents()
    assert scan == list(range(12)) and _logbook()["stage"] == "ready" and _logbook()["extractor"] == "fake"
    assert db.one("SELECT count(*) AS n FROM pages WHERE document_id=%s", (_logbook()["id"],))["n"] == 12
    ingest.reprocess_document(_logbook()["id"])
    ingest.process_documents()
    assert len(scan) == 24  # asked for by the reader, so everything is read again


def test_an_interrupted_scan_resumes_at_the_next_page(scan, monkeypatch):
    ingest.run_stage("identify", ingest.claim("identify"))
    calls = iter([False, True])  # pausing after the second page of phase 2, with none left over
    monkeypatch.setattr(ingest, "make_room", lambda: next(calls, True))
    ingest.run_stage("extract", ingest.claim("extract") | {"background": True})
    assert scan == list(range(12)) and (_logbook()["stage"], _logbook()["attempts"]) == ("identified", 0)
    ingest.process_documents()
    assert scan == list(range(12)) and _logbook()["stage"] == "ready"


def test_the_checker_is_measured_and_own_labels_stay_out_of_the_repository(library, tmp_path, monkeypatch):
    import json

    from bookhound.config import settings
    monkeypatch.setattr(settings(), "data_dir", tmp_path)
    r = evals.checker()
    assert r["metrics"]["labels held out"] + r["metrics"]["labels to improve it"] == 28 and "Too few labels" in r["metrics"]["note"]
    assert not any(evals.held_out(f["claim"]) for f in r["failures"])  # the held out half is never shown
    ask("What does BM25 do with term frequency?", Scope("labeller"))
    n = evals.draft_claims(5)
    drafted = [json.loads(x) for x in evals.own_file("decisions.jsonl").read_text().splitlines()]
    assert n == len(drafted) >= 1 and all(d["supported"] is None and "checker" not in d for d in drafted)
    assert evals.checker()["metrics"]["labels held out"] == 0          # drafted claims do not count before a person has decided


def test_an_epub_container_may_use_single_quotes(tmp_path):
    import zipfile

    from bookhound.ingestion import epub
    path = tmp_path / "quotes.epub"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("META-INF/container.xml", "<container><rootfiles><rootfile full-path = 'book.opf'/></rootfiles></container>")
        z.writestr("book.opf", '<package xmlns:dc="x"><metadata><dc:title>Quoted</dc:title></metadata><manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>')
        z.writestr("a.xhtml", "<html><body><p>" + "Enough words to be a page. " * 30 + "</p></body></html>")
    assert epub.load(path).title == "Quoted"
