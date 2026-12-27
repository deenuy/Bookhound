# Roadmap

What comes next and why. There are no dates, because the order depends on what evals and real use show. Work is tracked in the milestones of the same names.

## 0.4 Runs on a Mac

Everything so far was tested on Linux with small sample libraries.

- Run the services, the desktop app and the Mac mini scripts on a Mac, and fix what breaks.
- Test with real Ollama models, and publish the time taken and the memory used.
- Load a few hundred real documents, then a few thousand, and report where it slows down.
- Add automated tests for `api/`, `web/` and `desktop/`.

## 0.5 Better ranking

- Try a BM25 extension against Postgres full text on the same questions. Decision 2 in [docs/DECISIONS.md](docs/DECISIONS.md) explains why this is first.
- Grow the reviewed question set, so that a change can be judged on more than a sample library.
- Compare decision models with `bookhound eval decisions`.

## Later

- Read tables and figures as more than plain text.
- Short structured records, such as contacts and matters, as a kind of content.
- Compare two rankers on live searches by interleaving their results.
- A learned ranker, once there are enough clicks to train one.
- Move chunking and header removal to Rust, but only if profiling shows that it matters.

## Not planned

A hosted or multi-tenant service, access from the public internet, telemetry, agent tools that write or act, collaborative filtering, and a graph database. The reasons are in [docs/DECISIONS.md](docs/DECISIONS.md).

To suggest something, open a feature request and describe the problem before the solution.
