"""One tracing helper. Langfuse gets the trace when configured, Postgres always gets the usage row.

Every AI feature is a LangGraph graph. `trace` opens one trace for a run of a graph, `step` makes a span of each node,
and `model_call` makes a generation of each call to a model, so a trace has the same shape as the graph.
"""
import hashlib
import ipaddress
import time
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache, wraps
from urllib.parse import urlsplit

from . import db, errors, log, prompts
from .config import settings

run_id: ContextVar[str | None] = ContextVar("run_id", default=None)
_log = log.get()

# What a run of a graph is for, in the words of the AI usage page. The outermost run decides, so a search inside a question counts as asking.
FEATURES = {"ask_bookhound": "ask", "try_preferences": "ask", "search": "search", "search page": "search", "diagnose": "search", "similar": "recommend", "recommend": "recommend",
            "online search": "online", "draft a golden question": "eval"}
_use: ContextVar[tuple[str, str | None] | None] = ContextVar("use", default=None)  # the feature, and the reader who asked
BY_PURPOSE = {"embed": "reading", "ocr": "reading", "identify": "reading", "embed_query": "search"}  # for a call outside any run


class Expected(Exception):
    """An early stop that is part of normal work. It ends the run without marking its trace as an error."""


class Code(str):
    """A word from a list in this program, such as the kind of a question. Never text from a reader or a document, so it may stand in a trace."""


def _withhold(*, data, **_):
    """Keeps structure, numbers, yes or no, and codes. All other text is replaced, because it can come from a private document."""
    if isinstance(data, dict):
        return {k: _withhold(data=v) for k, v in data.items()}
    if isinstance(data, list | tuple):
        return [_withhold(data=v) for v in data]
    return data if data is None or isinstance(data, bool | int | float | Code) else "[content withheld]"


_local = False
_silent: ContextVar[bool] = ContextVar("silent", default=False)


@contextmanager
def silent():
    """Nothing in this block goes to Langfuse. Usage rows are still written, so the cost of the block is counted. A search test uses it,
    because its queries are the words of the books, and a trace must never hold them."""
    token = _silent.set(True)
    try:
        yield
    finally:
        _silent.reset(token)


def keep_local(on: bool = True) -> None:
    """Nothing leaves this process for tracing, and no usage row is written. The MCP connector turns this on: it must
    send nothing outside, and a read-only database would refuse the row anyway."""
    global _local
    _local = on
    _langfuse.cache_clear()


@lru_cache
def _langfuse():
    s = settings()
    if _local or not (s.langfuse_public_key and s.langfuse_secret_key):
        return None
    from langfuse import Langfuse
    return Langfuse(public_key=s.langfuse_public_key, secret_key=s.langfuse_secret_key,
                    base_url=s.langfuse_base_url, mask=None if s.trace_content else _withhold, **({} if is_own(s.langfuse_base_url) else _noted(s)))


def _noted(s) -> dict:
    """For a Langfuse on somebody else's computer: each batch of spans and each score is noted in the egress log as it is sent."""
    import base64

    import httpx
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    from . import record
    rule, host = "LANGFUSE_BASE_URL names a computer outside", urlsplit(s.langfuse_base_url).hostname or ""

    class Exporter(OTLPSpanExporter):
        def export(self, spans):
            for x in spans:  # the id of a trace is the id of the question or search, so what was sent goes when that goes
                record.sent("trace_service", host, x.to_json(indent=None), rule, work=str(uuid.UUID(int=x.context.trace_id)))
            return super().export(spans)
    key = base64.b64encode(f"{s.langfuse_public_key}:{s.langfuse_secret_key}".encode()).decode()
    return {"httpx_client": httpx.Client(timeout=20, event_hooks=record.outgoing("trace_service", rule)),
            "span_exporter": Exporter(endpoint=s.langfuse_base_url.rstrip("/") + "/api/public/otel/v1/traces",
                                      headers={"Authorization": f"Basic {key}", "x-langfuse-public-key": s.langfuse_public_key, "x-langfuse-ingestion-version": "4"})}


def client():
    """The Langfuse client, or None when tracing is off."""
    return _langfuse()


class _Quiet:
    def update(self, **_):
        pass


_hidden: ContextVar[bool] = ContextVar("hidden", default=False)


