"""What a reader did on the page Find books online: the last searches, the books they opened, and the ones saved to buy later.

Everything belongs to one reader, and every query filters by `user_id`. A book is always named by a search and a place in it,
or by its own id, so a browser can never send a title or a link to be stored.
"""
import json
import uuid

from .. import db, record
from . import covers, store
from .model import Book
from .text import main_title, norm, surnames

SEARCHES = 30
SHOWN = 30  # opened books on the page. All of them are kept
COLUMNS = "id, book, opened_at, saved_at"


def key(b: Book) -> str:
    return f"{norm(main_title(b.title))}|{min(surnames(b.authors[:1]), default='')}"


def add_search(user: str, query: str, books: list[Book]) -> str:
    """Stores it and forgets the oldest ones. The same words again replace what was found before."""
    kept = json.dumps([b.as_dict() for b in books])
    with db.pool().connection() as c, c.transaction():
        row = c.execute("""INSERT INTO online_searches (id, user_id, query, books) VALUES (%s,%s,%s,%s)
            ON CONFLICT (user_id, lower(query)) DO UPDATE SET id=excluded.id, query=excluded.query, books=excluded.books, created_at=now() RETURNING id""",
                        (uuid.uuid4(), user, query, kept)).fetchone()
        c.execute("""DELETE FROM online_searches WHERE user_id=%s AND id NOT IN
            (SELECT id FROM online_searches WHERE user_id=%s ORDER BY created_at DESC, id LIMIT %s)""", (user, user, SEARCHES))
    return str(row["id"])


def search(user: str, id: uuid.UUID) -> dict | None:
    row = db.one("SELECT id, query, books FROM online_searches WHERE id=%s AND user_id=%s", (id, user))
    return row and row | {"books": [Book.from_dict(b) for b in row["books"]]}


def forget(user: str, id: uuid.UUID | None = None) -> None:
    """One search, or all of them, and what the record holds of the words that were sent."""
    record.forget_online(user, id)
    db.rows("DELETE FROM online_searches WHERE user_id=%(u)s AND (%(i)s::uuid IS NULL OR id=%(i)s)", {"u": user, "i": id})


def _public(row: dict) -> dict:
    b = Book.from_dict(row["book"])
    return {"id": row["id"], "title": b.title, "authors": b.authors, "year": b.year, "link": b.link, "saved": row["saved_at"] is not None,
            "at": row["saved_at"] or row["opened_at"]}


def mine(user: str) -> dict:
    return {"searches": db.rows("SELECT id, query, created_at AS at, jsonb_array_length(books) AS books FROM online_searches WHERE user_id=%s ORDER BY created_at DESC, id", (user,)),
            "saved": [_public(r) for r in db.rows(f"SELECT {COLUMNS} FROM online_books WHERE user_id=%s AND saved_at IS NOT NULL ORDER BY saved_at DESC, id DESC", (user,))],
            "opened": [_public(r) | {"at": r["opened_at"]} for r in
                       db.rows(f"SELECT {COLUMNS} FROM online_books WHERE user_id=%s AND opened_at IS NOT NULL ORDER BY opened_at DESC, id DESC LIMIT %s", (user, SHOWN))]}


def saved_keys(user: str, books: list[Book]) -> dict[str, int]:
    """Which of these the reader saved already, for the mark on the cover."""
    return {r["key"]: r["id"] for r in db.rows("SELECT key, id FROM online_books WHERE user_id=%s AND saved_at IS NOT NULL AND key=ANY(%s)", (user, [key(b) for b in books]))}


def note(user: str, id: uuid.UUID, n: int, folder: str, save: bool) -> dict | None:
    """The reader opened or saved the book at place `n` of a search. Its real cover is kept with it, and a drawn one is drawn again when needed."""
    found = search(user, id)
    if not found or not 0 <= n < len(found["books"]):
        return None
    b, column = found["books"][n], "saved_at" if save else "opened_at"
    row = db.one(f"""INSERT INTO online_books (user_id, key, book, {column}) VALUES (%s,%s,%s,now())
        ON CONFLICT (user_id, key) DO UPDATE SET {column}=now() RETURNING {COLUMNS}""", (user, key(b), json.dumps(b.as_dict())))
    store.keep_cover(row["id"], folder, n)
    return _public(row)


def take_out(user: str, id: int, saved: bool) -> None:
    """Out of the saved books, or out of the opened ones. An entry that is in neither is gone, with its cover."""
    column, other = ("saved_at", "opened_at") if saved else ("opened_at", "saved_at")
    db.rows(f"UPDATE online_books SET {column}=NULL WHERE id=%s AND user_id=%s AND {other} IS NOT NULL", (id, user))
    if db.rows(f"DELETE FROM online_books WHERE id=%s AND user_id=%s AND {other} IS NULL AND {column} IS NOT NULL RETURNING id", (id, user)):
        store.kept_path(id).unlink(missing_ok=True)


def cover(user: str, id: int) -> bytes | None:
    row = db.one("SELECT book FROM online_books WHERE id=%s AND user_id=%s", (id, user))
    if not row:
        return None
    path, b = store.kept_path(id), Book.from_dict(row["book"])
    return path.read_bytes() if path.is_file() else covers.draw(b.title, b.authors, b.year)
