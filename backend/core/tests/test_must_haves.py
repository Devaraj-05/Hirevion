"""Whom a job's must-haves turn away, and when there are too many (audit Q32, ADR-0133)."""

from __future__ import annotations

from typing import Any

from hirevion_core.screening.must_haves import LIMIT, count, warnings_of


def gate(key: str, on_fail: str = "not_eligible") -> dict[str, Any]:
    return {"key": key, "kind": "skill", "label": key.upper(), "on_fail": on_fail}


def test_each_one_says_whom_it_turns_away_alone() -> None:
    found = count(
        [gate("python"), gate("kafka"), gate("degree", "review")],
        [
            {"python": "pass", "kafka": "pass", "degree": "pass"},
            {"python": "pass", "kafka": "fail", "degree": "pass"},
            {"python": "pass", "kafka": "fail", "degree": "fail"},
            {"python": "fail", "kafka": "fail", "degree": "unknown"},
            {"python": "pass", "kafka": "pass", "degree": "fail"},
        ],
    )
    # A requirement that asks a person to look turns nobody away.
    assert (found.checked, found.turned_away) == (5, 3)
    figures = {item.key: (item.failed, item.alone) for item in found.items}
    assert figures == {"python": (1, 0), "kafka": (3, 2), "degree": (2, 0)}
    assert found.warnings == []


def test_people_checked_before_a_must_have_was_added_do_not_count() -> None:
    found = count(
        [gate("python"), gate("rust")], [{"python": "fail"}, {"python": "pass", "rust": "fail"}]
    )
    assert (found.checked, found.turned_away) == (1, 1)


def test_more_than_five_is_too_many() -> None:
    assert warnings_of(LIMIT, 0, 0) == []
    assert warnings_of(LIMIT + 1, 0, 0) == ["too_many"]


def test_turning_nearly_everybody_away_is_a_warning_with_enough_people() -> None:
    assert warnings_of(2, 9, 9) == []
    assert warnings_of(2, 10, 8) == ["turns_most_away"]
    assert warnings_of(2, 10, 7) == []
    assert warnings_of(6, 50, 45) == ["too_many", "turns_most_away"]


def test_a_job_without_must_haves_has_nothing_to_say() -> None:
    found = count([], [{}])
    assert (found.items, found.turned_away, found.warnings) == ([], 0, [])
