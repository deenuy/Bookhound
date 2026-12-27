# Decisions

Each entry gives the choice, the reason, what it costs and what would change it.

**1. Postgres for everything.** Catalogue, text, vectors, queue and telemetry share one database. Permissions and vector search meet in one query, and there is one thing to back up. The cost is that vectors compete with everything else for memory. Reconsider when the vector index no longer fits even in binary form.

**2. Postgres full text instead of BM25.** It is built in and strong enough when fused with vectors. `ts_rank_cd` has no inverse document frequency, so rare words get no extra weight. This has been measured and it matters. In a test collection the only contract naming a party ranked last of 21 matches, where BM25 ranked it first. Requiring every word before falling back to any word hides most cases. A BM25 extension is the next change to test.

**3. One embedding model, enforced.** `qwen3-embedding:0.6b` at 1,024 dimensions, stored as half precision. The model and size are recorded in the database and checked at startup, because vectors from two models look valid and quietly fail to match.

**4. Read the text layer first, OCR only when needed.** Published Docling throughput on an M3 Max is 1.3 to 2.5 pages per second. Four million pages would take 19 to 36 days. A quality check sends only the scans there. The cost is weaker tables and formulas in the fast path.

**5. Docling over Unstructured and over hosted extraction.** Docling runs locally, has a permissive license and keeps layout. LandingAI's Agentic Document Extraction is a good reference to test against on a few hundred hard pages. For the whole library its lowest published per-page rate comes to roughly $20,000 before output charges, and it would send private files to a third party.

**6. LangGraph for control, not for prompts.** It provides state, branching and streaming. Prompts and model calls stay in plain Python. LlamaIndex was considered for retrieval and left out, because the SQL is short and is the part worth understanding.

**7. A fixed path instead of a free agent loop.** Every step can be tested alone and the cost has a ceiling. The price is flexibility on unusual questions. Allow more freedom only where evals show the fixed path failing.

**8. A passage never crosses a page.** Each citation then points to exactly one page. Paragraphs that span pages are split, and the agent can read neighbouring pages when it needs them.

**9. Decision model beside the LLM.** It returns probabilities, which can be checked and thresholded. A confidence number written by an LLM cannot. It is off by default, because `tev1`, the easiest to run, states no licence for its weights. `pplx-decider:flash` scores higher in Ollaya's published tests and needs a second server. Compare both with `bookhound eval decisions` on your own labels.

**10. Opting out of AI deletes data.** Vectors and AI summaries are removed, and the agent cannot reach the collection. Keyword search over content keeps working, because an inverted index involves no model.

**11. No collaborative filtering.** One reader means one row in the matrix. Sequence models have the same problem. Content, sessions and the reader's own questions carry the signal.

**12. Node between the browser and Python.** Identity and permissions live in one small service, and slow model work cannot block page loads. The cost is one more process.

**13. Tailscale Serve, not Funnel.** Serve keeps the app on the tailnet and passes the user's identity. Funnel is public and passes none. These are copyrighted books, so public is not an option.

**14. Langfuse is optional and not hosted here.** The self-hosted version runs seven services and recommends 16 GB. Langfuse Cloud receives structure and timings only, with text withheld by default. Token use is stored in Postgres either way.

**15. Hyphens before digits are removed in the index and the query.** Postgres reads `CV-2026-00417` as negative numbers, so `CV 2026 00417` ranked lower and `00417` alone found nothing. The rule is applied on both sides. A database made before version 0.2 has to be rebuilt to get it.

**16. The desktop app bundles its own Postgres and Python.** Nobody should have to install a database to search their books. The cost is an app of several hundred megabytes. Everything listens on localhost and needs a random key that changes at each start, so another program or web page on the computer cannot read the library.

**17. Ollama is not bundled.** It is large, updates often and many people already have it. The app starts its own copy of the installed program on another port, with a longer context window, and shares the downloaded models.

**18. No graph extension yet.** Relationships such as citations fit in an ordinary table. On 40,000 documents and 398,272 links, plain SQL and Apache AGE 1.7.0 returned the same rows. Shared references took 2.8 ms against 3.3 ms at the median, two steps 0.3 against 1.2 ms, and everything within three steps 1.6 ms against 4.5 seconds, because AGE lists every path while a recursive query can discard repeats. AGE also has to be released for each major version of Postgres. Reconsider when people need to write their own path queries. The hard part is extracting correct links, and no database does that.

**19. A local password, not Sign in with Google.** Google sign-in needs the internet, a registered client and a fixed address, and tells Google when the library is opened. A password on this computer needs none of that. It is optional, because a Mac account or Tailscale has already identified the reader. It guards the app, not the disk, so FileVault is still the answer to a stolen computer.

**20. Notebooks narrow a search and never grant access.** A notebook is a filter in the same SQL clause as permissions. A document that the reader loses access to disappears from their notebooks too.

**21. Covers are drawn by code, not by a model.** A book keeps its own cover. A paper, or a file whose first page is only text, gets a drawn one with its kind, title, authors, year and first topic, coloured by topic. It takes about 50 milliseconds, is the same every time and shows nothing that is not in the catalogue. The test for a designed page is how much of it is filled, which is simple and can be wrong for a very plain book cover. Inter has no Chinese, Japanese or Arabic letters, so those titles keep their first page.

**22. A reader's collections are tags.** Folders already carry permissions and the AI rule, and notebooks narrow a question to chosen sources. Neither fits "LLM" or "Journals", where one document is in several groups and nobody else should see them. A tag is one row per reader, name and document, so an empty collection does not exist. Reconsider if collections need an order or are shared.

**23. One file for each tool, in one list, and MCP later.** The planner's prompt and the names it may use are built from the list in `tools/__init__.py`, so a new tool does not touch the agent. No connector to an MCP server exists yet. The first one has to settle four things, because it breaks an assumption that holds today, that a tool can not leave this computer. It must be off until the owner turns it on, for each server. It may send the search phrase and never text from a document, since a folder can opt out of AI. Only the read tools that we name may be used, because a server can offer others and change them later. Its results count as notes and not as evidence until a citation can point to something other than a page in the library. Loading every tool that a server offers was rejected for the same reasons.

**24. Prompts are files in the repository, not in a prompt service.** A prompt is reviewed, tested and released together with the code that fills it in and reads its answer. LangSmith and Langfuse can store and label versions outside the code, which suits a team where people who do not write code edit prompts. Here it would add a network call and an account to an app that works offline, and a prompt could change without its tests. The language is plain Python formatting, so moving to such a service later is an export. Two versions sit side by side only while they are compared.

**25. The desktop app can show a library kept on another computer.** A Mac can run the whole library itself, or only show one kept on a server that stays on, such as a Mac mini. In that second mode the app starts no services and shows the server's web address, which the server publishes with Tailscale Serve. Identity is still the tailnet login, so no new account or password is needed. The window says "Connecting to" the server, and "Can't reach" with a retry when the server is away. Search, questions, recommendations and the Mac's model work all run on the server. The cost: the library is unavailable while the server is asleep or offline, and folders must be on the server, so a folder dropped on the laptop is copied rather than watched. Reconsider if the server must be reached without Tailscale, which would need a new access design.
