"""What clicks say: recent beats frequent, one reader never sees another, and off means off."""
import uuid

from bookhound import db
from bookhound.retrieval.recommend import recommend
from bookhound.retrieval.search import Scope
from bookhound.retrieval.trending import trending


def click(user, title, days=0, times=1, surface="library", name="document.click"):
    for i in range(times):
        db.rows("""INSERT INTO clicks (user_id, id, session_id, seq, name, surface, document_id, clicked_at, received_at)
                   SELECT %s, %s, %s, %s, %s, %s, id, now() - make_interval(days => %s), now() FROM documents WHERE title=%s""",
                (user, uuid.uuid4(), uuid.uuid4(), i, name, surface, days, title))


def ranked(user, **kw):
    return [d["title"] for d, _, why in trending(user, Scope(user), **kw) if why == "You keep coming back to this"]


def test_recent_clicks_outrank_many_old_ones(library):
    click("fresh", "Practical Retrieval Systems", days=0)
    for day in range(30, 40):
        click("fresh", "Agents in Production", days=day)
    assert ranked("fresh") == ["Practical Retrieval Systems", "Agents in Production"]
    before = db.one("SELECT now() - interval '20 days' AS t")["t"]
    assert ranked("fresh", before=before) == ["Agents in Production"]  # a replay in evals must not see the future


def test_ten_clicks_in_a_day_count_once(library):
    click("eager", "Practical Retrieval Systems", times=10)
    click("eager", "Agents in Production", days=0)
    click("eager", "Agents in Production", days=1)
    assert ranked("eager")[0] == "Agents in Production"


def test_the_lists_it_feeds_do_not_feed_it(library):
    click("loop", "Agents in Production", surface="next")
    click("loop", "Agents in Production", surface="trending")
    assert trending("loop", Scope("loop")) == []


def test_one_reader_never_shows_in_anothers_list(library):
    click("ann", "Agents in Production", times=3)
    assert trending("ben", Scope("ben")) == []
    private = db.one("SELECT title FROM documents WHERE collection='Client matters' LIMIT 1")["title"]
    click("ann", private)  # clicked while it was allowed, and hidden since
    assert private not in ranked("ann")
    assert db.one("SELECT count(*) AS n FROM trending('ann')")["n"] == 2  # the click is there. The permission rule keeps it out


def test_a_click_reaches_the_recommendations_with_a_reason(library):
    click("reader", "Practical Retrieval Systems")
    found = {d["title"]: d for d in recommend("reader")}
    assert "trending" in found["Practical Retrieval Systems"]["features"]
    assert recommend("nobody yet") is not None  # a new reader still gets a list


def test_the_click_before_an_open_is_not_a_correct_guess(library, monkeypatch):
    from bookhound import evals
    asked = []
    monkeypatch.setattr(evals.recommend, "recommend", lambda user, k, before: asked.append(before) or [])
    for i in range(20):
        db.rows("INSERT INTO documents (sha256, path, collection, file_ext, file_size, mtime, title) SELECT %s, '/x', name, '.pdf', 1, 0, 'Replay' FROM collections WHERE members='{}' LIMIT 1", (f"replay-{i}",))
    db.rows("INSERT INTO events (user_id, document_id, kind, created_at) SELECT 'replayed', id, 'open', now() - make_interval(days => (row_number() OVER ())::int) FROM documents WHERE title='Replay'")
    evals.recommendations("replayed")
    opened = [r["at"] for r in db.rows("SELECT created_at AS at FROM events WHERE user_id='replayed' ORDER BY 1")]
    db.rows("DELETE FROM documents WHERE title='Replay'")
    assert len(asked) == 10 and all((o - a).total_seconds() == 3600 for o, a in zip(opened[10:], asked))


def test_recording_off_keeps_only_the_place_in_the_book(library):
    db.rows("INSERT INTO accounts (user_id, record_activity) VALUES ('shy', false)")
    click("shy", "Agents in Production")
    for kind in ("impression", "open", "read"):
        db.rows("INSERT INTO events (user_id, document_id, kind, page_no) SELECT 'shy', id, %s, 3 FROM documents WHERE title='Agents in Production'", (kind,))
    assert db.one("SELECT count(*) AS n FROM clicks WHERE user_id='shy'")["n"] == 0
    assert [e["kind"] for e in db.rows("SELECT kind FROM events WHERE user_id='shy'")] == ["read"]


def test_the_schema_can_be_applied_again(library):
    db.migrate()
    db.migrate()
