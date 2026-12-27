"""Evals, component by component, then end to end. Every run is stored so a change can be compared with the last one.

Golden questions live in evals/golden.jsonl: {question, document, page, answerable, reviewed}.
`document` is a title, so the file survives a rebuilt database. An unanswerable question has no document.
"""
import json
import math
import random
import statistics
import time
from pathlib import Path

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from . import db, prompts
from .agent import ask
from .config import settings
from .llm import decide, models
from .retrieval import diagnose, recommend
from .retrieval.search import Scope, search_passages

GOLDEN = Path(__file__).resolve().parents[1] / "evals" / "golden.jsonl"
USER = "eval"


def load_golden(include_unreviewed: bool = False) -> list[dict]:
    items = [json.loads(x) for x in GOLDEN.read_text().splitlines() if x.strip()]
    return [i for i in items if i.get("reviewed") or include_unreviewed]


def _save(suite: str, metrics: dict, failures: list, **config) -> dict:
    s = settings()
    config |= {"embed": s.embed_name, "chat": "offline" if models.is_offline() else s.chat_model, "rerank": s.rerank_model}
    db.rows("INSERT INTO eval_runs (suite, config, metrics, failures) VALUES (%s,%s,%s,%s)", (suite, Jsonb(config), Jsonb(metrics), Jsonb(failures)))
    return {"suite": suite, "config": config, "metrics": metrics, "failures": failures}


def _hit(p, g: dict) -> bool:
    return p.title == g["document"] and p.page == g["page"]


def retrieval(k: int = 10, include_unreviewed: bool = False) -> dict:
    """Each retriever alone and combined, on the same questions. A hit is the right page of the right document."""
    golden = [g for g in load_golden(include_unreviewed) if g.get("document")]
    metrics, failures, by_mode = {}, [], {}
    for mode in ("keyword", "meaning", "hybrid"):
        ranks, ms = [], []
        for g in golden:
            t = time.perf_counter()
            hits = search_passages(g["question"], Scope(USER), k=k, mode=mode)
            ms.append((time.perf_counter() - t) * 1000)
            rank = next((r for r, p in enumerate(hits, 1) if _hit(p, g)), None)
            ranks.append(rank)
            if rank is None and mode == "hybrid":
                failures.append({"question": g["question"], "expected": f"{g['document']} p{g['page']}", "got": [f"{p.title} p{p.page}" for p in hits[:3]]})
        by_mode[mode] = ranks
        n = max(len(ranks), 1)
        metrics[mode] = {"recall@1": sum(r == 1 for r in ranks) / n, "recall@5": sum(r is not None and r <= 5 for r in ranks) / n,
                         f"recall@{k}": sum(r is not None for r in ranks) / n, "mrr": sum(1 / r for r in ranks if r) / n,
                         f"ndcg@{k}": sum(1 / math.log2(r + 1) for r in ranks if r) / n,
                         "p50_ms": statistics.median(ms or [0]), "p95_ms": sorted(ms or [0])[int(len(ms) * 0.95) - 1 if len(ms) > 1 else 0]}
        metrics[mode] = {a: round(b, 3) for a, b in metrics[mode].items()}
    # An average can rise while some questions get worse. Those are the ones a user will report.
    moves = [(g["question"], k_ or k + 1, h or k + 1) for g, k_, h in zip(golden, by_mode["keyword"], by_mode["hybrid"])]
    helped = [q for q, old, new in moves if new < old]
    hurt = [{"question": q, "keyword rank": old, "hybrid rank": new} for q, old, new in moves if new > old]
    return _save("retrieval", metrics, failures, questions=len(golden), helped=len(helped), hurt=hurt)


