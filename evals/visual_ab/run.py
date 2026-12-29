"""Step 1. Asks every question both ways, several times, and keeps everything that came back.

A is running text and B is typed blocks. Both run the same graph, with the same model, books and settings, at temperature 0 with a fixed seed.
The two follow each other directly and take turns in going first, because a computer that is busy with something else would otherwise slow down one of them.

usage: python run.py FOLDER [--times 3] [--only id,id]     A second call with the same folder goes on where the first one stopped.
"""
import argparse
import contextlib
import json
import sys
import time
from pathlib import Path

import yaml

from bookhound import db, provenance, tracing
from bookhound.agent import ask
from bookhound.config import settings
from bookhound.llm import models
from bookhound.retrieval.search import Scope

HERE = Path(__file__).parent
MODES = {"A": "prose", "B": "blocks"}
SEED = 7


def tagged(case: dict, mode: str, times: int):
    if not tracing.client():
        return contextlib.nullcontext()
    from langfuse import propagate_attributes
    return propagate_attributes(tags=["eval:visual_ab", f"mode:{mode}", f"case_id:{case['id']}", f"intent:{case['intent']}", f"repeat:{times}"])


def once(case: dict, mode: str, repeat: int) -> dict:
    settings().answer_mode = MODES[mode]
    history, thread = [], None
    with tagged(case, mode, repeat):
        if case.get("first"):
            before = ask(case["first"], Scope("eval"))
            history, thread = [{"question": case["first"], "answer": before["answer"]}], before["id"]
        seen, start = {}, time.monotonic()

        def emit(e: dict) -> None:
            at = int((time.monotonic() - start) * 1000)
            if e["type"] == "step":
                seen.setdefault("progress", at)
            if e["type"] == "token" or (e["type"] == "blocks" and e["blocks"]):
                seen.setdefault("text", at)
            if e["type"] == "done":
                seen.setdefault("done", at)

        r = ask(case["ask"], Scope("eval"), history=history, emit=emit, thread_id=thread, follow_ups=repeat == 1)  # the buttons are only needed for the pictures
    calls = db.rows("SELECT purpose, ok, input_tokens AS i, output_tokens AS o, latency_ms AS ms FROM model_calls WHERE run_id=%s ORDER BY id", (r["id"],))
    return {"case": case["id"], "intent": case["intent"], "mode": mode, "repeat": repeat, "question": case["ask"], "run": r["id"], "trace": r["id"].replace("-", ""), "answer": r["answer"], "answer_blocks": r["answer_blocks"],
            "sources": r["sources"], "steps": r["steps"], "checks": r["checks"], "latency_ms": r["latency_ms"], "first_progress_ms": seen.get("progress"), "first_text_ms": seen.get("text"), "calls": calls}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--times", type=int, default=3)
    p.add_argument("--only", default="")
    a = p.parse_args()
    cases = yaml.safe_load((HERE / "cases.yaml").read_text())
    missing = [c["id"] for c in cases if c.get("holds") and not db.one("SELECT 1 AS x FROM chunks WHERE fts @@ websearch_to_tsquery('english', %s) LIMIT 1", (c["holds"],))]
    if missing or len({c["id"] for c in cases}) != len(cases):
        sys.exit(f"No passage of the library holds the words of these questions, so they can not be answered: {missing}")
    raw = a.folder / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    options = models._options
    models._options = lambda: options() | {"temperature": 0, "seed": SEED}  # only in this process
    (a.folder / "setup.json").write_text(json.dumps({"made_with": provenance.made_with(), "temperature": 0, "seed": SEED, "times": a.times, "cases": len(cases), "started": time.strftime("%Y-%m-%d %H:%M")}, indent=1))
    for repeat in range(1, a.times + 1):
        for k, case in enumerate(cases):
            if a.only and case["id"] not in a.only.split(","):
                continue
            for mode in "AB" if (k + repeat) % 2 else "BA":
                file = raw / f"{case['id']}_{mode}_{repeat}.json"
                if file.exists():
                    continue
                try:
                    r = once(case, mode, repeat)
                except Exception as e:  # one failed answer is a result too
                    r = {"case": case["id"], "intent": case["intent"], "mode": mode, "repeat": repeat, "question": case["ask"], "error": f"{type(e).__name__}: {e}"[:300]}
                file.write_text(json.dumps(r, ensure_ascii=False, indent=1))
                print(case["id"], mode, repeat, r.get("latency_ms"), r.get("error", ""), flush=True)
    tracing.flush()
    db.pool().close()


if __name__ == "__main__":
    main()
