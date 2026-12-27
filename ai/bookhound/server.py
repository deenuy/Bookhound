"""HTTP surface of the AI service. It listens on localhost and trusts the Node API to say who the user is."""
import json
import queue
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import db, tracing
from .agent import ask
from .config import settings
from .ingestion import epub, folders, ingest
from .llm import models
from .retrieval import diagnose, recommend, search
from .retrieval.search import Scope


@asynccontextmanager
async def lifespan(_):
    db.migrate()
    db.check_embedding_profile()
    yield
    tracing.flush()
    db.pool().close()


app = FastAPI(title="Bookhound AI", lifespan=lifespan)


@app.middleware("http")
async def local_key(request: Request, call_next):
    """In the desktop app, other programs and web pages on the same computer must not reach the library."""
    key = settings().local_key
    if key and not secrets.compare_digest(request.headers.get("x-local-key", ""), key):
        return JSONResponse({"detail": "Not allowed"}, 403)
    return await call_next(request)


@app.exception_handler(folders.FolderError)
async def folder_error(_, e):
    return JSONResponse({"error": str(e)}, 400)


class SearchIn(BaseModel):
    q: str = Field(min_length=1, max_length=500)
    mode: str = Field("hybrid", pattern="^(hybrid|keyword|meaning)$")
    document_id: int | None = None
    doc_type: str | None = None
    topic: str | None = None
    notebook_id: int | None = None
    k: int = Field(12, ge=1, le=50)


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    document_id: int | None = None
    page: int | None = None
    notebook_id: int | None = None
    thread_id: uuid.UUID | None = None
    history: list[dict] = []


@app.get("/health")
def health():
    db.one("SELECT 1 AS ok")
    s = settings()
    return {"ok": True, "chat_model": "offline baseline" if models.is_offline() else s.chat_model, "embed_model": s.embed_name}


@app.post("/search")
def do_search(body: SearchIn, x_user: str = Header()):
    start = time.perf_counter()
    scope = Scope(x_user, document_id=body.document_id, doc_type=body.doc_type, topic=body.topic, notebook_id=body.notebook_id)
    sid = str(uuid.uuid4())
    with tracing.trace("search page", id=sid, user=x_user, input=body.q):
        passages = search.search_passages(body.q, scope, body.k, body.mode, per_document=body.k if body.document_id else 3)
        documents = [] if body.document_id else search.search_library(body.q, scope, 6)
        about = {} if body.document_id else search.describe_matches(body.q, list({p.document_id for p in passages}), scope)
    ms = int((time.perf_counter() - start) * 1000)
    if not body.document_id:
        db.rows("""INSERT INTO searches (id,user_id,query,mode,results,latency_ms,notebook_id)
                   VALUES (%s,%s,%s,%s,%s,%s,(SELECT id FROM notebooks WHERE id=%s AND user_id=%s))""",
                (sid, x_user, body.q, body.mode, len(passages), ms, body.notebook_id, x_user))
    return {"id": sid, "passages": [asdict(p) for p in passages], "documents": documents, "about": about, "latency_ms": ms}


class DiagnoseIn(BaseModel):
    q: str = Field(min_length=1, max_length=500)
    looking_for: str = Field(min_length=2, max_length=300)


@app.post("/diagnose")
def do_diagnose(body: DiagnoseIn, x_user: str = Header()):
    with tracing.trace("diagnose", user=x_user, input=body.q):
        return diagnose.diagnose(body.q, body.looking_for, x_user)


@app.post("/ask")
def do_ask(body: AskIn, x_user: str = Header()):
    """Server-sent events. The graph runs in its own thread so tracing context stays intact across yields."""
    events: queue.Queue = queue.Queue()
    gone = threading.Event()

    def emit(e):
        if gone.is_set():
            raise InterruptedError("reader left")  # stop paying for an answer nobody will see
        events.put(e)

    def work():
        try:
            ask(body.question, Scope(x_user, document_id=body.document_id, notebook_id=body.notebook_id), body.page, body.history, emit, body.thread_id)
        except InterruptedError:
            pass
        except Exception as e:
            events.put({"type": "error", "text": f"The answer could not be completed. {type(e).__name__}: {e}"[:400]})
        events.put(None)

    def stream():
        threading.Thread(target=work, daemon=True).start()
        try:
            while True:
                try:
                    e = events.get(timeout=10)
                except queue.Empty:
                    yield ": still working\n\n"  # keeps proxies from closing a slow local model
                    continue
                if e is None:
                    return
                yield f"data: {json.dumps(e, default=str)}\n\n"
        finally:
            gone.set()

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/recommend")
def do_recommend(k: int = 8, x_user: str = Header()):
    items = recommend.recommend(x_user, min(k, 30))
    for d in items:
        db.rows("INSERT INTO events (user_id, document_id, kind, source) VALUES (%s,%s,'impression','home')", (x_user, d["id"]))
    return items


