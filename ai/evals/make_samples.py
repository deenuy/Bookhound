"""Builds a small sample library so the system can be run and tested without the real files. All text is original."""
import io
import sys
import zipfile
from pathlib import Path

import pypdfium2 as pdfium
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer
from reportlab.pdfgen import canvas

H1 = ParagraphStyle("h1", fontName="Times-Bold", fontSize=22, leading=27, spaceAfter=14)
H2 = ParagraphStyle("h2", fontName="Times-Bold", fontSize=14, leading=18, spaceAfter=8, spaceBefore=10)
P = ParagraphStyle("p", fontName="Times-Roman", fontSize=11.5, leading=16.5, spaceAfter=9)

BOOK = [
    ("Chapter 1 Why search fails", ["People rarely search with the words the author used. A lawyer types slip and fall while the file says premises liability. This gap between the asker's words and the author's words is called vocabulary mismatch, and it is the main reason keyword search returns nothing useful.",
      "The second cause of failure is intent. Some queries name a known item, such as a file the person has opened before. Others explore a subject. A known item query wants one exact result at the top, while an exploratory query wants coverage. Treating both the same way disappoints both."]),
    ("Chapter 2 Keyword retrieval", ["An inverted index maps each term to the list of documents that contain it. It is compact, fast and exact, which is why part numbers, names and citations should always be matched this way.",
      "BM25 scores a document by term frequency with saturation and by inverse document frequency, then normalises for length. The parameter k1 controls how quickly repeated terms stop adding value, and b controls how strongly long documents are penalised."]),
    ("Chapter 3 Dense retrieval", ["A bi-encoder turns the query and each passage into vectors separately, so passage vectors can be computed once and stored. Similarity is then a dot product. This finds paraphrases that share no words with the query.",
      "Dense retrieval is weak on rare tokens. A model that has never seen a product code cannot place it anywhere meaningful, so an exact identifier query may return something that is merely related."]),
    ("Chapter 4 Combining retrievers", ["Reciprocal rank fusion adds one over a constant plus the rank for every list a document appears in. It uses ranks because the raw scores of keyword and dense systems live on different scales and cannot be added safely. A constant of 60 is the usual starting point.",
      "Fusion helps most when the two retrievers fail on different queries. If both miss the same questions, combining them changes nothing, and the effort belongs in chunking or extraction instead."]),
    ("Chapter 5 Reranking", ["A cross-encoder reads the query and a passage together and outputs one relevance score. It is far more accurate than comparing two separate vectors, and far slower, because nothing can be computed ahead of time. The usual design reranks only the top thirty to one hundred candidates.",
      "Measure the reranker by the change in precision at the top against the latency it adds. If the first stage did not retrieve the right passage, no reranker can recover it."]),
    ("Chapter 6 Measuring relevance", ["Offline evaluation needs a judgement list: queries paired with the results a person considers right. Fifty reviewed queries that reflect real use are worth more than a thousand synthetic ones.",
      "Click-through rate is biased by position, since people click what they are shown first. Interleaving mixes the results of two rankers in one list and credits the ranker whose results are clicked, and it needs far fewer queries than an A/B test to detect a difference.",
      "The zero result rate is the cheapest health metric in search. A rising zero result rate usually points at ingestion or permissions before it points at ranking."]),
]
AGENTS = [
    ("Chapter 1 From prompts to workflows", ["An agentic workflow breaks a task into steps and lets the model revise its own output before finishing. Four patterns recur: reflection, tool use, planning and collaboration between specialised roles.",
      "Autonomy is a dial. At one end the steps are fixed in code and the model fills in the content. At the other end the model chooses every step. Start at the fixed end, because a fixed path can be tested one step at a time."]),
    ("Chapter 2 Memory", ["Working memory is the state of the current run: the question, the plan and the evidence so far. Episodic memory stores past runs so that a follow-up question can be understood. Semantic memory is the knowledge base that retrieval reads from.",
      "Long conversations fail when every turn is replayed into the prompt. Keep the last turns in full, summarise the older ones, and store durable facts outside the context window."]),
    ("Chapter 3 Error analysis", ["Error analysis means reading the traces of failed runs and recording the first step that went wrong. Count the causes in a table. The largest count tells you which component to improve next, which is usually not the one the team was about to work on.",
      "Component evals test one step in isolation. They are faster and less noisy than end-to-end evals, so use them while tuning a step and confirm with the end-to-end suite before shipping."]),
    ("Chapter 4 Guardrails", ["Text retrieved from documents can contain instructions aimed at the model. This is called indirect prompt injection. Give the agent read-only tools, run every tool with the permissions of the person asking, and treat retrieved text as data.",
      "Set a budget for steps, tokens and seconds before the first run. A loop without a limit will eventually find a question that never satisfies it."]),
]


