"""Typed decisions from a small model that returns probabilities instead of text (the Jev wire format, /v1/systemone).

This is the fast half of the system. It answers questions with a closed set of answers. Anything between the two
thresholds goes to the LLM, so accuracy depends on measured thresholds and not on trust in the model.
Open models that speak this format: tev1 and nimble on Ollama, pplx-decider and others on Ollaya.
"""
from functools import lru_cache

import httpx

from .. import db, log, record
from ..config import DOC_TYPES, settings
from ..tracing import model_call, run_id

_log = log.get()


def _unavailable(e: Exception, using: str) -> None:
    """Said once in five minutes. A decision model that is down would otherwise write a line for every claim."""
    if log.once("decide.unavailable"):
        _log.warning("decision.unavailable", exc=e, component="decide", detail=f"using {using}", code="MODEL_UNAVAILABLE")
MAX_QUESTIONS = 32
TYPE_HELP = {"book": "Cover, copyright page, contents, chapters", "paper": "Research paper with abstract, affiliations, references",
             "article": "Blog post, magazine or web article", "report": "Organisation's report, white paper or analysis",
             "slides": "Presentation slides", "email": "Email message with sender, recipient and subject", "other": "None of the above, such as a letter, form or notes"}


@lru_cache
def _http() -> httpx.Client:
    return httpx.Client(timeout=60, event_hooks=record.outgoing("model_service", "DECISION_BASE_URL names a computer outside"))


def enabled() -> bool:
    return bool(settings().decision_model) and settings().model_provider != "offline"


def ask(state: dict, questions: dict[str, dict]) -> dict[str, dict]:
    """One request, many independent questions about the same state."""
    s = settings()
    answers = {}
    names = list(questions)
    for i in range(0, len(names), MAX_QUESTIONS):
        with model_call("decide", s.decision_model, address=s.decision_base_url) as usage:
            r = _http().post(s.decision_base_url.rstrip("/") + "/v1/systemone", headers={"Authorization": f"Bearer {s.model_api_key}"},
                             json={"model": s.decision_model, "state": state, "questions": {n: questions[n] for n in names[i:i + MAX_QUESTIONS]}})
            r.raise_for_status()
            body = r.json()
            usage["in"] = body.get("usage", {}).get("input_tokens", 0)
        answers |= body["answers"]
    return answers


def _support_question(claim: str) -> dict:
    # The option text carries the meaning. These models tend to follow option names over surrounding instructions.
    return {"type": "noul", "instructions": f"Do the passages support this statement? Statement: {claim}",
            "criteria": {"true": "The passages state or directly imply the statement", "false": "The passages contradict the statement or do not say it"}}


def probability(claim: str, passage: str) -> float:
    return ask({"passages": passage}, {"q": _support_question(claim)})["q"]["noul"]


def _judge(p: float) -> bool | None:
    s = settings()
    return True if p >= s.decide_yes_at else False if p <= s.decide_no_at else None


def _record(kind: str, subject: str, p: float, verdict: bool | None) -> None:
    db.rows("INSERT INTO decisions (run_id, kind, model, subject, probability, accepted, final) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (run_id.get(), kind, settings().decision_model, subject[:500], p, verdict is not None, verdict))


def settle(results: dict[str, bool], kind: str) -> None:
    """Stores the LLM's verdict next to the probability it overruled or confirmed. This is where labels come from."""
    if enabled():
        for subject, final in results.items():
            db.rows("UPDATE decisions SET final=%s WHERE run_id=%s AND kind=%s AND subject=%s AND NOT accepted", (final, run_id.get(), kind, subject[:500]))


def supported(claims: list[tuple[str, list[dict]]]) -> list[bool | None]:
    """True, False or None (ask the LLM) for each claim against its own cited passages."""
    out: list[bool | None] = []
    for claim, cited in claims:
        verdict = None
        if enabled():
            try:
                p = probability(claim, "\n\n".join(e["text"][:3500] for e in cited))
                verdict = _judge(p)
                _record("support", claim, p, verdict)
            except (httpx.HTTPError, KeyError) as e:
                _unavailable(e, "the LLM")
        out.append(verdict)
    return out


def sufficient(question: str, parts: list[str], evidence: list[dict]) -> bool:
    """True only when every part of the question is confidently covered. Otherwise the LLM reflects and plans more searches."""
    if not enabled() or not parts or not evidence:
        return False
    try:
        answers = ask({"question": question, "passages": [e["text"][:1200] for e in evidence]}, {
            f"part_{i}": {"type": "noul", "instructions": f"Do the passages contain enough to answer this part: {p}",
                          "criteria": {"true": "The passages answer this part", "false": "The answer to this part is missing"}} for i, p in enumerate(parts)})
        ps = [answers[f"part_{i}"]["noul"] for i in range(len(parts))]
    except (httpx.HTTPError, KeyError) as e:
        _unavailable(e, "the LLM")
        return False
    done = all(_judge(p) is True for p in ps)
    for part, p in zip(parts, ps):
        _record("sufficient", part, p, True if done else None)
    return done


def doc_type(name: str, pages: int, text: str) -> tuple[str, float] | None:
    """The type and its probability, or None when the vision model should look."""
    if not enabled():
        return None
    try:
        a = ask({"file_name": name, "page_count": pages, "first_pages": text[:6000]},
                {"type": {"type": "choice", "instructions": "What kind of document is this?", "criteria": {t: TYPE_HELP[t] for t in DOC_TYPES}}})["type"]
        best, p = a["choice"], a["probabilities"][a["choice"]]
    except (httpx.HTTPError, KeyError) as e:
        _unavailable(e, "vision")
        return None
    verdict = _judge(p)
    _record("doc_type", f"{name}: {best}", p, verdict)
    return (best, p) if verdict else None