@contextmanager
def withheld(on: bool = True):
    """No text of what runs inside reaches a trace, also when TRACE_CONTENT is on. For what a reader says about themselves, such as a reply in an interview."""
    before = _hidden.get()
    _hidden.set(on or before)
    try:
        yield
    finally:
        _hidden.set(before)


class _Masked:
    """A span that keeps the numbers and the codes and drops the text."""
    def __init__(self, s):
        self.s = s

    def update(self, **kw):
        self.s.update(**{k: _withhold(data=v) if k in ("input", "output", "metadata") else v for k, v in kw.items()})


@contextmanager
def span(name: str, as_type: str = "span", **kw):
    lf = None if _silent.get() else _langfuse()
    if lf is None:
        yield _Quiet()
        return
    if hidden := _hidden.get():
        kw = {k: _withhold(data=v) if k in ("input", "output", "metadata") else v for k, v in kw.items()}
    stopped = None
    with lf.start_as_current_observation(name=name, as_type=as_type, **kw) as s:
        try:
            yield _Masked(s) if hidden else s
        except Expected as e:
            s.update(status_message=f"stopped early: {type(e).__name__}")
            stopped = e  # raised again once the span is closed, so it does not count as an error
    if stopped:
        raise stopped


def is_local() -> bool:
    """Whether this is the MCP connector, which sends nothing outside and never writes to the database."""
    return _local


def reader() -> str | None:
    """The reader that the code running now works for, or None."""
    return (_use.get() or ("", None))[1]


def trace_id() -> str | None:
    """The trace id that Langfuse shows for the code running now. It is the run id without dashes, when Langfuse is on."""
    return _current()


def _current() -> str | None:
    """The id of the trace this code runs in. The client's own function warns when there is none, which is normal here."""
    from opentelemetry.trace import get_current_span
    c = get_current_span().get_span_context()
    return f"{c.trace_id:032x}" if c.is_valid else None


@contextmanager
def trace(name: str, as_type: str = "chain", id: str | None = None, user: str | None = None, session: str | None = None, **kw):
    """One run of one feature. Inside another run it is a step of that run. A given id links the trace to its row in Postgres."""
    first = (before := _use.get()) is None  # not asked of OpenTelemetry: the web framework opens a span of its own for each request
    if first:
        test = user == "eval" or name.startswith("eval")
        feature = "eval" if test else "reading" if name.startswith("ingest") else FEATURES.get(name, "other")
        _use.set((feature, None if test else user))
    try:
        with _trace(name, as_type, id, user, session, first, **kw) as s:
            yield s
    finally:
        _use.set(before)  # set, not reset: a stream can end in another context than it began in


@contextmanager
def _trace(name: str, as_type: str, id: str | None, user: str | None, session: str | None, first: bool, **kw):
    lf = None if _silent.get() else _langfuse()
    if lf is None or not first:
        with span(name, as_type, **kw) as s:
            yield s
        return
    from langfuse import propagate_attributes
    who = hashlib.sha256(user.encode()).hexdigest()[:12] if user else None  # a reader is an email address, which stays here
    where = "eval" if user == "eval" or name.startswith("eval") else None  # so test questions never count as use
    with propagate_attributes(user_id=who, session_id=session, trace_name=name, environment=where), \
            span(name, as_type, trace_context={"trace_id": (uuid.UUID(id) if id else uuid.uuid4()).hex}, **kw) as s:
        yield s


def _sizes(out: dict | None) -> dict:
    """What a node produced, as counts. A whole book or a page image has no place in a trace."""
    return {k: v if v is None or isinstance(v, bool | int | float) else len(v) for k, v in (out or {}).items()
            if v is None or isinstance(v, bool | int | float) or hasattr(v, "__len__")}


def step(node: Callable, as_type: str = "span") -> Callable:
    """Makes a graph node visible as a span with its own name."""
    @wraps(node)
    def run(state):
        with span(node.__name__, as_type) as s:
            out = node(state)
            s.update(output=_sizes(out))
            return out
    return run


def note(**facts) -> None:
    """Adds facts to the step that runs now. Words among them have to be a `Code`."""
    if (lf := _langfuse()) and _current():
        lf.update_current_span(metadata=facts)


