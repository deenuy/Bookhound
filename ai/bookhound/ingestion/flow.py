"""The picture of the pipeline: one flow, with every decision and both ways out of it.

LangGraph can draw a graph, but not say why a way is taken, that one graph runs inside another, or that a queue stands between two phases. So the
words and the places are here, and `check` compares them with the compiled graphs. A way that is added, removed or turned round without
its picture fails a test. The places are the middle of each shape, on a sheet of SIZE.
"""
from ..config import settings
from . import identify, ingest, ocr

SIZE = (1160, 1752)

# id: (kind, x, y, words, what it does or decides). A step has the name of its node, and a model is a step that calls one.
NODES = {
    "new": ("start", 70, 172, "New file", "Found in a watched folder or uploaded. The same content twice is one document."),
    "read_first_pages": ("step", 234, 172, "Read first pages", "The first ten pages, the cover and the table of contents. pypdfium2 reads a PDF, and BeautifulSoup the pages of an EPUB."),
    "rules": ("step", 454, 172, "Rules", "Title, authors, year, ISBN and kind from the file and its text. No model."),
    "sure": ("choice", 638, 172, "Sure what\nit is?", f"after_rules: the rules give a confidence, and the limit is {identify.CONFIDENT}. Without AI, the answer of the rules stands."),
    "decide_type": ("model", 822, 172, "Decide the kind", "A small model that only chooses between kinds."),
    "complete": ("choice", 1006, 172, "Sure and\ncomplete?", "after_decide: still unsure, or a title or an author is missing."),
    "look": ("model", 985, 316, "Look at the pages", "A vision model reads the cover, the title page and the copyright page. It fills gaps, and decides the kind only when nothing else could. Its answer has to fit a Pydantic model."),
    "ai": ("choice", 234, 316, "AI allowed?", "after_identity: a collection can opt out of AI. Then no step that calls a model can be reached."),
    "embed_summary": ("model", 234, 462, "Vector of the book", "For suggestions and for finding a book by its subject. The next step stores it."),
    "save_catalogue": ("step", 474, 462, "Save entry, cover", "The book can be found from now on. A correction by the reader is never overwritten."),
    "set_aside_copy": ("step", 714, 462, "Set copies aside", "The same edition in another file is moved away, never deleted. Only when the owner has set a folder for copies."),
    "identified": ("queue", 950, 462, "Queue: identified", "Postgres is the queue, with SKIP LOCKED and a lease. Every new file gets its entry before any book is read in full."),
    "read_text_layer": ("step", 114, 716, "Read the text", "The text that the file holds. It is always tried before a model."),
    "scanned": ("choice", 292, 716, "Scanned\npages?", "after_text: a page that is a picture has no text of its own."),
    "read_scanned_pages": ("model", 478, 716, "Read the scans", "Page by page, and each is saved. What the vision model reads counts only when classical text recognition agrees."),
    "split_passages": ("step", 686, 716, "Split in passages", "Short pieces that keep their chapter and page, so that an answer can cite them."),
    "extracted": ("queue", 876, 716, "Queue: read", "A book that was read goes first, so that one book is finished before the next is begun."),
    "ai_again": ("choice", 1040, 716, "AI allowed?", "first_step: asked again, because the owner can change it at any time."),
    "embed_passages": ("model", 1040, 880, "Vectors", f"{ingest.EMBED_BATCH} passages in each round. The column has an HNSW index of pgvector, built after the first load."),
    "left": ("choice", 846, 880, "Passages\nleft?", "after_batch: the loop is in the graph, so every round has a trace and a stopped book goes on where it was."),
    "check_book": ("step", 650, 880, "Check the book", "Words, code, tables and vectors are counted against the pages. The results are scores in Langfuse."),
    "missing": ("choice", 456, 880, "Anything\nmissing?", "What is missing is kept with the book and shown to the reader."),
    "ready": ("ready", 266, 880, "Ready", "Can be searched and asked, and a notification says so."),
    "gaps": ("gaps", 266, 964, "Ready, with gaps", "Can be searched and asked, and says what it lacks."),
    "error": ("start", 70, 1140, "A step fails", "One bad file never stops the library."),
    "service": ("choice", 250, 1140, "Service\ndown?", "The model or the database does not answer. That is not the fault of the book, so the try is not counted."),
    "third": ("choice", 440, 1140, "Third try?", "A book gets three tries."),
    "failed": ("failed", 650, 1140, "Failed", "With its reason and a cover, and it can be tried again."),
    "again": ("queue", 440, 1246, "Queue: same phase", "Only the phase that failed is done again."),
    "run": ("start", 70, 1424, "A graph runs", "Every AI feature is a LangGraph graph: ingestion, search, answers, suggestions. All of them are traced in the same way."),
    "trace": ("step", 256, 1424, "Trace the run", "One trace for a run, a span for each node, and a generation for each call to a model with its tokens and time. All stages of a book share a session. Text is withheld, because it can come from a private document."),
    "score": ("step", 486, 1424, "Score it by code", "What code can measure, on the trace it belongs to: how sure the identification was, whether the book arrived whole, whether an answer has sources that support it."),
    "review": ("person", 716, 1424, "Read and label", "Review answers: good or not, and the first step that went wrong. The verdict also goes on the trace. A thumb under an answer does the same in one press."),
    "golden": ("person", 966, 1424, "Golden questions", "Questions with the page that answers them. A model drafts them from the library, and each counts only after a person has checked it."),
    "evaluate": ("step", 966, 1568, "Run the evals", "bookhound eval: the same questions through the graphs that run. Each result is stored, so that a change can be compared with the last run."),
    "better": ("choice", 750, 1568, "Better than\nbefore?", "A person reads what got better and what got worse. For retrieval, --gate also fails the command when a number has dropped."),
    "keep": ("person", 540, 1568, "Keep the change", "It goes out as a pull request with tests, and the next runs are traced again."),
    "change": ("person", 966, 1688, "Change one thing", "A new version of a prompt, another model, or a change to search. One at a time, or the result says nothing."),
}
BESIDE = {"error", "service", "third", "failed", "again", "run", "trace", "score", "review", "golden", "evaluate", "better", "keep", "change"}  # around the graphs, and not in them
# id: what a shape uses, and where its result goes. A row of `postgres` or `pgvector` names tables and columns, and a test looks them up in the database.
USES = {
    "read_first_pages": [("library", "pypdfium2"), ("library", "BeautifulSoup")], "rules": [("code", "Python, no model")], "look": [("library", "Pydantic")],
    "save_catalogue": [("library", "Pillow"), ("postgres", "documents, pages"), ("pgvector", "documents.front_embedding")], "set_aside_copy": [("files", "a folder for copies")],
    "identified": [("postgres", "documents.stage")], "read_text_layer": [("library", "pypdfium2"), ("library", "BeautifulSoup")], "read_scanned_pages": [("postgres", "pages")],
    "split_passages": [("code", "Python, no model"), ("postgres", "pages, chunks")], "extracted": [("postgres", "documents.stage")], "embed_passages": [("pgvector", "chunks.embedding")],
    "check_book": [("postgres", "documents.faults"), ("langfuse", "book: complete")], "ready": [("postgres", "notices")], "gaps": [("postgres", "documents.faults")],
    "failed": [("postgres", "documents.error")], "again": [("postgres", "documents.stage")],
    "trace": [("langfuse", "a span for each node"), ("postgres", "model_calls")], "score": [("langfuse", "scores on the trace")], "review": [("postgres", "reviews, answer_feedback"), ("langfuse", "reader: good")],
    "golden": [("files", "golden.jsonl")], "evaluate": [("code", "bookhound eval"), ("postgres", "eval_runs")], "change": [("files", "prompts, .env")],
}
# from, to, what is written on the way, and the corners between the two shapes. Without corners it is a straight line.
WAYS = [
    ("new", "read_first_pages", "", []), ("read_first_pages", "rules", "", []), ("rules", "sure", "", []),
    ("sure", "decide_type", "no", []), ("decide_type", "complete", "", []), ("complete", "look", "no", [(1108, 172), (1108, 316)]),
    ("sure", "look", "yes, but the title or the author is missing", [(638, 104), (1108, 104), (1108, 316)]),
    ("sure", "ai", "yes", [(638, 316)]), ("complete", "ai", "yes", [(1006, 244), (868, 244), (868, 316)]), ("look", "ai", "", []),
    ("ai", "embed_summary", "yes", []), ("embed_summary", "save_catalogue", "", []), ("ai", "save_catalogue", "no", [(116, 316), (116, 538), (474, 538)]),
    ("save_catalogue", "set_aside_copy", "", []), ("set_aside_copy", "identified", "", []), ("identified", "read_text_layer", "", [(950, 568), (10, 568), (10, 716)]),
    ("read_text_layer", "scanned", "", []), ("scanned", "read_scanned_pages", "yes", []), ("scanned", "split_passages", "no", [(292, 640), (686, 640)]),
    ("read_scanned_pages", "split_passages", "", []), ("split_passages", "extracted", "", []), ("extracted", "ai_again", "", []),
    ("ai_again", "embed_passages", "yes", []), ("ai_again", "check_book", "no", [(1146, 716), (1146, 976), (650, 976)]), ("embed_passages", "left", "", []),
    ("left", "embed_passages", "yes", [(846, 950), (1040, 950)]), ("left", "check_book", "no", []), ("check_book", "missing", "", []),
    ("missing", "ready", "no", []), ("missing", "gaps", "yes", [(456, 964)]),
    ("error", "service", "", []), ("service", "third", "no", []), ("third", "failed", "yes", []),
    ("third", "again", "no: after 20 seconds", []), ("service", "again", "yes: after 1 minute", [(250, 1246)]),
    ("run", "trace", "", []), ("trace", "score", "", []), ("score", "review", "", []), ("review", "golden", "by hand", []), ("golden", "evaluate", "", []),
    ("evaluate", "better", "", []), ("better", "keep", "yes", []), ("better", "change", "no", [(750, 1688)]), ("change", "evaluate", "", []), ("keep", "run", "", [(70, 1568)]),
]
FRAMES = [("1 Catalogue", "What is this book?", 0, 560, "langgraph", "LangGraph: ingestion and identification"), ("2 Full text", "What does every page say?", 576, 1012, "langgraph", "LangGraph: ingestion"),
          ("3 Recover", "What if a step fails?", 1028, 1296, "code", "The worker, around the graphs"), ("4 Observe and evaluate", "Was it good, and did a change help?", 1312, 1752, "langfuse", "Langfuse and Postgres, around every graph")]
