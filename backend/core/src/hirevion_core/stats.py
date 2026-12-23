"""Small statistics with their uncertainty: a share's range, and how two measures go together."""

from __future__ import annotations

import math
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass

Interval = tuple[float, float]
Z95 = 1.959964


def wilson(k: int, n: int) -> Interval:
    """The 95% interval of a share: right for small counts and for 0 of n, where the usual one
    claims to be certain."""
    if n == 0:
        return 0.0, 1.0
    z, share = Z95, k / n
    middle = share + z * z / (2 * n)
    spread = z * math.sqrt(share * (1 - share) / n + z * z / (4 * n * n))
    scale = 1 + z * z / n
    return max(0.0, (middle - spread) / scale), min(1.0, (middle + spread) / scale)


def ranks(values: Sequence[float]) -> list[float]:
    """Each value's place, from 1; equal values share the middle of theirs."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    out = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and values[order[end + 1]] == values[order[start]]:
            end += 1
        for position in range(start, end + 1):
            out[order[position]] = (start + end) / 2 + 1
        start = end + 1
    return out


@dataclass(frozen=True, slots=True)
class Correlation:
    value: float
    low: float
    high: float
    """The 95% range."""
    people: int
    groups: int


def correlation_within[G: Hashable](
    rows: Iterable[tuple[G, float, float]], *, least: int = 5
) -> Correlation | None:
    """Whether two measures put people in the same order, compared inside each group only (a job),
    so that a job with high scores and good people doesn't look like a link. With one group it is
    Spearman's rank correlation. Groups with fewer than `least` people are left out. None when
    nobody is left, or one of the measures is the same for everybody.

    The range is Fisher's, with Bonett and Wright's spread for ranks (2000); each further group
    costs one person of the count, for its own middle."""
    grouped: dict[G, list[tuple[float, float]]] = {}
    for group, x, y in rows:
        grouped.setdefault(group, []).append((x, y))
    used = [pairs for pairs in grouped.values() if len(pairs) >= least]
    both = spread_x = spread_y = 0.0
    for pairs in used:
        # Places from 0 to 1, so a large job's don't outweigh a small one's.
        n, middle = len(pairs), (len(pairs) + 1) / 2
        xs = [(place - middle) / n for place in ranks([x for x, _ in pairs])]
        ys = [(place - middle) / n for place in ranks([y for _, y in pairs])]
        both += sum(x * y for x, y in zip(xs, ys, strict=True))
        spread_x += sum(x * x for x in xs)
        spread_y += sum(y * y for y in ys)
    people = sum(len(pairs) for pairs in used)
    counted = people - (len(used) - 1)
    if spread_x == 0 or spread_y == 0 or counted <= 3:
        return None
    value = max(-1.0, min(1.0, both / math.sqrt(spread_x * spread_y)))
    if abs(value) > 0.999999:
        return Correlation(value, value, value, people, len(used))
    middle_z = math.atanh(value)
    error = Z95 * math.sqrt((1 + value * value / 2) / (counted - 3))
    return Correlation(
        value, math.tanh(middle_z - error), math.tanh(middle_z + error), people, len(used)
    )


__all__ = ["Correlation", "Interval", "correlation_within", "ranks", "wilson"]
