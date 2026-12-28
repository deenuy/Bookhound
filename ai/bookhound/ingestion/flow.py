"""The picture of the pipeline: one flow, with every decision and both ways out of it.

LangGraph can draw a graph, but not say why a way is taken, that one graph runs inside another, or that a queue stands between two phases. So the
words and the places are here, and `check` compares them with the compiled graphs. A way that is added, removed or turned round without
its picture fails a test. The places are the middle of each shape, on a sheet of SIZE.
"""
from ..config import settings
from . import identify, ingest

SIZE = (1140, 962)

# id: (kind, x, y, words, what it does or decides). A step has the name of its node, and a model is a step that calls one.
NODES = {
    "new": ("start", 90, 122, "New file", "Found in a watched folder or uploaded. The same content twice is one document."),
    "read_first_pages": ("step", 226, 122, "Read first pages", "The first ten pages, the cover and the table of contents."),
    "rules": ("step", 382, 122, "Rules", "Title, authors, year, ISBN and kind from the file and its text. No model."),
    "sure": ("choice", 532, 122, "Sure what\nit is?", f"after_rules: the rules give a confidence, and the limit is {identify.CONFIDENT}. Without AI, the answer of the rules stands."),
    "decide_type": ("model", 688, 122, "Decide the kind", "A small model that only chooses between kinds."),
    "complete": ("choice", 846, 122, "Sure and\ncomplete?", "after_decide: still unsure, or a title or an author is missing."),
    "look": ("model", 1010, 122, "Look at the pages", "A vision model reads the cover, the title page and the copyright page. It fills gaps, and decides the kind only when nothing else could."),
    "ai": ("choice", 1010, 268, "AI allowed?", "after_identity: a collection can opt out of AI. Then no step that calls a model can be reached."),
    "embed_summary": ("model", 812, 268, "Vector of the book", "For suggestions and for finding a book by its subject."),
    "save_catalogue": ("step", 600, 268, "Save entry, cover", "The book can be found from now on. A correction by the reader is never overwritten."),
    "set_aside_copy": ("step", 376, 268, "Set copies aside", "The same edition in another file is moved away, never deleted. Only when the owner has set a folder for copies."),
    "identified": ("queue", 100, 268, "Queue\nidentified", "Postgres is the queue. Every new file gets its entry before any book is read in full."),
    "read_text_layer": ("step", 100, 480, "Read the text", "The text that the file holds. It is always tried before a model."),
    "scanned": ("choice", 254, 480, "Scanned\npages?", "after_text: a page that is a picture has no text of its own."),
    "read_scanned_pages": ("model", 424, 480, "Read the scans", "Page by page, and each is saved. What the vision model reads counts only when classical text recognition agrees."),
    "split_passages": ("step", 588, 480, "Split in passages", "Short pieces that keep their chapter and page, so that an answer can cite them."),
    "extracted": ("queue", 728, 480, "Queue\nread", "A book that was read goes first, so that one book is finished before the next is begun."),
    "ai_again": ("choice", 868, 480, "AI allowed?", "first_step: asked again, because the owner can change it at any time."),
    "embed_passages": ("model", 1040, 480, "Vectors", f"{ingest.EMBED_BATCH} passages in each round."),
    "left": ("choice", 1040, 610, "Passages\nleft?", "after_batch: the loop is in the graph, so every round has a trace and a stopped book goes on where it was."),
    "check_book": ("step", 868, 610, "Check the book", "Words, code, tables and vectors are counted against the pages. The results are scores in Langfuse."),
    "missing": ("choice", 660, 610, "Anything\nmissing?", "What is missing is kept with the book and shown to the reader."),
    "ready": ("ready", 440, 610, "Ready", "Can be searched and asked."),
    "gaps": ("gaps", 440, 678, "Ready, with gaps", "Can be searched and asked, and says what it lacks."),
    "error": ("start", 100, 808, "A step fails", "One bad file never stops the library."),
    "service": ("choice", 270, 808, "Service\ndown?", "The model or the database does not answer. That is not the fault of the book, so the try is not counted."),
    "third": ("choice", 470, 808, "Third try?", "A book gets three tries."),
    "failed": ("failed", 660, 808, "Failed", "With its reason and a cover, and it can be tried again."),
    "again": ("queue", 470, 916, "Queue\nsame phase", "Only the phase that failed is done again."),
}
# from, to, what is written on the way, and the corners between the two shapes. Without corners it is a straight line.
WAYS = [
    ("new", "read_first_pages", "", []), ("read_first_pages", "rules", "", []), ("rules", "sure", "", []),
    ("sure", "decide_type", "no", []), ("decide_type", "complete", "", []), ("complete", "look", "no", []),
    ("sure", "look", "yes, but the title or the author is missing", [(532, 72), (1010, 72)]),
    ("sure", "ai", "yes", [(532, 192), (1010, 192)]), ("complete", "ai", "yes", [(846, 192), (1010, 192)]), ("look", "ai", "", []),
    ("ai", "embed_summary", "yes", []), ("embed_summary", "save_catalogue", "", []), ("ai", "save_catalogue", "no", [(1010, 324), (600, 324)]),
    ("save_catalogue", "set_aside_copy", "", []), ("set_aside_copy", "identified", "", []), ("identified", "read_text_layer", "", [(15, 268), (15, 480)]),
    ("read_text_layer", "scanned", "", []), ("scanned", "read_scanned_pages", "yes", []), ("scanned", "split_passages", "no", [(254, 424), (588, 424)]),
    ("read_scanned_pages", "split_passages", "", []), ("split_passages", "extracted", "", []), ("extracted", "ai_again", "", []),
    ("ai_again", "embed_passages", "yes", []), ("ai_again", "check_book", "no", []), ("embed_passages", "left", "", []),
    ("left", "embed_passages", "yes", [(1125, 610), (1125, 480)]), ("left", "check_book", "no", []), ("check_book", "missing", "", []),
    ("missing", "ready", "no", []), ("missing", "gaps", "yes", [(660, 678)]),
    ("error", "service", "", []), ("service", "third", "no", []), ("third", "failed", "yes", []),
    ("third", "again", "no: after 20 seconds", []), ("service", "again", "yes: after 1 minute", [(270, 916)]),
]
FRAMES = [("1 Catalogue", "What is this book?", 0, 342), ("2 Full text", "What does every page say?", 358, 714), ("3 Recover", "What if a step fails?", 730, 962)]
AROUND = ("Around every step", ["A trace in Langfuse, with a score for each check", "A reader's question goes first: the pipeline steps aside", "A restart repeats one phase at most, and a scan no page", "A lease returns a lost book to the queue"], 766, 800)
INNER = ("identify_document", "Subgraph: Identify the book", 304, 50, 1094, 208)  # the graph that runs inside a step of the other, and the box around it