def answers(include_unreviewed: bool = False) -> dict:
    """Runs the agent and blames each failure on the first component that broke. That column decides what to fix next."""
    failures, rows = [], []
    for g in load_golden(include_unreviewed):
        r = ask(g["question"], Scope(USER))
        answered, c = r["checks"]["answered"], r["checks"]
        row = {"answerable": g["answerable"], "answered": answered, "latency": r["latency_ms"], "claims": c["claims"], "supported": c.get("supported", 0)}
        cause = None
        if not g["answerable"]:
            cause = "should have declined" if answered else None
        else:
            in_evidence = any(s["title"] == g["document"] and s["page"] == g["page"] for s in r["sources"])
            row["cited_right_page"] = any(s["cited"] and s["title"] == g["document"] and s["page"] == g["page"] for s in r["sources"])
            if not row["cited_right_page"]:
                exists = db.one("SELECT 1 AS x FROM chunks c JOIN documents d ON d.id=c.document_id WHERE d.title=%s AND c.page_no=%s LIMIT 1", (g["document"], g["page"]))
                cause = "extraction" if not exists else "retrieval" if not in_evidence else "writing"
            elif c["unsupported"]:
                cause = "unsupported statement"
        if cause:
            failures.append({"question": g["question"], "cause": cause, "run": r["id"], "answer": r["answer"][:300]})
        rows.append(row)
    yes, no = [r for r in rows if r["answerable"]], [r for r in rows if not r["answerable"]]
    claims = sum(r["claims"] for r in rows)
    causes = {}
    for f in failures:
        causes[f["cause"]] = causes.get(f["cause"], 0) + 1
    metrics = {"cites the right page": _rate(yes, "cited_right_page"), "statements supported": round(sum(r["supported"] for r in rows) / claims, 3) if claims else None,
               "declines when it should": round(sum(not r["answered"] for r in no) / len(no), 3) if no else None,
               "p50_ms": statistics.median([r["latency"] for r in rows] or [0]), "failure causes": causes}
    return _save("answers", metrics, failures, questions=len(rows), prompts={n: prompts.label(n) for n in ("plan", "reflect", "write", "verify") if not models.is_offline()})


def _rate(items, key):
    return round(sum(bool(r[key]) for r in items) / len(items), 3) if items else None


def decision_model(max_error: float = 0.05) -> dict:
    """Is the probability worth acting on? Thresholds are chosen on one half of the labels and scored on the other."""
    path = GOLDEN.with_name("decisions.jsonl")
    items = [json.loads(x) for x in path.read_text().splitlines() if x.strip()]
    t = time.perf_counter()
    ps = [decide.probability(i["claim"], i["passage"]) for i in items]
    ms = (time.perf_counter() - t) * 1000 / max(len(items), 1)
    pairs = [(p, i["supported"]) for p, i in zip(ps, items)]
    tune, test = pairs[::2], pairs[1::2]
    yes_at, no_at = thresholds(tune, max_error)
    taken = [(p >= yes_at, y) for p, y in test if p >= yes_at or p <= no_at]
    pos, neg = [p for p, y in pairs if y], [p for p, y in pairs if not y]
    metrics = {"labels": len(pairs), "accuracy at 0.5": round(sum((p >= 0.5) == y for p, y in pairs) / len(pairs), 3),
               "brier": round(sum((p - y) ** 2 for p, y in pairs) / len(pairs), 3), "calibration error": round(calibration_error(pairs), 3),
               "auroc": round(sum((a > b) + 0.5 * (a == b) for a in pos for b in neg) / (len(pos) * len(neg)), 3) if pos and neg else None,
               "DECIDE_YES_AT": yes_at, "DECIDE_NO_AT": no_at, "decided without the LLM": f"{len(taken)} of {len(test)} held-out",
               "wrong among those": sum(a != y for a, y in taken), "ms per decision": round(ms, 1)}
    if len(pairs) < 200:
        metrics["note"] = "Too few labels to trust these thresholds. Aim for 200 or more from your own runs before leaving the defaults."
    return _save("decisions", metrics, [i | {"p": round(p, 3)} for p, i in zip(ps, items) if (p >= 0.5) != i["supported"]], model=settings().decision_model)


def thresholds(pairs: list[tuple[float, bool]], max_error: float) -> tuple[float, float]:
    """The widest accept and reject zones whose error stays under the limit. Out of range means never."""
    yes = next((p for p in sorted({p for p, _ in pairs if p >= 0.5}) if _error([y for q, y in pairs if q >= p], True) <= max_error), 1.01)
    no = next((p for p in sorted({p for p, _ in pairs if p < 0.5}, reverse=True) if _error([y for q, y in pairs if q <= p], False) <= max_error), -0.01)
    return round(yes, 3), round(no, 3)


