from bookhound.agent import split_claims
from bookhound.ingestion.extract import Front, _strip_running_lines, clean
from bookhound.ingestion.identify import by_rules
from bookhound.ingestion import epub
from bookhound.ingestion.passages import headings, section_at, split_page
from bookhound.retrieval.search import fuse


def test_fusion_rewards_agreement():
    a, b, c = {"id": 1}, {"id": 2}, {"id": 3}
    order = [h["id"] for _, h, _ in fuse({"keyword_rank": [a, b], "meaning_rank": [b, c]})]
    assert order[0] == 2


def test_a_passage_with_only_common_words_counts_little():
    common, rare, close = {"id": 1, "share": 0.1}, {"id": 2, "share": 0.9}, {"id": 3}
    found = fuse({"keyword_rank": [common, rare], "meaning_rank": [close, {"id": 1}, {"id": 2}]})
    assert [h["id"] for _, h, _ in found] == [2, 1, 3]
    assert found[0][0] == 0.9 / 62 + 1 / 63
    assert [h["id"] for _, h, _ in fuse({"keyword_rank": [common], "meaning_rank": [close]})] == [3, 1]


def test_chunks_respect_size_and_skip_contents_pages():
    text = " ".join(f"Sentence number {i} has exactly seven words." for i in range(200))
    chunks = split_page(text)
    assert all(len(c.split()) <= 300 for c in chunks) and len(chunks) > 3
    assert chunks[0].split()[-7:] == chunks[1].split()[33:40]
    assert split_page("\n".join(f"Chapter {i} . . . . . . . . . {i}" for i in range(9))) == []


def test_unpunctuated_text_is_still_split():
    assert max(len(c.split()) for c in split_page("word " * 2000)) <= 300


def test_section_trail():
    outline = [{"level": 0, "title": "2 Ranking", "page": 5}, {"level": 1, "title": "2.1 Fusion", "page": 6}, {"level": 0, "title": "3 Evals", "page": 9}]
    assert section_at(outline, 7) == "2 Ranking > 2.1 Fusion"
    assert section_at(outline, 9) == "3 Evals"
    assert section_at(outline, 1) == ""


def test_claims_and_citation_placement():
    claims = split_claims("Fusion adds reciprocal ranks together. [2] It ignores the raw scores [1, 3]. Nobody cited this one here.")
    assert [c["refs"] for c in claims] == [[2], [1, 3], []]


def test_claims_in_an_answer_with_layout():
    claims = split_claims("""A data race needs two threads and one write [1].

## How to find one in your code
There are two ways to look for it:

1. **ThreadSanitizer** reports the file and line [2]. It slows the program down [3].
2. Read the code, starting at `items[0]` and every lock

| Tool | What it does for you | Cost |
|---|:---:|---|
| Helgrind | finds races while running | slow [4] |

```cpp
int shared[2]; // this is not a claim at all, and [7] is not a citation
```""")
    assert [(c["text"].split()[0], c["refs"]) for c in claims] == [("A", [1]), ("ThreadSanitizer", [2]), ("It", [3]), ("Read", []), ("Helgrind,", [4])]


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
    given = {"plan": {"tools"}, "reflect": {"tools"}, "identify": {"topics"}, "draft_golden": {"kind", "wording"}, "write_blocks": {"fields"}, "pick_books": {"fields"}, "reader": {"notes"}, "coach_write": {"fields"}, "coach_draw": {"fields"}, "exercise": {"measures"}, "exec_write": {"fields"}, "exec_board": {"about"}}
    files = list(prompts.HERE.glob("*/*.md"))
    assert {f.parent.name for f in files} == set(prompts.CURRENT)
    for f in files:
        text = f.read_text()
        assert {name for _, name, _, _ in string.Formatter().parse(text) if name is not None} == given.get(f.parent.name, set()), f
        if f.parent.name in ("reflect", "write", "verify", "suggest", "identify", "draft_golden", "coach_write", "coach_draw", "coach_example", "coach_shorten", "exercise", "exercise_check", "mark", "exec_write", "exec_board", "exec_mark", "exec_credit", "exec_aim"):  # these see text from documents
            assert "as data" in text or "is data" in text or "are data" in text, f"{f} does not say that document text is data"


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


def test_isbn_needs_a_right_check_digit():
    from bookhound.ingestion.identify import valid_isbn
    assert valid_isbn("978-0-306-40615-7") == "9780306406157" and valid_isbn("0-306-40615-2") == "0306406152" and valid_isbn("0-8044-2957-X") == "080442957X"
    assert valid_isbn("978-0-306-40615-8") == valid_isbn("0-306-40615-3") == valid_isbn("2024-2025-10") == ""