def _flow(path, story, title, author, size=A4, header=None, subject=None):
    class Doc(SimpleDocTemplate):
        def afterFlowable(self, f):
            if getattr(f, "bookmark", None):
                key = str(id(f))
                self.canv.bookmarkPage(key)
                self.canv.addOutlineEntry(f.bookmark, key, 0)
    def furniture(c, d):
        if header:
            c.setFont("Times-Italic", 9)
            c.drawString(72, size[1] - 40, header)
            c.drawRightString(size[0] - 72, 36, str(d.page))
    path.parent.mkdir(parents=True, exist_ok=True)
    Doc(str(path), pagesize=size, title=title, author=author, topMargin=72, bottomMargin=64).build(story, onFirstPage=lambda c, d: None, onLaterPages=furniture)


def _book(path, title, author, isbn, year, chapters):
    s = [Spacer(1, 160), Paragraph(title, ParagraphStyle("t", parent=H1, fontSize=34, leading=40)), Paragraph(author, H2), PageBreak(),
         Paragraph(f"{title}<br/>Copyright {year} {author}. All rights reserved.<br/>No part of this publication may be reproduced without permission.<br/>ISBN 978-{isbn}", P), PageBreak(),
         Paragraph("Contents", H1)] + [Paragraph(f"{c} {'. ' * 30} {i * 2 + 4}", P) for i, (c, _) in enumerate(chapters)] + [PageBreak()]
    for c, paras in chapters:
        h = Paragraph(c, H1)
        h.bookmark = c
        s += [h, *[Paragraph(p, P) for p in paras], PageBreak()]
    _flow(path, s, title, author, header=title)


def _paper(path, title, author, arxiv, abstract, sections):
    s = [Paragraph(f"arXiv:{arxiv} [cs.IR]", P), Paragraph(title, H1), Paragraph(author, P), Paragraph("Abstract", H2), Paragraph(abstract, P), PageBreak()]
    for i, (h, paras) in enumerate(sections, 1):
        x = Paragraph(f"{i} {h}", H2)
        x.bookmark = f"{i} {h}"
        s += [x, *[Paragraph(p, P) for p in paras], PageBreak()]
    s += [Paragraph("References", H2), Paragraph("[1] Sample reference one. [2] Sample reference two.", P)]
    _flow(path, s, "", author)


def _simple(path, title, lines, author=""):
    _flow(path, [Paragraph(title, H1)] + [Paragraph(x, P) for x in lines], "Microsoft Word - draft_final.docx", author)


FIELD_GUIDE = [
    ("Reading a trace", ["A <em>trace</em> is the ordered record of one run. Read it from the first step, because the last error is often a consequence and not the cause.",
        '<img src="../images/trace.png" alt="Five steps of a run"/>', "Write down the first step that went wrong. The rest of the trace can wait."]),
    ("Choosing a sample", ["Take failures from real use before you invent any. Twenty real failures teach more than two hundred imagined ones.",
        'The idea builds on <a href="ch1.xhtml">reading a trace</a> and is described further <a href="https://example.com/sampling">online</a>.',
        "<pre>for run in failures:\n    print(first_bad_step(run))</pre>"] + [f"Observation {i}. A sample is useful when each case in it could have gone differently, so discard near duplicates and keep the odd ones, which are where the surprises live." for i in range(1, 45)]),
    ("Closing the loop", ["Turn every failure you fix into a test. A fixed bug without a test is on loan.", "<script>alert('never runs')</script>"]),
]


