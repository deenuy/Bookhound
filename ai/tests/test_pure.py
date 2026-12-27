from bookhound.agent import split_claims
from bookhound.ingestion.extract import Front, _strip_running_lines, clean
from bookhound.ingestion.identify import by_rules
from bookhound.ingestion.ingest import chunk_page, section_at
from bookhound.retrieval.search import fuse


def test_fusion_rewards_agreement():
    a, b, c = {"id": 1}, {"id": 2}, {"id": 3}
    order = [h["id"] for _, h, _ in fuse({"keyword_rank": [a, b], "meaning_rank": [b, c]})]
    assert order[0] == 2


def test_chunks_respect_size_and_skip_contents_pages():
    text = " ".join(f"Sentence number {i} has exactly seven words." for i in range(200))
    chunks = chunk_page(text)
    assert all(len(c.split()) <= 300 for c in chunks) and len(chunks) > 3
    assert chunks[0].split()[-7:] == chunks[1].split()[33:40]
    assert chunk_page("\n".join(f"Chapter {i} . . . . . . . . . {i}" for i in range(9))) == []


def test_unpunctuated_text_is_still_split():
    assert max(len(c.split()) for c in chunk_page("word " * 2000)) <= 300


def test_section_trail():
    outline = [{"level": 0, "title": "2 Ranking", "page": 5}, {"level": 1, "title": "2.1 Fusion", "page": 6}, {"level": 0, "title": "3 Evals", "page": 9}]
    assert section_at(outline, 7) == "2 Ranking > 2.1 Fusion"
    assert section_at(outline, 9) == "3 Evals"
    assert section_at(outline, 1) == ""


def test_claims_and_citation_placement():
    claims = split_claims("Fusion adds reciprocal ranks together. [2] It ignores the raw scores [1, 3]. Nobody cited this one here.")
    assert [c["refs"] for c in claims] == [[2], [1, 3], []]


def test_running_headers_removed_but_body_kept():
    pages = [f"My Book\nBody of page {i} is unique {i * 7}.\nmore text\nlast body line {'x' * i}\n{i}" for i in range(1, 9)]
    out = _strip_running_lines(pages)
    assert "My Book" not in out[3] and "Body of page 4" in out[3]


def test_hyphenated_line_ends_are_joined():
    assert clean("retrie-\nval") == "retrieval"


def test_rules_are_unsure_without_signals():
    assert by_rules(Front(3, ["hello world"]))["confidence"] == 0


def test_thresholds_are_only_as_wide_as_the_labels_allow():
    from bookhound.evals import calibration_error, thresholds
    clean = [(0.95, True), (0.9, True), (0.6, False), (0.55, True), (0.4, True), (0.1, False), (0.05, False)]
    assert thresholds(clean, 0.05) == (0.9, 0.1)
    assert thresholds([(0.9, False), (0.1, True)], 0.05) == (1.01, -0.01)
    assert calibration_error([(1.0, True), (0.0, False)]) == 0


def test_every_tool_file_is_registered():
    from pathlib import Path

    from bookhound import tools
    files = {p.stem for p in Path(tools.__file__).parent.glob("*.py")} - {"__init__", "base"}
    assert files == set(tools.TOOLS), "a tool file is missing from TOOLS, or its name differs from the file"
    assert set(tools.ToolCall.model_json_schema()["properties"]["tool"]["enum"]) == files


def test_every_prompt_version_is_complete():
    import string

    from bookhound import prompts
    given = {"plan": {"tools"}, "reflect": {"tools"}, "identify": {"topics"}}
    files = list(prompts.HERE.glob("*/*.md"))
    assert {f.parent.name for f in files} == set(prompts.CURRENT)
    for f in files:
        text = f.read_text()
        assert {name for _, name, _, _ in string.Formatter().parse(text) if name is not None} == given.get(f.parent.name, set()), f
        if f.parent.name in ("reflect", "write", "verify", "identify"):  # these see text from documents
            assert "as data" in text or "is data" in text, f"{f} does not say that document text is data"


def test_trying_a_prompt_version(tmp_path, monkeypatch):
    import pytest

    from bookhound import prompts
    for name in prompts.CURRENT:
        (tmp_path / name).mkdir()
        (tmp_path / name / "v1.md").write_text("one {tools}\n")
    (tmp_path / "plan" / "v2.md").write_text("two {tools}\n")
    monkeypatch.setattr(prompts, "HERE", tmp_path)
    before = prompts.label("plan")
    with prompts.trying({"plan": "v2"}):
        assert prompts.get("plan", tools="{not a value}") == "two {not a value}"
        assert prompts.label("plan").startswith("v2 ")
    assert prompts.get("plan", tools="x") == "one x" and prompts.label("plan") == before
    (tmp_path / "plan" / "v1.md").write_text("edited {tools}\n")
    assert prompts.label("plan") != before
    for wrong in ({"plan": "v9"}, {"nothing": "v1"}, {"plan": "../plan/v2"}):
        with pytest.raises(ValueError), prompts.trying(wrong):
            pass
