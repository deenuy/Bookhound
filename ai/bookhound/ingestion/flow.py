"""The picture of the pipeline: one flow, with every decision and both ways out of it.

LangGraph can draw a graph, but not say why a way is taken, that one graph runs inside another, or that a queue stands between two phases. So the
words and the places are here, and `check` compares them with the compiled graphs. A way that is added, removed or turned round without
its picture fails a test. The places are the middle of each shape, on a sheet of SIZE.
"""
from .. import evaluate, measures
from ..agent import graph as answers
from ..config import settings
from ..retrieval import search
from . import identify, ingest, ocr

SIZE = (1160, 3166)


def _step(name: str) -> str:
    return measures.STEPS[name]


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
    "question": ("start", 70, 1440, "A question", "From the Ask page, or from the panel beside an open book."),
    "guard": ("model", 240, 1440, "For the books?", _step("guard")),
    "turned_away": ("gaps", 500, 1440, "Turned away", "The reader hears why, and what to ask instead. Nothing was searched."),
    "author": ("step", 240, 1570, "Find the author", _step("author")),
    "which": ("choice", 432, 1570, "One\nperson?", "after_author: nobody was named, one person fits, or nobody in the library does. Only when several fit does the run end here."),
    "asked": ("person", 432, 1686, "The reader chooses", "A button for each author who fits, before any model has run."),
    "plan": ("model", 634, 1570, "Plan the parts", _step("plan")),
    "act": ("step", 852, 1570, "Use the tools", _step("act") + " All tools only read."),
    "enough": ("choice", 1052, 1570, "Clearly\nenough?", "after_act: a simple question with passages, or no round or time left."),
    "reflect": ("model", 1052, 1820, "What is missing?", _step("reflect")),
    "again_act": ("choice", 852, 1820, "A new way\nto look?", "after_reflect: two more rounds at most, within the time limit."),
    "write": ("model", 634, 1820, "Write the answer", _step("write")),
    "verify": ("model", 412, 1820, "Check the answer", _step("verify")),
    "supported": ("choice", 226, 1820, "All\nsupported?", "after_verify: one revision at most. Then the answer is shown with what is not supported marked."),
    "answered": ("ready", 104, 1708, "Answer, with sources", "Saved before anything else happens, with its passages, steps and checks."),
    "suggest": ("model", 226, 1946, "Suggest questions", "Up to three questions to ask next. The answer is on the screen by now, so nobody waits for them."),
    "search_passages": ("step", 118, 2160, "Search passages", _step("search_passages")),
    "exact": ("choice", 300, 2160, "Exact\nterm?", "retrievers: quotes, OR and a leading minus are instructions, so they are a search for words only."),
    "by_words": ("step", 482, 2102, "By words", _step("by_words")),
    "by_meaning": ("step", 482, 2198, "By meaning", _step("by_meaning")),
    "embed_query": ("model", 250, 2284, "Vector of the words", _step("embed_query")),
    "combine": ("step", 702, 2160, "Join both lists", _step("combine")),
    "reranker": ("choice", 882, 2160, "Reranker\nset?", "after_combine: it is off unless the owner sets a model for it."),
    "rerank": ("model", 882, 2276, "Order them again", "A model reads the first passages beside the question."),
    "explain": ("step", 1050, 2160, "Say why", _step("explain")),
    "found": ("start", 1050, 2060, "To the tools", "The passages go back to the step that asked for them."),
    "run": ("start", 70, 2464, "A graph runs", "Every AI feature is a LangGraph graph: ingestion, search, answers, suggestions. All of them are traced in the same way."),
    "trace": ("step", 256, 2464, "Trace the run", "One trace for a run, a span for each node, and a generation for each call to a model with its tokens and time. All stages of a book share a session. Text is withheld, because it can come from a private document."),
    "score": ("step", 486, 2464, "Score it by code", "What code can measure, on the trace it belongs to: how sure the identification was, whether the book arrived whole, whether an answer has sources that support it."),
    "review": ("person", 716, 2464, "Read and label", "Review answers: good or not, and the first step that went wrong. The verdict also goes on the trace. A thumb under an answer does the same in one press."),
    "golden": ("person", 966, 2464, "Golden questions", "Questions with the page that answers them. From a question that a reader judged, or drafted by a model. Each counts only after a person has marked the right pages."),
    "evaluate": ("step", 966, 2608, "Run the evals", "bookhound eval: the same questions through the graphs that run. Each result is stored, question by question, so that a change can be compared with the last run."),
    "better": ("choice", 750, 2608, "Better than\nbefore?", "A person reads what got better and what got worse. For retrieval, --gate also fails the command when a number has dropped."),
    "keep": ("person", 540, 2608, "Keep the change", "It goes out as a pull request with tests, and the next runs are traced again."),
    "change": ("person", 966, 2728, "Change one thing", "A new version of a prompt, another model, or a change to search. One at a time, or the result says nothing."),
    "finished": ("queue", 88, 3000, "Finished answers", "Postgres is the queue: the worker asks which answers have no evaluation yet. The Ask graph knows nothing of it, and no reader waits. A thumb down goes first."),
    "load": ("step", 276, 3000, "Read the answer", "With its steps, passages and the authors of each book, from Postgres. An answer is left out when one of its books may no longer be read by a model."),
    "left_out": ("gaps", 276, 3104, "Left out", "Counted as left out, and no model sees the text."),
    "check_by_code": ("step", 488, 3000, "Check by code", "Does each statement cite a passage that exists, and is each person who is named in a cited book?"),
    "run_analyst": ("model", 700, 2936, "Error analyst", "Where did it go wrong first, if it did? Names the step and the kind of failure, from fixed lists. It does not see what the last check or the reader said."),
    "run_judge": ("model", 700, 3064, "Judge", "Is it right, as far as the passages show? Pass, fail or unclear. Another model than the writer, in a graph of its own, so neither evaluator sees the other."),
    "compare": ("step", 890, 3000, "Compare", "Waits for both, and picks the answers that a person should read. A verdict that is missing stays missing, and is tried again."),
    "needs_person": ("choice", 1060, 3000, "For a\nperson?", "In the random share, a thumb down, an author in doubt, the two differ, or one is not sure."),
    "person_decides": ("person", 1060, 2896, "A person decides", "Review answers. The person judges first and sees what the evaluators said afterwards. That comparison says how far they can be trusted."),
    "counted": ("ready", 1060, 3104, "On the scorecard", "Counted on the Quality page. Langfuse gets codes only."),
}
EVALUATORS = {"finished", "load", "left_out", "check_by_code", "run_analyst", "run_judge", "compare", "needs_person", "person_decides", "counted"}  # off until JUDGE_MODEL is set
BESIDE = {"needs_person", "person_decides", "counted", "error", "service", "third", "failed", "again", "run", "trace", "score", "review", "golden", "evaluate", "better", "keep", "change", "embed_query"}  # around the graphs, and not in them
CALLED = {"search_passages"}  # the start of a graph that a tool runs
# id: what a shape uses, and where its result goes. A row of `postgres` or `pgvector` names tables and columns, and a test looks them up in the database.
USES = {
    "read_first_pages": [("library", "pypdfium2"), ("library", "BeautifulSoup")], "rules": [("code", "Python, no model")], "look": [("library", "Pydantic")],
    "save_catalogue": [("library", "Pillow"), ("postgres", "documents, pages"), ("pgvector", "documents.front_embedding")], "set_aside_copy": [("files", "a folder for copies")],
    "identified": [("postgres", "documents.stage")], "read_text_layer": [("library", "pypdfium2"), ("library", "BeautifulSoup")], "read_scanned_pages": [("postgres", "pages")],
    "split_passages": [("code", "Python, no model"), ("postgres", "pages, chunks")], "extracted": [("postgres", "documents.stage")], "embed_passages": [("pgvector", "chunks.embedding")],
    "check_book": [("postgres", "documents.faults"), ("langfuse", "book: complete")], "ready": [("postgres", "notices")], "gaps": [("postgres", "documents.faults")],
    "failed": [("postgres", "documents.error")], "again": [("postgres", "documents.stage")],
    "trace": [("langfuse", "a span for each node"), ("postgres", "model_calls")], "score": [("langfuse", "scores on the trace")], "review": [("postgres", "reviews, answer_feedback"), ("langfuse", "reader: good")],
    "golden": [("postgres", "examples"), ("files", "golden.jsonl")], "evaluate": [("code", "bookhound eval"), ("postgres", "eval_runs")], "change": [("files", "prompts, .env")],
    "guard": [("code", "Fixed rules first")], "turned_away": [("postgres", "agent_runs")], "author": [("postgres", "documents.authors")], "act": [("code", "search_passages, below")], "by_words": [("postgres", "chunks.fts")], "by_meaning": [("pgvector", "chunks.embedding")],
    "combine": [("code", "Reciprocal rank fusion")], "explain": [("postgres", "chunks")], "answered": [("postgres", "agent_runs")], "person_decides": [("postgres", "reviews")], "counted": [("postgres", "score_outbox")], "finished": [("postgres", "agent_runs")],
    "compare": [("postgres", "evaluations")],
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
    ("evaluate", "better", "", []), ("better", "keep", "yes", []), ("better", "change", "no", [(750, 2728)]), ("change", "evaluate", "", []),
    ("question", "guard", "", []), ("guard", "turned_away", "no", []), ("guard", "author", "yes", []), ("author", "which", "", []), ("which", "asked", "no", []), ("which", "plan", "yes", []), ("plan", "act", "", []), ("act", "enough", "", []),
    ("enough", "reflect", "no", []), ("enough", "write", "yes", [(1150, 1570), (1150, 1900), (634, 1900)]), ("reflect", "again_act", "", []), ("again_act", "act", "yes", []), ("again_act", "write", "no", []),
    ("write", "verify", "", []), ("verify", "supported", "", []), ("supported", "write", "no: once", [(226, 1736), (634, 1736)]), ("supported", "answered", "yes", [(104, 1820)]),
    ("supported", "suggest", "yes", []), ("suggest", "answered", "", [(20, 1946), (20, 1708)]),
    ("search_passages", "exact", "", []), ("exact", "by_words", "always", [(300, 2102)]), ("exact", "by_meaning", "no", [(300, 2220), (340, 2220)]), ("embed_query", "by_meaning", "", [(482, 2284)]),
    ("by_words", "combine", "", [(702, 2102)]), ("by_meaning", "combine", "", [(702, 2198)]), ("combine", "reranker", "", []), ("reranker", "rerank", "yes", []), ("reranker", "explain", "", []),
    ("rerank", "explain", "", [(1050, 2276)]), ("explain", "found", "", []),
    ("finished", "load", "", []), ("load", "check_by_code", "", []), ("load", "left_out", "closed to AI", []), ("check_by_code", "run_analyst", "", [(488, 2936)]), ("check_by_code", "run_judge", "", [(488, 3064)]),
    ("run_analyst", "compare", "", [(890, 2936)]), ("run_judge", "compare", "", [(890, 3064)]), ("compare", "needs_person", "", []), ("needs_person", "person_decides", "yes", []), ("needs_person", "counted", "no", []),
    ("keep", "run", "", [(70, 2608)]),
]
FRAMES = [("1 Catalogue", "What is this book?", 0, 560, "langgraph", "LangGraph: ingestion and identification"), ("2 Full text", "What does every page say?", 576, 1012, "langgraph", "LangGraph: ingestion"),
          ("3 Recover", "What if a step fails?", 1028, 1296, "code", "The worker, around the graphs"),
          ("4 Answer", "What does the library say?", 1312, 2336, "langgraph", "LangGraph: answers and search"), ("5 Observe and evaluate", "Was it good, and did a change help?", 2352, 2792, "langfuse", "Langfuse and Postgres, around every graph"),
          ("6 Judge the answers", "Can the answers be trusted?", 2808, 3150, "langgraph", "LangGraph: evaluation, when the models are free")]