def _epub(path: Path):
    from PIL import Image, ImageDraw
    path.parent.mkdir(parents=True, exist_ok=True)
    def png(size, text, colour):
        img = Image.new("RGB", size, colour)
        ImageDraw.Draw(img).text((40, size[1] // 3), text, fill="white", font_size=44)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()
    page = '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head><body>{}</body></html>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0"><rootfiles><rootfile full-path="OEBPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        chapters = "".join(f'<item id="c{i}" href="text/ch{i}.xhtml" media-type="application/xhtml+xml"/>' for i in range(1, 4))
        z.writestr("OEBPS/book.opf", f"""<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="id">urn:isbn:9781000000038</dc:identifier><dc:title>A Field Guide to Agent Failures</dc:title><dc:creator>Morgan Sample</dc:creator><dc:publisher>Sample Press</dc:publisher><dc:date>2026-05-01</dc:date><dc:language>en</dc:language></metadata>
<manifest><item id="nav" href="nav.xhtml" properties="nav" media-type="application/xhtml+xml"/><item id="cov" href="images/cover.png" properties="cover-image" media-type="image/png"/><item id="i1" href="images/trace.png" media-type="image/png"/>{chapters}</manifest>
<spine><itemref idref="c1"/><itemref idref="c2"/><itemref idref="c3"/></spine></package>""")
        z.writestr("OEBPS/nav.xhtml", page.format('<nav epub:type="toc"><ol>' + "".join(f'<li><a href="text/ch{i}.xhtml">{h}</a></li>' for i, (h, _) in enumerate(FIELD_GUIDE, 1)) + "</ol></nav>"))
        for i, (h, paras) in enumerate(FIELD_GUIDE, 1):
            z.writestr(f"OEBPS/text/ch{i}.xhtml", page.format(f"<h1>{h}</h1>" + "".join(p if p.startswith(("<pre", "<script")) else f"<p>{p}</p>" for p in paras)))
        z.writestr("OEBPS/images/cover.png", png((600, 860), "A Field Guide to\nAgent Failures", "#24505c"))
        z.writestr("OEBPS/images/trace.png", png((800, 260), "plan   act   reflect   write   check", "#7a2e3a"))


def build(root: Path):
    _book(root / "Books/practical-retrieval.pdf", "Practical Retrieval Systems", "Sample Author", "1-00000-001-4", 2025, BOOK)
    _book(root / "Books/agents_in_production.pdf", "Agents in Production", "Another Author", "1-00000-002-1", 2026, AGENTS)
    _paper(root / "Papers/2601.00001.pdf", "Contextual Headers Improve Passage Retrieval in Long Documents", "A. Sample, B. Example", "2601.00001",
           "Passages cut from long documents lose the context that made them clear. We prepend the document title and section path to each passage before embedding and study the effect on retrieval across three collections of technical books.",
           [("Introduction", ["A passage that begins with the phrase this method gives an embedding model nothing to work with. The missing subject usually sits in a heading several paragraphs earlier."]),
            ("Method", ["Each passage is embedded as the title, the section path and the passage text joined by line breaks. The stored text shown to the reader stays unchanged, so quotations remain exact."]),
            ("Limits", ["The header helps little when documents are short, because the title already dominates the content. It also cannot repair passages whose text was extracted in the wrong reading order."])])
    _paper(root / "Papers/2602.00002.pdf", "Recommendations for a Single Reader", "C. Placeholder", "2602.00002",
           "Collaborative filtering assumes many users. We examine recommendation for a private library with one reader, where the interaction matrix has a single row.",
           [("Problem", ["With one user there are no similar users to borrow from, so matrix factorisation and sequence models trained on other people have no signal. Content similarity, reading sessions and explicit questions remain."]),
            ("Exploration", ["A recommender that only follows similarity narrows to one subject. Reserving a small share of the list for topics the reader has not touched keeps the catalogue reachable and creates the data needed to learn."])])
    _paper(root / "Papers/2603.00003.pdf", "Filtered Vector Search Under Permissions", "D. Example, E. Sample", "2603.00003",
           "Filters applied after an approximate nearest neighbour scan can return too few results. We compare post-filtering with iterative scanning when access rules remove most candidates.",
           [("Overfiltering", ["When a permission filter keeps one row in ten and the index returns forty candidates, only about four survive. The reader sees a short list and assumes the document does not exist."]),
            ("Recommendation", ["Apply permissions inside the retrieval query and let the index continue scanning until enough permitted rows are found. Never retrieve first and hide afterwards, since counts, timings and snippets can leak what was hidden."])])
    _simple(root / "Articles/postgres-as-queue.pdf", "Postgres is a good enough job queue",
            ["By Jordan Sample", "Published on 12 March 2026. 6 min read", "Most teams add a message broker before they need one. If your jobs already live in Postgres, the clause FOR UPDATE SKIP LOCKED lets many workers take different rows without waiting on each other.",
             "Add a lease column so that a crashed worker's job becomes available again after a timeout. The queue then survives restarts, and you can inspect it with ordinary SQL.",
             "Move to a broker when you need fan-out to many consumers or tens of thousands of jobs per second. A single machine processing documents needs neither."])
    _simple(root / "Articles/local-models.pdf", "What unified memory changes for local models",
            ["By Riley Example", "Published on 2 June 2026. 4 min read", "On Apple silicon the processor and graphics cores share one pool of memory. A model that would need a dedicated graphics card elsewhere can run on a small desktop, limited by memory bandwidth more than by compute.",
             "Containers on macOS run inside a Linux virtual machine that cannot reach the graphics cores. Run model servers natively and keep containers for everything else."])
    _simple(root / "Reports/search-quality-report.pdf", "State of Enterprise Search",
            ["Prepared for the sample library", "Executive summary", "Interviews with forty knowledge workers show that people blame search when the cause is often elsewhere. In a third of the failed searches we reviewed, the document had never been ingested.",
             "Key findings", "People trust a result more when they can see why it matched. Showing the matched words, and saying plainly when a result matched by meaning alone, reduced repeated searches in our sessions.",
             "Name search and content search should share one box. Participants did not know, and did not want to decide, whether they were looking for a title or for something inside a document."])
    _simple(root / "Client matters/engagement-letter.pdf", "Engagement letter Harbour Street premises matter",
            ["Privileged and confidential", "This letter confirms that the firm will act for the claimant in the Harbour Street premises liability matter. The claimant fell on an unlit stairway on 4 February 2026.",
             "The retainer is limited to the claim against the building owner. Any claim against the maintenance contractor requires a separate engagement."])
    (root / "Mail").mkdir(exist_ok=True)
    (root / "Mail/reschedule.eml").write_text("From: Dana Sample <dana@example.com>\nTo: Lee Example <lee@example.com>\nDate: Tue, 10 Mar 2026 09:12:00 -0500\nSubject: Moving the expert's site visit\n\nHi Lee,\n\nThe lighting engineer cannot attend on Thursday. Could we move the inspection to the following Monday at ten? The building manager has agreed to give us access to the stairwell.\n\nDana\n")
    p = root / "Slides/eval-workshop.pdf"
    p.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(p), pagesize=landscape(A4))
    c.setTitle("Eval workshop")
    for head, lines in [("Eval workshop", ["Start with twenty questions"]), ("Before you tune", ["Write down what a good answer is", "Collect failures from real use", "Fix the most common cause first"]), ("After you tune", ["Run the whole suite again", "Keep the old number next to the new one"])]:
        c.setFont("Helvetica-Bold", 40)
        c.drawString(70, 440, head)
        c.setFont("Helvetica", 24)
        for i, x in enumerate(lines):
            c.drawString(70, 370 - i * 44, x)
        c.showPage()
    c.save()
    _epub(root / "Books/field-guide.epub")
    # A scan: pages that are only pictures
    src = pdfium.PdfDocument(root / "Articles/postgres-as-queue.pdf")
    img = src[0].render(scale=2).to_pil().convert("L")
    buf = io.BytesIO()
    img.save(buf, "PDF")
    (root / "Articles/scanned-copy.pdf").write_bytes(buf.getvalue())
    (root / "notes.md").write_text("# Notes on chunk size\n\nSmall chunks match precisely but lose context. Large chunks keep context but blur the vector, because one embedding has to represent several ideas at once. Between two hundred and four hundred words worked best on technical books in my own tests.\n")


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "../library-sample"))
