"""How sure a figure is. A percentage without its range says more than was measured."""
import math
import random


def interval(hits: int, n: int) -> list[float]:
    """The 95% range for a rate (Wilson, 1927). With twenty questions it is wide, and that is the point of showing it."""
    if not n:
        return [0.0, 1.0]
    z, p = 1.96, hits / n
    middle, half = p + z * z / (2 * n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(max((middle - half) / (1 + z * z / n), 0), 3), round(min((middle + half) / (1 + z * z / n), 1), 3)]


def of_groups(groups: list[tuple[float, int]], rounds: int = 2000) -> list[float] | None:
    """The 95% range of a sum over a sum, such as statements that come several from one answer. Whole answers are drawn again, because the statements of one answer
    rise and fall together, and to count them one by one would promise too much. When every group is all right or all wrong in the same way there is nothing to draw, so the groups are counted as single cases."""
    groups = [g for g in groups if g[1]]
    if not groups:
        return None
    if (alike := {part / whole for part, whole in groups}) <= {0} or alike <= {1}:
        return interval(len(groups) * int(alike == {1}), len(groups))
    draw = random.Random(0)
    found = sorted(sum(p for p, _ in s) / sum(w for _, w in s) for s in (draw.choices(groups, k=len(groups)) for _ in range(rounds)))
    return [round(found[int(rounds * 0.025)], 3), round(found[int(rounds * 0.975) - 1], 3)]


def against(range_: list[float], goal: float, more: bool) -> str:
    """Met or missed only when the whole range is on that side of the goal."""
    low, high = range_
    if (low >= goal) if more else (high <= goal):
        return "met"
    return "missed" if ((high < goal) if more else (low > goal)) else "open"