NOTES = [("Around every step", ["A trace in Langfuse, with a score for each check", "A reader's question goes first: the pipeline steps aside", "A restart repeats one phase at most, and a scan no page", "A lease returns a lost book to the queue"], 790, 1100),
         ("What the evals ask", ["retrieval: is the right page among the first results?", "answers: does it cite that page, and decline when it should?", "checker: does the model that checks agree with a person?", "identification, ingestion: is each entry and each book whole?"], 24, 2680)]
INNER = ("identify_document", "Subgraph: Identify the book", 345, 52, 1126, 376)  # the graph that runs inside a step of the other, and the box around it
SEARCH = ("search_passages", "Graph: Search, run by a tool", 14, 2016, 1148, 2324)
TECH = {"langgraph": "LangGraph", "postgres": "PostgreSQL", "pgvector": "pgvector", "model": "Ollama", "langfuse": "Langfuse", "library": "Python library", "code": "Own code", "files": "Files", "off": "Off now"}
READERS = {"docling": "Docling", "ocrmac": "Apple OCR", "tesseract": "Tesseract"}


def in_graph() -> set[str]:
    return {k for k, n in NODES.items() if n[0] in ("step", "model") and k not in BESIDE | CALLED}


def _compiled() -> list[set[tuple[str, str]]]:
    """The ways of each graph that runs. The one that identifies a book runs inside the one for ingestion, so these two are read as one."""
    outer, inner, *others = ([(e.source, e.target) for e in g.get_graph().edges] for g in (ingest.GRAPH, identify.GRAPH, answers.GRAPH, search.GRAPH, evaluate.GRAPH))
    leave, enter = {a for a, b in inner if b == "__end__"}, {b for a, b in inner if a == "__start__"}
    both = {(a, b) for a, b in inner if a != "__start__" and b != "__end__"}
    for source, target in outer:
        both |= {(a, b) for a in (leave if source == INNER[0] else {source}) for b in (enter if target == INNER[0] else {target})}
    return [both, *map(set, others)]