NOTES = [("Around every step", ["A trace in Langfuse, with a score for each check", "A reader's question goes first: the pipeline steps aside", "A restart repeats one phase at most, and a scan no page", "A lease returns a lost book to the queue"], 790, 1100),
         ("What the evals ask", ["retrieval: is the right page among the first results?", "answers: does it cite that page, and decline when it should?", "checker: does the model that checks agree with a person?", "identification, ingestion: is each entry and each book whole?"], 24, 1640)]
INNER = ("identify_document", "Subgraph: Identify the book", 345, 52, 1126, 376)  # the graph that runs inside a step of the other, and the box around it
TECH = {"langgraph": "LangGraph", "postgres": "PostgreSQL", "pgvector": "pgvector", "model": "Ollama", "langfuse": "Langfuse", "library": "Python library", "code": "Own code", "files": "Files"}
READERS = {"docling": "Docling", "ocrmac": "Apple OCR", "tesseract": "Tesseract"}


def in_graph() -> set[str]:
    return {k for k, n in NODES.items() if n[0] in ("step", "model") and k not in BESIDE}


def check() -> set[tuple[str, str]]:
    """The ways that are in the picture and not in the compiled graphs, or the other way round. A decision is not a node there, and a queue, a new file
    or a result is the start or the end. What is BESIDE the graphs is left out: failures are handled by run_stage, and evals are run by a person."""
    outer, inner = (m.GRAPH.get_graph() for m in (ingest, identify))
    leave, enter = {e.source for e in inner.edges if e.target == "__end__"}, {e.target for e in inner.edges if e.source == "__start__"}
    runs = {(e.source, e.target) for e in inner.edges if e.source != "__start__" and e.target != "__end__"}
    for e in outer.edges:
        runs |= {(a, b) for a in (leave if e.source == INNER[0] else {e.source}) for b in (enter if e.target == INNER[0] else {e.target})}
    steps = in_graph()

    def ends(node: str) -> set[str]:
        return {node} if node in steps else set().union(*(ends(b) for a, b, *_ in WAYS if a == node)) if NODES[node][0] == "choice" and node != "missing" else {"__end__"}
    drawn = {(a if a in steps else "__start__", b) for a, to, *_ in WAYS if a not in BESIDE and NODES[a][0] != "choice" for b in ends(to)}
    return runs ^ drawn


