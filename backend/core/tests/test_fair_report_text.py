"""What the reports say in words (ADR-0107): the draft a candidate may read leaves out scores,
integrity signals and how they speak; the coding report gives points, traces and mistakes with
their lines."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from hirevion_core.evaluation.points import with_points
from hirevion_core.reports.coding import _criteria_table, _defect_blocks, question_line
from hirevion_core.reports.visible import (
    NEXT_STEP,
    _sentences,
    coding_feedback,
    releasable,
    text_warnings,
)

WEIGHTS = {"correctness": 30, "approach": 20, "edge_cases": 50}


def finding(text: str, supported: bool = True) -> dict[str, Any]:
    return {"text": text, "supported": supported}


def test_a_draft_leaves_out_what_a_candidate_must_not_read() -> None:
    findings = [
        finding("Scored 8 of 10 on SQL."),
        finding("Strong accent made some answers hard to follow."),
        finding("Pasted code from another window."),
        finding("Explained indexes well, with no quote to show it.", supported=False),
        finding("Explained query plans with a worked example."),
        finding("Weighed a cache against a queue."),
        finding("Named the trade-offs of replication."),
        finding("Wrote clear steps."),
    ]
    # Three at most, taken from the ones that may be shown.
    assert _sentences(findings) == [
        "Explained query plans with a worked example.",
        "Weighed a cache against a queue.",
        "Named the trade-offs of replication.",
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("You got 7/10.", ["score"]),
        ("We rated your answers highly.", ["score"]),
        ("The camera showed another person.", ["integrity"]),
        ("Your pronunciation was fine.", ["speech"]),
        ("You explained referential integrity and data integrity well.", []),
        ("You cut the query time by 40 percent.", []),
        ("Thank you for your time.", []),
    ],
)
def test_the_recruiters_own_words_are_checked_too(text: str, expected: list[str]) -> None:
    assert text_warnings("general_feedback", text, "") == expected


def test_a_standard_next_step_for_another_status_is_outdated() -> None:
    now, before = NEXT_STEP["rejected"], NEXT_STEP["under_review"]
    assert text_warnings("next_step", before, now) == ["outdated"]
    assert text_warnings("next_step", now, now) == []
    assert text_warnings("next_step", "We will call you on Friday.", now) == []


def test_only_allowed_included_and_written_items_are_released() -> None:
    items = {
        "completion": {"text": "Done.", "include": True},
        "general_feedback": {"text": "Good.", "include": True},
        "coding_feedback": {"text": "  ", "include": True},
        "next_step": {"text": "Soon.", "include": False},
    }
    allowed = {"completion": True, "general_feedback": False, "coding_feedback": True}
    assert releasable(items, {**allowed, "next_step": True}) == {
        "completion": {"title": "Interview completion", "text": "Done."}
    }


def test_coding_cut_short_isnt_called_missing_code() -> None:
    text = coding_feedback({"status": "interrupted"}, asked=True)
    assert "ended before you could finish" in text


def criterion(score: float) -> dict[str, Any]:
    return {"score": score, "supported": True, "evidence": [], "rationale": "Because."}


def review(**extra: Any) -> dict[str, Any]:
    slot = with_points(
        {
            "status": "scored",
            "weights": WEIGHTS,
            "questions": [
                {
                    "status": "scored",
                    "score": 5.6,
                    "criteria": {
                        "correctness": criterion(4.0),
                        "approach": criterion(7.0),
                        "edge_cases": criterion(6.0),
                    },
                    **extra,
                }
            ],
        }
    )
    return dict(slot["questions"][0])


QUESTION: Any = SimpleNamespace(id=uuid4(), position=7)


def test_the_criteria_table_adds_up_to_the_total_of_100() -> None:
    table: Any = _criteria_table(QUESTION, review())
    points = {row[0]: row[1] for row in table["rows"]}
    assert points["Total"] == "56 of 100"
    given = [row[1].split(" of ") for row in table["rows"][:-1]]
    assert sum(float(earned) for earned, _ in given) == 56
    assert sum(float(most) for _, most in given) == 100
    assert question_line(review()) == "56 of 100"


def test_mistakes_are_listed_with_their_line_and_the_cap_is_said() -> None:
    defect = {
        "problem": "The loop stops one item early.",
        "breaks": "ordinary",
        "quote": "for i in range(len(items) - 1):",
        "line": 3,
        "end_line": 3,
    }
    table, note = _defect_blocks(QUESTION, review(defects=[defect]))
    assert table["rows"] == [  # type: ignore[index]
        [
            "3",
            "for i in range(len(items) - 1):",
            "The loop stops one item early.",
            "Ordinary inputs",
        ]
    ]
    assert "caps the correctness score at 4 of 10" in str(note)
    edge = _defect_blocks(QUESTION, review(defects=[{**defect, "breaks": "edge"}]))
    assert len(edge) == 1  # nothing was capped
    assert _defect_blocks(QUESTION, review()) == []


def test_a_question_without_code_says_what_happened() -> None:
    assert question_line({"status": "no_code"}) == "No code was given: 0 of 100"
    assert "isn't scored" in str(question_line({"status": "interrupted"}))