def score(name: str, value: float | bool | str, trace_id: str | None = None, once: bool = False) -> None:
    """A measurement of quality, on the current trace or on the run with this id. With `once`, a later value replaces this one."""
    if (lf := _langfuse()) and value is not None and (id := uuid.UUID(trace_id).hex if trace_id else _current()):
        kind = "CATEGORICAL" if isinstance(value, str) else "BOOLEAN" if isinstance(value, bool) else "NUMERIC"
        lf.create_score(name=name, value=value if isinstance(value, str) else float(value), data_type=kind, trace_id=id, **({"score_id": f"{id}-{name}"} if once else {}))


@lru_cache
def is_own(address: str) -> bool:
    """Whether a model behind this address runs on the owner's own computers, where a call costs nothing. No address: inside this program."""
    host = (urlsplit(address).hostname or "") if address else ""
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10")  # the second is what Tailscale gives out
    except ValueError:
        return "." not in host or host.endswith((".local", ".internal", ".ts.net"))


def _within_budget(model: str, own: bool) -> None:
    """Refuses a call that costs money when this month's budget is spent and the owner chose to stop there."""
    if not _local and db.one("""SELECT 1 AS x FROM app_state WHERE key='ai_budget' AND (value->>'stop')::boolean AND (NOT %s OR EXISTS (SELECT 1 FROM price_at(%s, now())))
            AND (SELECT coalesce(sum(cost_usd), 0) FROM model_calls WHERE created_at >= date_trunc('month', now())) >= (value->>'usd')::numeric""", (own, model)):
        raise errors.AppError("BUDGET_REACHED")


@contextmanager
def model_call(purpose: str, model: str, kind: str = "generation", input=None, address: str | None = None):
    """Times a model call and records tokens. The caller fills usage['in'] and usage['out'].
    usage['cached'] is the part of 'in' that the service had seen before, and usage['thinking'] the part of 'out' that nobody reads.
    usage['problem'] says why an answer could not be used, in names of fields and never in text. Such a call counts as failed.
    `address` is where the model answers, when that is not MODEL_BASE_URL. An empty one means inside this program."""
    own = settings().model_provider == "offline" or is_own(settings().model_base_url if address is None else address)
    _within_budget(model, own)
    feature, user = _use.get() or (BY_PURPOSE.get(purpose, "other"), None)
    usage = {"in": 0, "out": 0, "cached": 0, "thinking": 0, "output": None, "problem": None}
    start, ok = time.perf_counter(), True
    with span(purpose, kind, model=model, input=input, version=prompts.label(purpose) if purpose in prompts.CURRENT else None) as s:
        try:
            yield usage
        except Exception as e:
            ok = False
            if not isinstance(e, InterruptedError):  # the reader left: that is not a model failure
                _log.warning("model.failed", exc=e, purpose=purpose, model=model, code=errors.classify(e).code,
                             ms=int((time.perf_counter() - start) * 1000))
            raise
        finally:
            ms = int((time.perf_counter() - start) * 1000)
            s.update(output=usage["output"], usage_details={"input": usage["in"], "output": usage["out"], "cached": usage["cached"], "thinking": usage["thinking"]})
            if usage["problem"]:
                ok = False
                _log.warning("model.unusable_answer", purpose=purpose, model=model, ms=ms)
                s.update(level="WARNING", status_message=f"unusable answer. {usage['problem']}")
            if not _local:
                try:  # a usage row that can not be written must not hide the error that is already on its way
                    # A price wins over "own", because a program on this computer may pass the call on to a paid service.
                    db.rows("""INSERT INTO model_calls (run_id, purpose, model, input_tokens, output_tokens, latency_ms, ok, feature, user_id, cached_tokens, thinking_tokens, own, price_id, cost_usd)
                        SELECT c.*, p.id, CASE WHEN p.id IS NOT NULL THEN call_cost(p, c.i, c.cached, c.o) WHEN c.own THEN 0 END
                        FROM (SELECT %s::uuid, %s::text, %s::text AS model, %s::int AS i, %s::int AS o, %s::int, %s::boolean, %s::text, %s::text, %s::int AS cached, %s::int, %s::boolean AS own) c
                        LEFT JOIN LATERAL price_at(c.model, now()) p ON true""",
                            (run_id.get(), purpose, model, usage["in"], usage["out"], ms, ok, feature, user, min(usage["cached"], usage["in"]), min(usage["thinking"], usage["out"]), own))
                except Exception as e:
                    _log.warning("model.usage_not_recorded", exc=e, purpose=purpose)


def flush() -> None:
    if lf := _langfuse():
        lf.flush()
