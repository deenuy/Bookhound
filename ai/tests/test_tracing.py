"""Every AI feature is a graph, and every run of a graph is one trace. Spans are collected in memory, nothing is sent."""
import json
from functools import lru_cache

import pytest
from langfuse import Langfuse
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from bookhound import db, tracing
from bookhound.agent import ask
from bookhound.ingestion import ingest
from bookhound.retrieval import recommend
from bookhound.retrieval.search import Scope, search_passages


@lru_cache  # the client keeps one connection for each key, so each mode has one collector
def collector(content: bool):
    return Traces(content)


class Traces:
    def __init__(self, content: bool):
        self.out = InMemorySpanExporter()
        self.scores = []
        self.lf = Langfuse(public_key=f"pk-test-{content}", secret_key="sk-test", base_url="http://127.0.0.1:9", span_exporter=self.out,
                           tracer_provider=TracerProvider(), mask=None if content else tracing._withhold)
        self.lf.create_score = lambda **kw: self.scores.append(kw)

    def spans(self):
        self.lf._resources.tracer_provider.force_flush()
        return self.out.get_finished_spans()

    def names(self):
        return [s.name for s in self.spans()]

    def text(self):
        return json.dumps([[s.name, dict(s.attributes)] for s in self.spans()], default=str)


@pytest.fixture(params=[False, True], ids=["text withheld", "text kept"])
def traces(library, monkeypatch, request):
    t = collector(request.param)
    t.content = request.param
    t.scores.clear()
    monkeypatch.setattr(tracing, "_langfuse", lambda: t.lf)
    t.out.clear()
    return t


def test_an_answer_is_one_trace_with_every_step(traces):
    r = ask("Why does reciprocal rank fusion use ranks instead of scores?", Scope("reader@example.org"))
    assert {"ask", "plan", "act", "write", "verify", "search", "by_words", "by_meaning", "combine", "explain", "embed_query"} <= set(traces.names())
    assert {f"{s.context.trace_id:032x}" for s in traces.spans()} == {r["id"].replace("-", "")}  # the same id as the row in Postgres
    assert {s["name"] for s in traces.scores} >= {"answered", "statements supported"}
    assert "reader@example.org" not in traces.text()
    assert ("reciprocal rank" in traces.text()) == traces.content


def test_every_stage_of_a_book_is_traced(traces, tmp_path):
    (tmp_path / "harbour.md").write_text("# Harbour log\n\n" + "The keeper wrote the weather down every morning. " * 400)
    ingest.add_documents(tmp_path)
    ingest.process_documents()
    d = db.one("SELECT id, stage FROM documents WHERE starts_with(path, %s)", (str(tmp_path),))
    names = traces.names()
    assert d["stage"] == "ready" and {"ingest: identify", "ingest: extract", "ingest: embed"} <= set(names)
    assert {"read_first_pages", "identify_document", "rules", "embed_summary", "save_catalogue", "read_all_pages", "split_passages", "embed_passages"} <= set(names)
    assert {s.attributes.get("session.id") for s in traces.spans()} == {f"document {d['id']}"}  # a book's stages are read together
    assert "The keeper wrote" not in traces.text() or traces.content
    db.rows("DELETE FROM documents WHERE id=%s", (d["id"],))


def test_a_collection_that_opted_out_leaves_no_text_in_a_trace(traces, tmp_path):
    (tmp_path / "sealed.md").write_text("# Sealed matter Quillfeather\n\n" + "Nobody else may read this. " * 60)
    db.rows("INSERT INTO collections (name, ai_enabled) VALUES ('Sealed traces', false) ON CONFLICT DO NOTHING")
    ingest.add_documents(tmp_path, "Sealed traces")
    ingest.process_documents()
    assert "ingest: extract" in traces.names() and "embed" not in traces.names()
    assert "Quillfeather" not in traces.text() and "Nobody else" not in traces.text()
    db.rows("DELETE FROM documents WHERE collection='Sealed traces'")


def test_recommendations_are_one_trace(traces):
    recommend.recommend("me", 5)
    assert {"recommend", "interests", "by_content", "by_session", "by_answers", "by_clicks", "by_novelty", "rank", "pick"} == set(traces.names())


def test_giving_way_is_not_an_error_and_a_failure_is(traces):
    with pytest.raises(ingest.Yielded), tracing.trace("pause"):
        raise ingest.Yielded
    with pytest.raises(ValueError), tracing.trace("broken"):
        raise ValueError("bad file")
    assert {s.name: s.status.status_code.name == "ERROR" for s in traces.spans()} == {"pause": False, "broken": True}


def test_search_runs_only_the_retriever_it_needs(traces):
    search_passages('"rank fusion"', Scope("me"))
    assert "by_words" in traces.names() and "by_meaning" not in traces.names()
