"""Suggestions for a name or a title that was written with a slip. All names are invented."""
import pytest

from bookhound.agent import spelling
from bookhound.agent.authors import Catalogue

BOOKS = Catalogue([
    {"id": 1, "title": "Rivers of Data: A Field Guide", "authors": ["Orla Penhallow", "Tam Quist"]},
    {"id": 2, "title": "Harbour-Powered Search", "authors": ["Orla Penhallow", "Ivo T. Marrable"]},
    {"id": 3, "title": "Quiet Machines", "authors": ["Rohan Velde"]},
    {"id": 4, "title": "Loud Markets", "authors": ["Rohat Velde"]},
    {"id": 5, "title": "Designing Tide Tolerant Harbour Systems, Second Edition", "authors": ["Mira Corrigan (Tern University)"]},
    {"id": 6, "title": "Kubernetes", "authors": ["Ann Lee", "Penny Penhallow"]},
])


def pairs(text):
    return [(s["from"], s["to"], s["kind"]) for s in spelling.check(text, BOOKS)]


@pytest.mark.parametrize("text, wanted", [
    ("Does ranking belong to Harbour Poweres Search?", [("Harbour Poweres Search", "Harbour-Powered Search", "title")]),
    ("what does harbour powerd search say about ranking", [("harbour powerd search", "Harbour-Powered Search", "title")]),
    ("Summarise Quiet Machnes", [("Quiet Machnes", "Quiet Machines", "title")]),
    ("What does Orla Penhalow say about deltas?", [("Orla Penhalow", "Orla Penhallow", "person")]),
    ("What is orla penhalow's advice on deltas?", [("orla penhalow", "Orla Penhallow", "person")]),
    ("What does Penhalow say about deltas?", [("Penhalow", "Penhallow", "person")]),
    ("What does Ivo Marable say?", [("Ivo Marable", "Ivo T. Marrable", "person")]),
    ("What does Mira Corigan say?", [("Mira Corigan", "Mira Corrigan", "person")]),  # without the note in brackets
    ("Compare Orla Penhalow with Quiet Machnes", [("Orla Penhalow", "Orla Penhallow", "person"), ("Quiet Machnes", "Quiet Machines", "title")]),
    ("designing tide tolerant harbours systems, chapter 2", [("designing tide tolerant harbours systems", "Designing Tide Tolerant Harbour Systems", "title")]),
])
def test_a_slip_gets_the_words_of_the_catalogue(text, wanted):
    assert pairs(text) == wanted


@pytest.mark.parametrize("text", [
    "", "?", "What does Orla Penhallow say about deltas?", "Summarise Rivers of Data", "What does rohan velde say?",
    "What does Rohat Velde say?",              # both names exist, and neither is a slip of the other
    "How do quiet machanes work?",             # two small words are a subject
    "What is a harbour powered boat search?",  # other words in between
    "Which rivers carry data to the harbour?", "How does Kubernetes restart a pod?", "Is penhalow a place?",
    "Quiet. Machnes",                          # two sentences
])
def test_nothing_is_suggested_without_a_slip(text):
    assert pairs(text) == []


def test_at_most_five_and_a_long_text_is_quick():
    import time
    many = " and ".join(["Quiet Machnes"] * 12)
    start = time.perf_counter()
    assert len(spelling.check(many, BOOKS)) == 5
    big = Catalogue([{"id": i, "title": f"Volume {i} of the Tide Tables for Harbour {i % 97}", "authors": [f"Aname{i} Bname{i}"]} for i in range(3000)])
    spelling.check("Which harbour has the highest tide tables in the volume? " * 30, big)
    assert time.perf_counter() - start < 2


def test_only_what_the_reader_may_ask_about_is_suggested():
    """The route uses the catalogue of questions, which leaves out hidden collections and those that opted out of AI."""
    import inspect
    from bookhound import server
    assert "for_ai=True" in inspect.getsource(server.check_names)
