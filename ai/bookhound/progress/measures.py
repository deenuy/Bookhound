"""How good one ranking is, and how sure the average over many questions is.

The unit is the page. A second passage from a page that is already listed counts for nothing, so a long chapter can not fill the first ten places.
A page named by the index is graded 1, and a page inside a longer discussion that the index gives as a range is graded 2. Each measure is the usual one
for a test collection, with k = 10: nDCG weights the right pages by how high they stand, recall counts how many of them are in the first ten,
and MRR counts how soon the first one comes.

The 95% range comes from drawing books again, with repeats, and not single questions. Questions from one book share its words and its index,
so they rise and fall together. A range from questions alone would be too narrow.
"""
import math

import numpy as np

K = 10
DRAWS = 10_000
SEED = 1          # the same draws every time, so that two runs can be compared
ENOUGH_BOOKS = 10  # fewer books than this and a difference gets no verdict
MEASURES = (f"ndcg@{K}", f"recall@{K}", f"mrr@{K}")


def scores(ranked: list[str], grades: dict[str, int]) -> dict[str, float]:
    """`ranked` lists pages, best first. `grades` maps each right page to 1 or 2. A page with no grade is wrong."""
    top = list(dict.fromkeys(ranked))[:K]
    gains = [2 ** grades.get(p, 0) - 1 for p in top]
    ideal = sorted((2 ** g - 1 for g in grades.values() if g > 0), reverse=True)[:K]
    dcg = sum(g / math.log2(i + 1) for i, g in enumerate(gains, 1))
    best = sum(g / math.log2(i + 1) for i, g in enumerate(ideal, 1))
    found = sum(grades.get(p, 0) > 0 for p in top)
    total = sum(g > 0 for g in grades.values())
    first = next((i for i, p in enumerate(top, 1) if grades.get(p, 0) > 0), None)
    return {f"ndcg@{K}": dcg / best if best else 0.0, f"recall@{K}": found / total if total else 0.0, f"mrr@{K}": 1 / first if first else 0.0}


def _clusters(groups: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """Which book each question belongs to, as a number, and how many books there are."""
    books = {b: i for i, b in enumerate(dict.fromkeys(groups))}
    return np.array([books[b] for b in groups]), len(books)


def _draw(x: np.ndarray, groups: list[str]) -> tuple[float, int, np.ndarray]:
    """The mean of x, the number of books, and the mean of x for each of the DRAWS draws of books."""
    which, books = _clusters(groups)
    sums, counts = np.bincount(which, weights=x, minlength=books), np.bincount(which, minlength=books)
    pick = np.random.default_rng(SEED).integers(0, books, (DRAWS, books))
    return float(x.mean()), books, sums[pick].sum(axis=1) / counts[pick].sum(axis=1)


def summarise(x: np.ndarray, groups: list[str]) -> dict:
    """The mean with its 95% range. The range is None with fewer than two books, because a range of one book says nothing."""
    if not len(x):
        return {"mean": None, "low": None, "high": None}
    mean, books, means = _draw(x, groups)
    if books < 2:
        return {"mean": round(mean, 4), "low": None, "high": None}
    low, high = np.percentile(means, [2.5, 97.5])
    return {"mean": round(mean, 4), "low": round(float(low), 4), "high": round(float(high), 4)}


def change(new: np.ndarray, old: np.ndarray, groups: list[str]) -> dict:
    """How much a measure moved on the same questions, with its 95% range. 'better' only when the whole range is above zero, 'worse' only when it is below."""
    if not len(new):
        return {"difference": None, "low": None, "high": None, "verdict": "too few books to judge"}
    mean, books, moves = _draw(new - old, groups)
    if books < ENOUGH_BOOKS:
        return {"difference": round(mean, 4), "low": None, "high": None, "verdict": "too few books to judge"}
    low, high = (round(float(v), 4) for v in np.percentile(moves, [2.5, 97.5]))
    verdict = "better" if low > 0 else "worse" if high < 0 else "no clear difference"
    return {"difference": round(mean, 4), "low": low, "high": high, "verdict": verdict}
