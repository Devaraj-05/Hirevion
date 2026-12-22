"""The coding result out of 100, worked out from the stored scores (ADR-0107)."""

from __future__ import annotations

from typing import Any

import pytest

from hirevion_core.evaluation.coding import WEIGHTS
from hirevion_core.evaluation.points import question_points, slot_points, with_points


def review(scores: dict[str, float], **extra: Any) -> dict[str, Any]:
    """A coding question as an evaluation stores it."""
    return {
        "question_id": "q1",
        "status": "scored",
        "score": 0.0,
        "criteria": {name: {"score": value} for name, value in scores.items()},
        **extra,
    }


def even(value: float) -> dict[str, float]:
    return dict.fromkeys(WEIGHTS, value)


def test_a_criterion_is_worth_its_weight_and_the_points_add_up_to_the_total() -> None:
    points = question_points(review(even(10.0)), WEIGHTS)
    assert points is not None and points.total == 100.0
    assert points.criteria == {name: float(weight) for name, weight in WEIGHTS.items()}
    assert points.available == points.criteria
    part = question_points(review(even(10.0) | {"correctness": 4.0}), WEIGHTS)
    assert part is not None and (part.criteria["correctness"], part.total) == (12.0, 82.0)


@pytest.mark.parametrize(
    "scores",
    [
        even(7.3),
        even(3.7) | {"space_complexity": 9.9},
        {name: 5.0 + index * 0.7 for index, name in enumerate(WEIGHTS)},
    ],
)
def test_points_have_one_decimal_and_always_add_up(scores: dict[str, float]) -> None:
    points = question_points(review(scores), WEIGHTS)
    assert points is not None
    assert round(sum(points.criteria.values()), 1) == points.total
    exact = sum(scores[name] / 10 * weight for name, weight in WEIGHTS.items())
    assert points.total == pytest.approx(exact, abs=0.05 + 1e-9)
    for name, value in points.criteria.items():
        assert round(value, 1) == value
        assert value == pytest.approx(scores[name] / 10 * WEIGHTS[name], abs=0.1)


def test_weights_an_older_evaluation_pinned_are_scaled_to_a_hundred() -> None:
    pinned = {"correctness": 3, "readability": 1}
    points = question_points(review({"correctness": 8.0, "readability": 6.0}), pinned)
    assert points is not None
    assert points.available == {"correctness": 75.0, "readability": 25.0}
    assert points.total == 75.0


def test_no_code_is_zero_and_an_excused_question_has_no_points() -> None:
    empty = question_points({"status": "no_code", "criteria": {}}, WEIGHTS)
    assert empty is not None and empty.total == 0.0 and set(empty.criteria.values()) == {0.0}
    assert question_points({"status": "interrupted", "criteria": {}}, WEIGHTS) is None


def test_the_interviews_total_is_the_mean_of_its_coding_questions() -> None:
    slot = {
        "status": "scored",
        "weights": WEIGHTS,
        "questions": [
            review(even(8.0)),
            review({}, status="no_code"),
            review({}, status="interrupted"),
        ],
    }
    assert slot_points(slot) == 40.0
    shown = with_points(slot)
    assert shown["points"] == 40.0
    assert [item["points"] for item in shown["questions"]] == [80.0, 0.0, None]
    correctness = shown["questions"][0]["criteria"]["correctness"]
    assert (correctness["points"], correctness["max_points"], correctness["score"]) == (24, 30, 8.0)
    assert "points" not in slot  # the stored entry isn't changed


def test_an_interview_without_coding_has_no_total() -> None:
    slot = {"status": "not_asked", "score": None, "questions": []}
    assert slot_points(slot) is None and with_points(slot)["points"] is None
    assert with_points({})["questions"] == []
