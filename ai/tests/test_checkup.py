"""The check at the end of the setup: it passes on a library that works, and says what is wrong with one that does not."""
import pytest

from bookhound import checkup, db
from bookhound.config import settings


def test_a_working_library_passes_every_check(library, monkeypatch):
    monkeypatch.setattr(settings(), "min_similarity", 0.2)  # fits the built-in vectors, as in infra/dev.sh
    said = []
    assert checkup.run(checkup.of_setup(library), said.append), said
    assert [x.split()[0] for x in said] == ["ok"] * 7
    text = "\n".join(said)
    assert "pgvector" in text and "Practical Retrieval Systems, page 4" in text and "vector of 1024 numbers" in text


def test_the_first_fault_ends_it_with_words(library):
    said = []

    def broken():
        raise checkup.Wrong("The disk is full. Make room")
    assert not checkup.run([("Database", checkup.database), ("Disk", broken), ("Ask", checkup.answer)], said.append)
    assert len(said) == 2 and "FAIL" in said[1] and "Make room" in said[1]


def test_a_passage_without_a_vector_is_noticed(library):
    one = db.one("SELECT c.id, c.embedding::text AS v FROM chunks c JOIN documents d ON d.id=c.document_id JOIN collections k ON k.name=d.collection WHERE k.ai_enabled AND d.stage='ready' LIMIT 1")
    db.rows("UPDATE chunks SET embedding=NULL WHERE id=%s", (one["id"],))
    try:
        with pytest.raises(checkup.Wrong, match="have a vector"):
            checkup.index()
    finally:
        db.rows("UPDATE chunks SET embedding=%s WHERE id=%s", (one["v"], one["id"]))