@app.get("/similar/{doc_id}")
def do_similar(doc_id: int, x_user: str = Header()):
    if not db.one("SELECT 1 AS x FROM documents d WHERE d.id=%(src)s AND " + Scope(x_user).where()[0], Scope(x_user).where()[1] | {"src": doc_id}):
        raise HTTPException(404)
    with tracing.trace("similar", "retriever", user=x_user, metadata={"document": doc_id}):
        return recommend.similar_documents(doc_id, Scope(x_user), 6)


class CollectionIn(BaseModel):
    ai_enabled: bool


@app.post("/collections/{name:path}")
def do_collection(name: str, body: CollectionIn, x_user: str = Header()):
    if not db.one("SELECT 1 AS x FROM collections WHERE name=%s AND (members='{}' OR %s=ANY(members))", (name, x_user)):
        raise HTTPException(404)
    ingest.set_ai(name, body.ai_enabled)
    return {"ok": True}


@app.post("/covers/{doc_id}")
def do_cover(doc_id: int, x_user: str = Header()):
    where, params = Scope(x_user, document_id=doc_id).where()
    if not db.one(f"SELECT 1 AS x FROM documents d WHERE {where}", params):
        raise HTTPException(404)
    ingest.write_cover(doc_id)
    return {"ok": True}


@app.get("/evals")
def do_evals():
    return db.rows("SELECT * FROM eval_runs ORDER BY id DESC LIMIT 30")


# Adding documents. The Node API lets only the owner call the ones that change something.
class FolderIn(BaseModel):
    path: str = Field(min_length=1, max_length=2000)


@app.get("/ingestion")
def ingestion(x_user: str = Header()):
    return folders.progress(x_user)


@app.post("/ingestion/pause")
def pause(body: dict):
    folders.set_state("paused", bool(body.get("paused")))
    return {"ok": True}


@app.post("/ingestion/retry")
def retry():
    return {"queued": ingest.retry_failed()}


@app.get("/folders/browse")
def browse(path: str = ""):
    return folders.browse(path)


@app.post("/folders")
def add_folder(body: FolderIn):
    return folders.add_folder(body.path)


@app.post("/folders/remove")
def remove_folder(body: FolderIn):
    return {"removed": folders.remove_folder(body.path)}


@app.post("/folders/uploads")
def uploads():
    folders.uploads_arrived()
    return {"ok": True}


@app.get("/models")
def model_status():
    return models.status()


@app.post("/models/download")
def download_models():
    def stream():
        try:
            for e in models.download():
                yield f"data: {json.dumps(e)}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': f'The download stopped. {type(e).__name__}'})}\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream")


def _epub_path(doc_id: int, user: str) -> Path:
    where, params = Scope(user, document_id=doc_id).where()
    d = db.one(f"SELECT path FROM documents d WHERE file_ext='.epub' AND {where}", params)
    if not d or not Path(d["path"]).exists():
        raise HTTPException(404)
    return Path(d["path"])


@app.get("/epub/{doc_id}/image")
def epub_image(doc_id: int, name: str, x_user: str = Header()):
    found = epub.image(_epub_path(doc_id, x_user), name)
    if not found:
        raise HTTPException(404)
    # An SVG can carry scripts. This policy keeps them from running if someone opens the image on its own.
    return Response(found[0], media_type=found[1], headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox", "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400"})


@app.get("/epub/{doc_id}/{page}")
def epub_page(doc_id: int, page: int, x_user: str = Header()):
    r = epub.render(_epub_path(doc_id, x_user), page, doc_id)
    if not r:
        raise HTTPException(404)
    return r
