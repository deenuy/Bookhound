"""HTTP surface of the AI service. It listens on localhost and trusts the Node API to say who the user is."""
import json
import os
import platform
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, model_validator
from starlette.routing import Match

from . import db, errors, evals, lifecycle, log, measures, record, tracing
from .agent import ask, authors, coach, interviewer, live, personal, spelling, warmth
from .config import settings
from .ingestion import epub, flow, folders, ingest, pipeline
from .llm import models
from .online import errors as online_errors, graph as online, history as online_history, limits as online_limits, store as online_store
from .retrieval import diagnose, recommend, search
from .retrieval.search import Scope

log.setup("ai")
lifecycle.install_crash_logging()
_log = log.get()


@asynccontextmanager
async def lifespan(_):
    try:
        db.migrate()
        db.check_embedding_profile()
        if n := ingest.fill_in_records():
            _log.info("library.records_filled", n=n)
        online_store.sweep(0)
        record.start()
        if n := record.recover():
            _log.warning("ask.cut_off", n=n)
    except Exception as e:
        _log.error("service.start_failed", exc=e)
        raise
    _log.info("service.started", pid=os.getpid())
    yield
    tracing.flush()
    db.pool().close()
    _log.info("service.stopped")


app = FastAPI(title="Bookhound AI", lifespan=lifespan)


def ask_failure_text(err: errors.AppError, rid: str | None) -> str:
    """What the reader sees when an answer fails: the message for the code, and the reference that the log uses."""
    return f"{err} Reference: {rid}."


def _route(scope) -> str:
    """The route as written in the code, such as /collections/{name:path}, so that a name is never logged."""
    for r in app.router.routes:
        match, _ = r.matches(scope)
        if match == Match.FULL:
            return r.path
    return "unmatched"


@app.middleware("http")
async def edge(request: Request, call_next):
    """Every request gets an id, which is quoted back to the caller and written on every line about it. It also
    checks the key that the desktop app sends, so that no other program on the computer can reach the library."""
    given = request.headers.get("x-request-id")
    rid = given if log.valid_request_id(given) else log.new_request_id()
    route, start = _route(request.scope), time.perf_counter()
    with log.context(request_id=rid, user=log.user_ref(request.headers.get("x-user", ""))):
        key = settings().local_key
        if key and not secrets.compare_digest(request.headers.get("x-local-key", ""), key):
            _log.warning("request.refused", route=route, method=request.method, status=403)
            return JSONResponse({"detail": "Not allowed"}, 403, {"x-request-id": rid})
        try:
            response = await call_next(request)
        except errors.AppError as e:
            response = JSONResponse({"error": str(e), "code": e.code, "request_id": rid}, e.status)
            (_log.error if e.status >= 500 else _log.warning)("request.failed", exc=e.__cause__ or e, code=e.code, route=route, method=request.method, status=e.status)
        except Exception as e:
            err = errors.classify(e)
            _log.error("request.failed", exc=e, code=err.code, route=route, method=request.method, status=500)
            response = JSONResponse({"error": str(err), "code": err.code, "request_id": rid}, 500)
        ms = int((time.perf_counter() - start) * 1000)
        response.headers["x-request-id"] = rid
        if response.status_code < 500 and (route not in log.QUIET_ROUTES or response.status_code >= 400):
            _log.info("request.done", route=route, method=request.method, status=response.status_code, ms=ms)
        elif route in log.QUIET_ROUTES and response.status_code < 500 and ms > 2000:
            _log.warning("request.slow", route=route, method=request.method, status=response.status_code, ms=ms)
        return response


@app.exception_handler(folders.FolderError)
async def folder_error(_, e):
    return JSONResponse({"error": str(e)}, 400)


@app.exception_handler(online_errors.OnlineError)
def online_error(_, e: online_errors.OnlineError):
    return JSONResponse({"error": e.message, "code": e.code}, e.status)


class OnlineIn(BaseModel):
    q: str = Field(min_length=1, max_length=200)


class OnlineBookIn(BaseModel):
    search: uuid.UUID
    n: int = Field(ge=0, lt=100)
    covers: str = Field("", max_length=32)
    save: bool = False


class SearchIn(BaseModel):
    q: str = Field(min_length=1, max_length=500)
    mode: str = Field("hybrid", pattern="^(hybrid|keyword|meaning)$")
    document_id: int | None = None
    doc_type: str | None = None
    topic: str | None = None
    notebook_id: int | None = None
    k: int = Field(12, ge=1, le=50)


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=4000)  # more than 2000 only for a reply to the interviewer, because an explanation takes room
    document_id: int | None = None
    page: int | None = None
    notebook_id: int | None = None
    thread_id: uuid.UUID | None = None
    history: list[dict] = []
    once: personal.Profile | None = None  # wishes for this answer only. They are not saved
    persona: Literal["coach", "exec"] | None = None  # who answers. A typed name such as @coach does the same for one question
    talk: Literal["short", "long"] = "short"  # half a minute or two minutes, for the coach
    reply_to: str | None = Field(None, max_length=300)  # the question of the interviewer that is open on the page
    read_as: Literal["question", "explanation"] | None = None  # when a reply was read the wrong way
    practice: int | None = None  # the reply is for this question of the page Practise

    @model_validator(mode="after")
    def _short_question(self):
        if len(self.question) > 2000 and not (self.reply_to or self.practice):
            raise ValueError("A question can have 2000 characters.")
        return self