def check() -> set[tuple[str, str]]:
    """The ways that are in the picture and not in the compiled graphs, or the other way round. A decision is not a node there, and a queue, a new file
    or a result is the start or the end. Failures are handled around the graph, by run_stage, so they are left out."""
    outer, inner = (m.GRAPH.get_graph() for m in (ingest, identify))
    leave, enter = {e.source for e in inner.edges if e.target == "__end__"}, {e.target for e in inner.edges if e.source == "__start__"}
    runs = {(e.source, e.target) for e in inner.edges if e.source != "__start__" and e.target != "__end__"}
    for e in outer.edges:
        runs |= {(a, b) for a in (leave if e.source == INNER[0] else {e.source}) for b in (enter if e.target == INNER[0] else {e.target})}
    steps, around = {k for k, n in NODES.items() if n[0] in ("step", "model")}, {"error", "service", "third", "failed", "again"}

    def ends(node: str) -> set[str]:
        return {node} if node in steps else set().union(*(ends(b) for a, b, *_ in WAYS if a == node)) if NODES[node][0] == "choice" and node != "missing" else {"__end__"}
    drawn = {(a if a in steps else "__start__", b) for a, to, *_ in WAYS if a not in around and NODES[a][0] != "choice" for b in ends(to)}
    return runs ^ drawn


def picture() -> dict:
    s = settings()
    models = {"decide_type": s.decision_model, "look": s.vision_model, "embed_summary": s.embed_name, "embed_passages": s.embed_name, "read_scanned_pages": s.ocr_model}
    return {"size": SIZE, "nodes": [{"id": k, "kind": kind, "x": x, "y": y, "words": words, "about": about, "model": models.get(k) or None} for k, (kind, x, y, words, about) in NODES.items()],
            "ways": [{"from": a, "to": b, "words": words, "corners": corners} for a, b, words, corners in WAYS],
            "frames": [{"name": n, "asks": q, "top": top, "bottom": bottom} for n, q, top, bottom in FRAMES],
            "around": dict(zip(("words", "facts", "x", "y"), AROUND)), "inner": dict(zip(("id", "words", "left", "top", "right", "bottom"), INNER)), "files": ["ai/" + m.__name__.replace(".", "/") + ".py" for m in (ingest, identify)]}