def check() -> set[tuple[str, str]]:
    """The ways that are in the picture and not in the compiled graphs, or the other way round. A decision is not a node there, and a queue, a new file
    or a result is the start or the end. What is BESIDE the graphs is left out: failures are handled by run_stage, and evals are run by a person."""
    steps, runs = in_graph(), set().union(*_compiled())

    def ends(node: str) -> set[str]:
        return {node} if node in steps else set().union(*(ends(b) for a, b, *_ in WAYS if a == node)) if NODES[node][0] == "choice" and node != "missing" else {"__end__"}
    drawn = {(a if a in steps else "__start__", b) for a, to, *_ in WAYS if a not in BESIDE and NODES[a][0] != "choice" for b in ends(to)}
    return runs ^ drawn


def picture() -> dict:
    s = settings()
    scores = {step["id"]: [("off" if x["when"] == "evaluator" and not evaluate.on() else "langfuse", x["name"]) for x in step["scores"]] for step in measures.steps()}
    models = {"guard": s.chat_model if s.books_only else "", "plan": s.chat_model, "reflect": s.chat_model, "write": s.chat_model, "verify": s.chat_model, "suggest": s.chat_model, "embed_query": s.embed_name, "rerank": s.rerank_model, "run_analyst": s.chat_model, "run_judge": s.judge_model,
              "decide_type": s.decision_model, "look": s.vision_model, "embed_summary": s.embed_name, "embed_passages": s.embed_name, "read_scanned_pages": s.ocr_model}
    uses = {**USES, "read_scanned_pages": [("library", READERS[ocr.engine()[0]] if ocr.available() else "no OCR"), *USES["read_scanned_pages"]]}  # the text recognition of this computer
    server = TECH["model"] if ":11434" in s.model_base_url else "Model server"
    return {"size": SIZE, "nodes": [{"id": k, "kind": kind, "x": x, "y": y, "words": words, "about": about, "model": models.get(k) or None, "graph": k in in_graph(), "off": k in EVALUATORS and not evaluate.on(),
                                     "uses": [*([("model", (models[k] or "off").split("/")[-1].split(":")[0])] if k in models else []), *uses.get(k, []), *scores.get(k, [])]} for k, (kind, x, y, words, about) in NODES.items()],
            "ways": [{"from": a, "to": b, "words": words, "corners": corners} for a, b, words, corners in WAYS],
            "frames": [dict(zip(("name", "asks", "top", "bottom", "tech", "runs"), f)) for f in FRAMES], "notes": [dict(zip(("words", "facts", "x", "y"), n)) for n in NOTES],
            "inner": [dict(zip(("id", "words", "left", "top", "right", "bottom"), i)) for i in (INNER, SEARCH)], "steps": measures.steps(), "when": measures.WHEN, "evaluators": evaluate.on(), "tech": {**TECH, "model": server}, "files": ["ai/" + m.__name__.replace(".", "/") + ".py" for m in (ingest, identify, answers, search, evaluate)]}