def picture() -> dict:
    s = settings()
    models = {"decide_type": s.decision_model, "look": s.vision_model, "embed_summary": s.embed_name, "embed_passages": s.embed_name, "read_scanned_pages": s.ocr_model}
    uses = {**USES, "read_scanned_pages": [("library", READERS[ocr.engine()[0]] if ocr.available() else "no OCR"), *USES["read_scanned_pages"]]}  # the text recognition of this computer
    server = TECH["model"] if ":11434" in s.model_base_url else "Model server"
    return {"size": SIZE, "nodes": [{"id": k, "kind": kind, "x": x, "y": y, "words": words, "about": about, "model": models.get(k) or None, "graph": k in in_graph(),
                                     "uses": [*([("model", (models[k] or "off").split("/")[-1].split(":")[0])] if k in models else []), *uses.get(k, [])]} for k, (kind, x, y, words, about) in NODES.items()],
            "ways": [{"from": a, "to": b, "words": words, "corners": corners} for a, b, words, corners in WAYS],
            "frames": [dict(zip(("name", "asks", "top", "bottom", "tech", "runs"), f)) for f in FRAMES], "notes": [dict(zip(("words", "facts", "x", "y"), n)) for n in NOTES],
            "inner": dict(zip(("id", "words", "left", "top", "right", "bottom"), INNER)), "tech": {**TECH, "model": server}, "files": ["ai/" + m.__name__.replace(".", "/") + ".py" for m in (ingest, identify)]}