@app.get("/health")
def health():
    db.one("SELECT 1 AS ok")
    s = settings()
    # The version of the running code, and of Python, so the Services page can show and scan them.
    return {"ok": True, "version": log.VERSION, "python": platform.python_version(),
            "chat_model": "offline baseline" if models.is_offline() else s.chat_model, "embed_model": s.embed_name}



@app.post("/search")
def do_search(body: SearchIn, x_user: str = Header()):
    start = time.perf_counter()
    scope = Scope(x_user, document_id=body.document_id, doc_type=body.doc_type, topic=body.topic, notebook_id=body.notebook_id)
    sid = str(uuid.uuid4())
    with tracing.trace("search page", id=sid, user=x_user, input=body.q):
        passages = search.search_passages(body.q, scope, body.k, body.mode, per_document=body.k if body.document_id else 3)
        documents = [] if body.document_id else search.search_library(body.q, scope, 6)
        about = {} if body.document_id else search.describe_matches(body.q, list({p.document_id for p in passages} | {d["id"] for d in documents}), scope)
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
def do_ask(body: AskIn, x_user: str = Header(), x_device: str = Header("")):
    """Server-sent events. The answer is made to the end when the reader leaves, and `/runs/{run}/live` reads along again."""
    if body.once:
        _may_personalise()
    if (body.persona or body.reply_to or body.practice) and not coach.is_on():
        raise HTTPException(404, "The owner has not turned this on.")
    practised = interviewer.saved(x_user, body.practice) if body.practice else None
    if body.practice and not practised:
        raise HTTPException(404, "This question is no longer kept for practice.")
    question, by_name = personal.called(body.question) if coach.is_on() else (body.question, "")
    persona = by_name or body.persona or ("coach" if body.reply_to or practised else "")
    profile = personal.load(x_user)[0] if settings().personalise_ask else personal.Profile()
    notes = personal.compile(profile, body.once, persona)
    record.device.set(x_device[:80])
    return _answering(x_user, lambda emit: ask(question, Scope(x_user, document_id=body.document_id, notebook_id=body.notebook_id), body.page, body.history, emit, body.thread_id, follow_ups=settings().follow_ups or bool(persona), notes=notes,
                                                  warm=warmth.of(profile, x_user), persona=persona, long=body.talk == "long", reply_to=body.reply_to or "", read_as=body.read_as or ("question" if by_name else ""), practised=practised))


@app.get("/personas")
def my_personas():
    """The agents that a reader can call, for the + and the @ of the question box. Empty when the owner has not turned them on. The names are there all the same, because saved answers show who wrote them."""
    return {"agents": personal.AGENTS if coach.is_on() else [], "names": personal.WRITERS}


def _answering(user: str, make) -> StreamingResponse:
    rid = log.current("request_id")

    def work(run: live.Live):
        try:
            make(run.emit)
        except InterruptedError:
            _log.info("ask.stopped", run_id=run.id)
        except Exception as e:
            err = errors.classify(e)
            (_log.error if err.code == "INTERNAL" else _log.warning)("ask.failed", exc=e, code=err.code)
            run.fail(ask_failure_text(err, rid), err.code)
    return _events(live.begin(user, work))


