"""One tracing helper. Langfuse gets the trace when configured, Postgres always gets the usage row.

Every AI feature is a LangGraph graph. `trace` opens one trace for a run of a graph, `step` makes a span of each node,
and `model_call` makes a generation of each call to a model, so a trace has the same shape as the graph.
"""
import hashlib
import time
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache, wraps

from . import db
from .config import settings

run_id: ContextVar[str | None] = ContextVar("run_id", default=None)


class Expected(Exception):
    """An early stop that is part of normal work. It ends the run without marking its trace as an error."""


def _withhold(*, data, **_):
    """Keeps structure, numbers and yes or no. All text is replaced, because it can come from a private document."""
    if isinstance(data, dict):
        return {k: _withhold(data=v) for k, v in data.items()}
    if isinstance(data, list | tuple):
        return [_withhold(data=v) for v in data]
    return data if data is None or isinstance(data, bool | int | float) else "[content withheld]"


@lru_cache
def _langfuse():
    s = settings()
    if not (s.langfuse_public_key and s.langfuse_secret_key):
        return None
    from langfuse import Langfuse
    return Langfuse(public_key=s.langfuse_public_key, secret_key=s.langfuse_secret_key,
                    base_url=s.langfuse_base_url, mask=None if s.trace_content else _withhold)


class _Quiet:
    def update(self, **_):
        pass


@contextmanager
def span(name: str, as_type: str = "span", **kw):
    lf = _langfuse()
    if lf is None:
        yield _Quiet()
        return
    stopped = None
    with lf.start_as_current_observation(name=name, as_type=as_type, **kw) as s:
        try:
            yield s
        except Expected as e:
            s.update(status_message=f"stopped early: {type(e).__name__}")
            stopped = e  # raised again once the span is closed, so it does not count as an error
    if stopped:
        raise stopped


def _current() -> str | None:
    """The id of the trace this code runs in. The client's own function warns when there is none, which is normal here."""
    from opentelemetry.trace import get_current_span
    c = get_current_span().get_span_context()
    return f"{c.trace_id:032x}" if c.is_valid else None


@contextmanager
def trace(name: str, as_type: str = "chain", id: str | None = None, user: str | None = None, session: str | None = None, **kw):
    """One run of one feature. Inside another run it is a step of that run. A given id links the trace to its row in Postgres."""
    lf = _langfuse()
    if lf is None or _current():
        with span(name, as_type, **kw) as s:
            yield s
        return
    from langfuse import propagate_attributes
    who = hashlib.sha256(user.encode()).hexdigest()[:12] if user else None  # a reader is an email address, which stays here
    with propagate_attributes(user_id=who, session_id=session, trace_name=name), \
            span(name, as_type, **({"trace_context": {"trace_id": uuid.UUID(id).hex}} if id else {}), **kw) as s:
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


def score(name: str, value: float | bool, trace_id: str | None = None) -> None:
    """A measurement of quality, on the current trace or on the run with this id."""
    if (lf := _langfuse()) and value is not None and (id := uuid.UUID(trace_id).hex if trace_id else _current()):
        lf.create_score(name=name, value=float(value), data_type="BOOLEAN" if isinstance(value, bool) else "NUMERIC", trace_id=id)


@contextmanager
def model_call(purpose: str, model: str, kind: str = "generation", input=None):
    """Times a model call and records tokens. The caller fills usage['in'] and usage['out']."""
    usage = {"in": 0, "out": 0, "output": None}
    start, ok = time.perf_counter(), True
    with span(purpose, kind, model=model, input=input) as s:
        try:
            yield usage
        except Exception:
            ok = False
            raise
        finally:
            ms = int((time.perf_counter() - start) * 1000)
            s.update(output=usage["output"], usage_details={"input": usage["in"], "output": usage["out"]})
            db.rows("INSERT INTO model_calls (run_id, purpose, model, input_tokens, output_tokens, latency_ms, ok) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s)", (run_id.get(), purpose, model, usage["in"], usage["out"], ms, ok))


def flush() -> None:
    if lf := _langfuse():
        lf.flush()
