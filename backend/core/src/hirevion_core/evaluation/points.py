"""The coding result out of 100 (ADR-0107).

The reviewer scores each criterion from 0 to 10 and the criteria's weights add up to 100, so a
criterion is worth `score / 10 x weight` points and the total is out of 100. The points are worked
out here, from the scores an evaluation stored, every time they are shown: nothing new is saved,
so an evaluation made before this shows them too, and the API, the reports and the overall score
can't disagree.

Points have at most one decimal. The total is rounded from the exact sum, and the criteria are
rounded so that they add up to it exactly (the largest remainders are rounded up).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

TOTAL = 100
_TENTH = Decimal("0.1")


@dataclass(frozen=True, slots=True)
class CodingPoints:
    total: float
    """Out of 100."""
    criteria: dict[str, float] = field(default_factory=dict)
    """The points each criterion earned."""
    available: dict[str, float] = field(default_factory=dict)
    """The points each criterion is worth."""


def _shares(weights: Mapping[str, Any]) -> dict[str, Decimal]:
    """The weights as points out of 100 (they already are, unless an evaluation pinned others)."""
    given = {name: Decimal(str(value)) for name, value in weights.items() if float(value) > 0}
    whole = sum(given.values(), Decimal(0))
    if whole <= 0:
        return {}
    return {name: value * TOTAL / whole for name, value in given.items()}


def question_points(review: Mapping[str, Any], weights: Mapping[str, Any]) -> CodingPoints | None:
    """A coding question's points, from its stored review and the weights stored with it. None
    when it was not reviewed (an excused question, or an evaluation still under way)."""
    status = review.get("status")
    shares = _shares(weights)
    available = {
        name: float(value.quantize(_TENTH, ROUND_HALF_UP)) for name, value in shares.items()
    }
    if status == "no_code":
        return CodingPoints(0.0, dict.fromkeys(shares, 0.0), available)
    if status != "scored":
        return None
    criteria = review.get("criteria") or {}
    exact = {
        name: Decimal(str((criteria.get(name) or {}).get("score") or 0)) * share / 10
        for name, share in shares.items()
    }
    total = sum(exact.values(), Decimal(0)).quantize(_TENTH, ROUND_HALF_UP)
    rounded = {name: value.quantize(_TENTH, ROUND_FLOOR) for name, value in exact.items()}
    spare = int((total - sum(rounded.values(), Decimal(0))) / _TENTH)
    by_remainder = sorted(exact, key=lambda name: rounded[name] - exact[name])
    for name in by_remainder[: max(0, spare)]:
        rounded[name] += _TENTH
    return CodingPoints(
        float(total), {name: float(value) for name, value in rounded.items()}, available
    )


def slot_points(slot: Mapping[str, Any]) -> float | None:
    """The interview's coding total out of 100: the mean of its coding questions' totals. None
    when no coding question was reviewed."""
    weights = slot.get("weights") or {}
    totals = [
        Decimal(str(points.total))
        for item in slot.get("questions") or []
        if (points := question_points(item, weights)) is not None
    ]
    if not totals:
        return None
    mean = sum(totals, Decimal(0)) / len(totals)
    return float(mean.quantize(_TENTH, ROUND_HALF_UP))


def with_points(slot: Mapping[str, Any]) -> dict[str, Any]:
    """An evaluation's coding entry with its points: `points` on the entry, on each question and
    on each criterion (beside `max_points`, what the criterion is worth)."""
    weights = slot.get("weights") or {}
    questions = []
    for item in slot.get("questions") or []:
        points = question_points(item, weights)
        criteria = {
            name: {
                **value,
                "points": points.criteria.get(name) if points else None,
                "max_points": points.available.get(name) if points else None,
            }
            for name, value in (item.get("criteria") or {}).items()
        }
        questions.append({**item, "criteria": criteria, "points": points.total if points else None})
    return {**slot, "points": slot_points(slot), "questions": questions}