def _error(labels: list[bool], expected: bool) -> float:
    return sum(y != expected for y in labels) / len(labels)


def calibration_error(pairs: list[tuple[float, bool]], bins: int = 5) -> float:
    total = 0.0
    for b in range(bins):
        inside = [(p, y) for p, y in pairs if min(int(p * bins), bins - 1) == b]
        if inside:
            total += abs(sum(p for p, _ in inside) - sum(y for _, y in inside)) / len(pairs)
    return total


def reports() -> dict:
    """Runs every open "can't find it" report again and closes the ones search now answers on the first page."""
    open_reports = db.rows("SELECT * FROM search_reports WHERE fixed_at IS NULL ORDER BY id")
    fixed = []
    for r in open_reports:
        now = diagnose.diagnose(r["query"], r["looking_for"], r["user_id"], record=False)
        if now["cause"] == "shown":
            db.rows("UPDATE search_reports SET fixed_at=now() WHERE id=%s", (r["id"],))
            fixed.append(r["query"])
    return _save("reports", {"open before": len(open_reports), "fixed now": len(fixed)}, [{"fixed": q} for q in fixed])


def identification() -> dict:
    """Predicted type against the reader's corrections and confirmations."""
    rows = db.rows("SELECT title, doc_type AS actual, type_evidence->>'predicted' AS predicted, type_evidence->'rules'->>'doc_type' AS rules FROM documents WHERE type_source='user'")
    metrics = {"labelled": len(rows)}
    if rows:
        metrics |= {"accuracy": round(sum(r["actual"] == r["predicted"] for r in rows) / len(rows), 3),
                    "rules alone": round(sum(r["actual"] == r["rules"] for r in rows) / len(rows), 3)}
    return _save("identification", metrics, [r for r in rows if r["actual"] != r["predicted"]])


def recommendations(user: str, k: int = 10) -> dict:
    """Time-split replay: at each first open, would the list built from earlier events have contained it?"""
    opens = db.rows("SELECT document_id, min(created_at) AS at FROM events WHERE user_id=%s AND kind='open' GROUP BY 1 ORDER BY 2", (user,))
    test = opens[len(opens) // 2:][-100:]
    if len(opens) < 20:
        return {"suite": "recommendations", "metrics": {"opens so far": len(opens)}, "note": "Needs at least 20 opened documents before a replay means anything."}
    hits = [next((r for r, d in enumerate(recommend.recommend(user, k, before=o["at"]), 1) if d["id"] == o["document_id"]), None) for o in test]
    return _save("recommendations", {f"hit@{k}": round(sum(h is not None for h in hits) / len(test), 3), "mrr": round(sum(1 / h for h in hits if h) / len(test), 3)}, [], opens=len(test))


class DraftQuestion(BaseModel):
    question: str
    usable: bool


def draft_golden(n: int = 50) -> int:
    """Writes candidate questions from random passages. They count only after a person sets reviewed to true."""
    if models.is_offline():
        raise RuntimeError("Drafting questions needs a chat model")
    picks = db.rows("""SELECT c.text, c.page_no, d.title FROM chunks c JOIN documents d ON d.id=c.document_id JOIN collections k ON k.name=d.collection
                       WHERE k.ai_enabled AND c.tokens > 120 ORDER BY random() LIMIT %s""", (n,))
    out = []
    for p in picks:
        d = models.ask_json("draft_golden", DraftQuestion, prompts.get("draft_golden"), f"{p['title']}\n\n{p['text']}")
        if d.usable:
            out.append({"question": d.question, "document": p["title"], "page": p["page_no"], "answerable": True, "reviewed": False})
    random.shuffle(out)
    with GOLDEN.open("a") as f:
        f.writelines(json.dumps(o) + "\n" for o in out)
    return len(out)


def check_gate(result: dict, baseline: dict | None, tolerance: float = 0.02) -> list[str]:
    """Names every retrieval metric that dropped by more than the tolerance. Used in CI and before a model change."""
    if not baseline:
        return []
    now, old = result["metrics"]["hybrid"], baseline["metrics"]["hybrid"]
    return [f"{m} fell from {old[m]} to {now[m]}" for m in now if not m.endswith("_ms") and now[m] < old.get(m, 0) - tolerance]
