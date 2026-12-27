"""One tracing helper. Langfuse gets the trace when configured, Postgres always gets the usage row."""
import time
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache

from . import db
from .config import settings

run_id: ContextVar[str | None] = ContextVar("run_id", default=None)


@lru_cache
def _langfuse():
    s = settings()
    if not (s.langfuse_public_key and s.langfuse_secret_key):
        return None
    from langfuse import Langfuse
    mask = None if s.trace_content else (lambda *, data, **_: "[content withheld]")
    return Langfuse(public_key=s.langfuse_public_key, secret_key=s.langfuse_secret_key,
                    base_url=s.langfuse_base_url, mask=mask)


class _Quiet:
    def update(self, **_):
        pass


@contextmanager
def span(name: str, as_type: str = "span", **kw):
    lf = _langfuse()
    if lf is None:
        yield _Quiet()
        return
    with lf.start_as_current_observation(name=name, as_type=as_type, **kw) as s:
        yield s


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