class TryIn(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    profile: personal.Profile


def _may_personalise() -> None:
    if not settings().personalise_ask:
        raise HTTPException(404, "The owner has not turned this on.")


@app.get("/preferences")
def my_preferences(x_user: str = Header()):
    if not settings().personalise_ask:
        return {"on": False}
    p, saved = personal.load(x_user)
    return {"on": True, "profile": p.model_dump(), "saved_at": saved, "most": personal.MOST, "warmth": warmth.is_on(), "called": warmth.called(personal.Profile(), x_user) if warmth.is_on() else ""}


@app.put("/preferences")
def save_preferences(body: personal.Profile, x_user: str = Header()):
    _may_personalise()
    personal.save(x_user, body) if body != personal.Profile() else personal.forget(x_user)
    return my_preferences(x_user)


@app.post("/preferences/try")
def try_preferences(body: TryIn, x_user: str = Header()):
    """One answer with preferences that are not saved. The question, the answer and the preferences are not kept."""
    _may_personalise()
    return _answering(x_user, lambda emit: ask(body.question, Scope(x_user), emit=emit, notes=personal.compile(body.profile), keep=False, warm=warmth.of(body.profile, x_user)))


class NamesIn(BaseModel):
    text: str = Field(max_length=2000)
    notebook_id: int | None = None


@app.post("/names/check")
def check_names(body: NamesIn, x_user: str = Header()):
    """Names and titles in a question that is still being written, and look like ones in the library. Nothing is stored, and the text is not logged."""
    return {"suggestions": spelling.check(body.text, authors.catalogue(Scope(x_user, for_ai=True, notebook_id=body.notebook_id)))}


def _events(run: live.Live) -> StreamingResponse:
    return StreamingResponse(run.read(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/runs/{run}/live")
def read_along(run: uuid.UUID, x_user: str = Header()):
    """The same events again from the start, for a page that was reloaded. 404 when it is not being made now."""
    if not (r := live.find(str(run), x_user)):
        raise HTTPException(404, "This answer is not being made now.")
    return _events(r)


@app.post("/conversations/{id}/close")
def close_conversation(id: uuid.UUID, x_user: str = Header()):
    """The reader left the page or went to another conversation. An answer that is being made goes on."""
    return {"ok": record.close(str(id), x_user)}


@app.post("/runs/{run}/stop")
def stop_run(run: uuid.UUID, x_user: str = Header()):
    if r := live.find(str(run), x_user):
        r.stopped.set()  # takes effect at the next step or word
    return {"ok": bool(r)}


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


@app.get("/online/status")
def online_status(x_user: str = Header()):
    return online.status()  # makes no call to any source


@app.post("/online/search")
def online_search(body: OnlineIn, x_user: str = Header()):
    """Server-sent events: the steps, the titles, and then all of it with covers. It is made to the end when the reader leaves, and is in their list then."""
    online.check(body.q)
    if not online_limits.reader_allows(x_user):
        raise online_errors.RateLimited("You have searched online many times in the last few minutes. Try again shortly.")

    def work(run: live.Live):
        try:
            run.emit({"type": "done", **online.search(body.q, x_user, emit=run.emit)})
        except online_errors.OnlineError as e:
            run.fail(e.message)
        except Exception as e:
            _log.error("online.failed", exc=e, code=type(e).__name__)
            run.fail(online_errors.OnlineError.default)
    return _events(live.begin(x_user, work))


@app.get("/online/covers/{folder}/{n}")
def online_cover(folder: str, n: int, x_user: str = Header()):
    if not (data := online_store.get_cover(folder, n)):
        raise HTTPException(404)
    return Response(data, media_type="image/jpeg", headers={"cache-control": "private, no-store"})


@app.delete("/online/covers/{folder}")
def close_online_covers(folder: str, x_user: str = Header()):
    """The list of results is closed, so its covers go."""
    online_store.close_covers(folder)
    return {"ok": True}


@app.get("/online/mine")
def online_mine(x_user: str = Header()):
    return online_history.mine(x_user)


@app.post("/online/searches/{id}/open")
def reopen_online_search(id: uuid.UUID, x_user: str = Header()):
    return online.reopen(x_user, id) or _none("This search is not in your list any more.")


@app.delete("/online/searches")
def forget_online_searches(x_user: str = Header()):
    online_history.forget(x_user)
    return {"ok": True}


@app.delete("/online/searches/{id}")
def forget_online_search(id: uuid.UUID, x_user: str = Header()):
    online_history.forget(x_user, id)
    return {"ok": True}


@app.post("/online/books")
def note_online_book(body: OnlineBookIn, x_user: str = Header()):
    """Opened, or saved to buy later. The book is named by its place in a search, so nothing that a browser writes is stored."""
    return online_history.note(x_user, body.search, body.n, body.covers, body.save) or _none("This search is not in your list any more.")


@app.delete("/online/books/{id}")
def take_out_online_book(id: int, saved: bool = True, x_user: str = Header()):
    online_history.take_out(x_user, id, saved)
    return {"ok": True}


@app.get("/online/books/{id}/cover")
def online_book_cover(id: int, x_user: str = Header()):
    return Response(online_history.cover(x_user, id) or _none(), media_type="image/jpeg", headers={"cache-control": "private, max-age=86400"})


def _none(text: str = "Not Found"):
    raise HTTPException(404, text)


@app.get("/evals")
def do_evals():
    return db.rows("SELECT * FROM eval_runs ORDER BY id DESC LIMIT 30")


# Adding documents. The Node API lets only the owner call the ones that change something.
class FolderIn(BaseModel):
    path: str = Field(min_length=1, max_length=2000)


@app.get("/ingestion")
def ingestion(x_user: str = Header()):
    return folders.progress(x_user)


@app.get("/ingestion/flow")
def ingestion_flow():
    return flow.picture()


@app.get("/quality/scorecard")
def quality_scorecard(x_user: str = Header()):
    return measures.scorecard(x_user) | {"compared": [c for suite in ("retrieval", "answers") if (c := evals.compare(suite))]}


@app.get("/ingestion/stats")
def ingestion_stats(storage: bool = False, x_user: str = Header()):
    return pipeline.stats(x_user, storage)


@app.get("/ingestion/books")
def ingestion_books(state: str = "", q: str = Query("", max_length=200), offset: int = Query(0, ge=0, le=1_000_000), x_user: str = Header()):
    return pipeline.books(x_user, state, q, offset)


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
            _log.warning("models.download_failed", exc=e, code=errors.classify(e).code)
            yield f"data: {json.dumps({'error': 'The download stopped. Check that Ollama is running, then try again.'})}\n\n"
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