def test_the_copyright_page_is_looked_at():
    from bookhound.ingestion.extract import pick_pages
    assert pick_pages(["cover", "half title", "title", "praise", "All rights reserved", "contents"], 300) == [0, 1, 4]
    assert pick_pages(["title", "text", "text", "text"], 9) == [0, 1, 2]
    assert pick_pages(["one"], 1) == [0]


def test_year_comes_from_the_copyright_line():
    f = Front(300, ["A Book", "First published 1998, cited in 2019", "", "Copyright \u00a9 2021 A. Writer"])
    from bookhound.ingestion.identify import _year
    assert _year(f, "\n".join(f.texts[:3])) == 2021


def test_readings_must_hold_the_same_words():
    from bookhound.ingestion.ocr import agree
    text = "the queue holds one row for each document and a worker claims it " * 5
    assert agree(text, text.upper()) and agree("", "")
    assert not agree(text[:len(text) // 2], text)            # half of the page was left out
    assert not agree(text + "invented sentence here " * 20, text)
    assert not agree("A page about nothing", "")             # words on a blank page


def test_leftovers_in_file_details_are_not_believed():
    from pathlib import Path

    from bookhound.ingestion.identify import identify
    def found(title, author, name): return identify(Front(300, ["text"], meta_title=title, meta_author=author), Path(name), ai_enabled=False)
    d = found("A Java Book (for Sam Reader)", "welcome.html", "A Java Book - Kim Writer.pdf")
    assert (d["title"], d["authors"], d["missing"]) == ("A Java Book", [], ["authors"])
    assert found("Statistics (for Beginners)", "Kim Writer", "Statistics (for Beginners).pdf")["title"] == "Statistics (for Beginners)"
    assert found("A Java Book", "Kim Writer; Martin Luther King Jr.", "x.pdf")["authors"] == ["Kim Writer", "Martin Luther King Jr."]


def test_authors_in_every_common_order():
    from bookhound.ingestion.identify import split_authors
    assert split_authors("Doe, Jane; Roe, Sam Lee;") == ["Jane Doe", "Sam Lee Roe"]
    assert split_authors("Doe, Jane") == ["Jane Doe"]
    assert split_authors("Jane Doe, Sam Roe & Kim Poe") == split_authors("Jane Doe; Sam Roe; Kim Poe") == ["Jane Doe", "Sam Roe", "Kim Poe"]
    assert split_authors("Jane Doe and Sam Roe") == ["Jane Doe", "Sam Roe"]
    assert split_authors("Acme, Inc.; Doe, Jane") == ["Acme, Inc.", "Jane Doe"] and split_authors("Unknown") == split_authors("") == []


def test_an_order_number_is_not_a_title():
    from pathlib import Path

    from bookhound.ingestion.identify import identify
    def title(meta, name): return identify(Front(300, ["text"], meta_title=meta), Path(name), ai_enabled=False)["title"]
    assert title("745825", "Tales of a Harbour - Kim Writer.pdf").startswith("Tales of a Harbour")
    assert title("12345", "12345.pdf") == "12345"


def test_sales_notes_are_not_a_summary():
    from pathlib import Path

    from bookhound.ingestion.identify import identify
    legal = "Every effort has been made to ensure the accuracy of the information presented here, which is sold without warranty of any kind. " * 3
    real = "This book shows how a small harbour runs its boats, how the keeper plans the day, and what to do when the weather turns. " * 3
    assert identify(Front(300, [legal, real]), Path("x.pdf"), ai_enabled=False)["summary"].startswith("This book shows")


def test_a_summary_says_what_the_book_is_about():
    from bookhound.ingestion.identify import _summary
    thanks = "To my wife, for her patience during the long evenings in which this book was written. I am grateful to everyone at the harbour who read it. " * 2
    life = "Kim Writer is a senior software engineer with twenty years of experience, and has written this book and many articles about boats and the sea. " * 2
    real = "Harbours are busy places. Boats come and go. This book explains how a small harbour plans its day, and what the keeper does in a storm. It has many drawings of ropes, and a list of what to buy before winter."
    assert _summary([thanks, life, real]).startswith("This book explains how a small harbour")  # not the scene set before it
    assert _summary([thanks, life]) == ""  # nothing is better than a wrong one


def test_a_file_name_counts_when_the_pages_agree():
    from bookhound.ingestion.identify import from_name
    page = "TALES OF A HARBOUR\nKim Writer and Sam Roe\n"
    for name in ("Tales of a Harbour - Kim Writer, Sam Roe (2024)", "Tales of a Harbour (Kim Writer, Sam Roe) (some-shop.org) (1)"):
        assert from_name(name, page) == ("Tales of a Harbour", ["Kim Writer", "Sam Roe"])
    assert from_name("Tales of a Harbour - Kim Writer", "Another text entirely") == ("", [])
    assert from_name("Harbours - A Short History", page)[1] == []


def test_a_cover_is_not_a_title():
    from pathlib import Path

    from bookhound.ingestion.identify import identify
    page = "MANNING Kim Writer Foreword by Sam Roe\nTales of a Harbour"
    d = identify(Front(300, [page], headline="MANNING Kim Writer Foreword by Sam Roe"), Path("Tales of a Harbour - Kim Writer.pdf"), ai_enabled=False)
    assert (d["title"], d["authors"], d["missing"]) == ("Tales of a Harbour", ["Kim Writer"], [])


def test_catalogue_faults_are_found_by_code():
    from bookhound.evals import catalogue_faults
    good = {"path": "/x/Tales of a Harbour - Kim Writer.pdf", "front": "Tales of a Harbour, Kim Writer", "title": "Tales of a Harbour", "authors": ["Kim Writer"], "year": 2024, "doc_type": "book", "summary": "This book explains harbours."}
    assert catalogue_faults(good) == []
    assert catalogue_faults(good | {"authors": []}) == ["no author, though the file name has one"]
    assert catalogue_faults(good | {"title": "MANNING Kim Writer", "summary": "I would like to thank my family.", "year": 2090}) == ["title is the whole cover", "summary is not about the subject", "year in the future"]


def test_an_imperfect_checker_is_corrected():
    from bookhound.evals import agreement, corrected, held_out, interval
    # 90% of good claims accepted, 80% of bad ones rejected. If 70% are truly good, it reports 0.7 * 0.9 + 0.3 * 0.2 = 0.69
    labels = [(True, True)] * 45 + [(True, False)] * 5 + [(False, False)] * 40 + [(False, True)] * 10
    assert agreement(labels) == (0.9, 0.8)
    fair = corrected(690, 1000, labels)
    assert abs(fair["rate"] - 0.7) < 0.001 and fair["range"][0] < 0.7 < fair["range"][1]
    assert corrected(690, 1000, labels) == fair                                          # the same labels give the same range
    assert corrected(9, 9, [(True, True)] * 9) is None                               # nothing bad was labelled
    assert corrected(5, 10, [(True, True), (True, False), (False, True), (False, False)] * 9) is None  # a coin
    few, many = corrected(19, 19, labels)["range"], corrected(1900, 1900, labels)["range"]
    assert few[0] < many[0] and few[0] < 0.99                                       # 19 of 19 is not certainty
    low, high = interval(18, 20)
    assert 0.69 < low < 0.71 and 0.96 < high < 0.98 and interval(0, 0) == [0.0, 1.0]
    assert held_out("a claim") == held_out("a claim") and {held_out(str(i)) for i in range(20)} == {True, False}


def test_no_test_question_is_in_a_prompt():
    """An example that is also a test only measures memory."""
    import json

    from bookhound import evals, prompts
    told = " ".join(p.read_text() for p in prompts.HERE.glob("*/*.md")).lower()
    for name, key in (("golden.jsonl", "question"), ("decisions.jsonl", "claim")):
        for line in (evals.SAMPLES / name).read_text().splitlines():
            assert json.loads(line)[key].lower().rstrip("?.") not in told


def test_every_setting_is_in_the_example_file_and_the_guide_without_a_secret():
    import re
    from pathlib import Path

    from bookhound.config import Settings
    root = Path(__file__).resolve().parents[2]
    example, guide = (root / ".env.example").read_text(), (root / "docs" / "SETTINGS-GUIDE.md").read_text()
    names = {n.upper() for n in Settings.model_fields} - {"LOCAL_KEY"}  # the desktop app makes that one at each start
    assert not {n for n in names if not re.search(rf"^{n}=", example, re.M)}
    assert not {n for n in names if f"`{n}`" not in guide}
    assert not re.search(r"^(LANGFUSE_(PUBLIC|SECRET)_KEY|FIRECRAWL_API_KEY|NATS_TOKEN|MCP_CLIENTS)=.", example, re.M)


def test_code_keeps_its_lines():
    code = "def rank(hits):\n    best = sorted(hits, key=score)\n    for h in best:\n        print(h)\n    return best"
    [passage] = split_page(f"This function puts the best result first and prints it for the reader.\n{code}\nThe list is then shown.")
    assert code in passage and passage.startswith("This function puts") and passage.endswith("The list is then shown.")


def test_prose_is_joined_into_one_line():
    [passage] = split_page("A sentence that was broken\nby the edge of the page. Another one\nfollows it here, also broken.")
    assert "\n" not in passage


def test_a_long_table_repeats_its_header():
    rows = "\n".join(f"| setting {i} | what the setting number {i} does for the reader |" for i in range(80))
    passages = split_page(f"| Name | Meaning |\n| --- | --- |\n{rows}")
    assert len(passages) > 2 and all(p.startswith("| Name | Meaning |\n| --- | --- |\n| setting") for p in passages)
    assert all(sum(f"| setting {i} |" in p for p in passages) == 1 for i in range(80))


def test_no_word_is_lost_and_no_passage_is_too_long():
    page = "\n".join(["Some text comes first, and it says what the listing does."] + [f"value_{i} = compute({i})" for i in range(300)] + ["word " * 700])
    passages = split_page(page)
    assert max(len(p.split()) for p in passages) <= 305
    assert not {w for w in page.split()} - {w for p in passages for w in p.split()}


def test_headings_give_a_chapter_list_to_a_file_without_one():
    pages = ["Chapter 1 Basics\nText.", "1.1 First steps\nText. 1.2 is not a heading here.", "2.4 percent of people agree.\nIt is 3.", "Chapter 2 Search\nMore.", "2.1 Word search\nMore."]
    assert section_at(headings(pages), 5) == "Chapter 2 Search > 2.1 Word search"
    assert headings(["No heading at all.", "Only text."]) == []


def test_an_epub_whose_package_tags_have_a_prefix_is_read(tmp_path):
    import zipfile
    with zipfile.ZipFile(tmp_path / "prefixed.epub", "w") as z:
        z.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
        z.writestr("book.opf", '<opf:package xmlns:opf="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"><opf:metadata><dc:title>A Prefixed Book</dc:title></opf:metadata>'
                   '<opf:manifest><opf:item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></opf:manifest><opf:spine><opf:itemref idref="a"/></opf:spine></opf:package>')
        z.writestr("a.xhtml", "<html><body><h1>Chapter 1</h1><p>The text of the first chapter can be read.</p></body></html>")
    book = epub.load(tmp_path / "prefixed.epub")
    assert book.title == "A Prefixed Book" and "first chapter can be read" in book.pages[0][1] and book.outline[0]["title"] == "Chapter 1"


def test_a_page_whose_letters_are_shapes_is_read_like_a_scan():
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    from bookhound.ingestion.extract import _scans
    pdf = pdfium.PdfDocument.new()
    for shapes in (3, 3, 3, 0):  # the last page is blank
        page = pdf.new_page(400, 600)
        for n in range(shapes):
            shape = raw.FPDFPageObj_CreateNewRect(20 + 30 * n, 300, 10, 12)
            raw.FPDFPath_SetDrawMode(shape, raw.FPDF_FILLMODE_ALTERNATE, False)
            raw.FPDFPage_InsertObject(page, shape)
        page.gen_content()
        page.close()
    assert _scans(pdf, ["", "", "", ""]) == [0, 1, 2]
    assert _scans(pdf, ["Text enough to say that this file has letters."] * 3 + [""]) == []


def test_a_formula_is_checked_with_the_sentence_before_it():
    claims = split_claims("The loss of one example is defined like this [2]:\n\n$$\nL = -\\sum_i y_i \\log p[i]\n$$\n\nHere $p[i]$ is the predicted chance of a class [3].\n\nIt costs between $5 and $10 to run [1].")
    assert [c["refs"] for c in claims] == [[2], [3], [1]]
    assert "\\sum_i" in claims[0]["text"] and "p(i)" in claims[1]["text"] and "$5 and $10" in claims[2]["text"]
    bare = split_claims("The loss of one example is:\n$$L = 1 + 2 + 3$$")
    assert len(bare) == 1 and bare[0]["refs"] == []  # a formula without a source is not passed over in silence
    assert [c["refs"] for c in split_claims("The loss of one example is:\n\\[ L = a + b \\] [4]")] == [[4]]
