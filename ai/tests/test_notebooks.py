"""Notebooks limit search and questions, and follow-ups stay together."""
import uuid

from bookhound import db
from bookhound.agent import ask
from bookhound.retrieval.search import Scope, search_library, search_passages


def notebook(user, *titles):
    n = db.one("INSERT INTO notebooks (user_id, name) VALUES (%s, 'Test') RETURNING id", (user,))["id"]
    for t in titles:
        db.rows("INSERT INTO notebook_documents SELECT %s, id FROM documents WHERE title=%s", (n, t))
    return n


def test_a_notebook_limits_search_and_answers(library):
    n = notebook("me", "Agents in Production")
    q = "reciprocal rank fusion"
    assert any(p.title == "Practical Retrieval Systems" for p in search_passages(q, Scope("me")))
    assert {p.title for p in search_passages("agents", Scope("me", notebook_id=n))} == {"Agents in Production"}
    assert not [p for p in search_passages(q, Scope("me", notebook_id=n)) if p.title != "Agents in Production"]
    assert all(d["title"] == "Agents in Production" for d in search_library("retrieval", Scope("me", notebook_id=n)))
    r = ask("What is reciprocal rank fusion?", Scope("me", notebook_id=n))
    assert all(s["title"] == "Agents in Production" for s in r["sources"])


def test_someone_elses_notebook_shows_nothing(library):
    n = notebook("me", "Agents in Production")
    assert search_passages("agents", Scope("you", notebook_id=n)) == []


def test_a_notebook_does_not_widen_permissions(library):
    private = db.one("SELECT title FROM documents WHERE collection='Client matters' LIMIT 1")["title"]
    n = notebook("me", private)
    assert search_library(private, Scope("me", notebook_id=n)) == []


def test_follow_ups_share_a_thread_and_strangers_can_not_join(library):
    first = ask("What is reciprocal rank fusion?", Scope("me"))["id"]
    second = ask("Which constant is usual?", Scope("me"), thread_id=uuid.UUID(first))["id"]
    third = ask("And why?", Scope("me"), thread_id=uuid.UUID(second))["id"]
    other = ask("Hello again", Scope("you"), thread_id=uuid.UUID(first))["id"]
    thread = {r["id"]: r["thread_id"] for r in db.rows("SELECT id::text, thread_id::text FROM agent_runs WHERE id = ANY(%s::uuid[])", ([second, third, other],))}
    assert thread == {second: first, third: first, other: None}
