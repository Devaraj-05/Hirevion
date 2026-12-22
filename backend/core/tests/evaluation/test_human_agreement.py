"""How far people agree with each other and with the AI (ADR-0107), from the pairs alone."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from hirevion_core.evaluation.human_agreement import (
    KAPPA_TARGET,
    MIN_ANSWERS,
    MIN_INTERVIEWS,
    Pairs,
    comparison,
    report_markdown,
)

WEIGHTS = {"correctness": 60, "communication": 40}


def pairs(interviews: int, answers: int, shift: float = 0.0) -> Pairs:
    """`answers` answers to each interview, the second scorer `shift` above the first."""
    found = Pairs()
    for i in range(interviews):
        interview: UUID = uuid4()
        for j in range(answers):
            score = float((i + j) % 9)
            first = {"correctness": score, "communication": 5.0 + (j % 3)}
            second = {"correctness": score + shift, "communication": 5.0 + (j % 3)}
            found.add(interview, first, second, WEIGHTS)
    return found


def test_the_same_scores_agree_perfectly() -> None:
    result = comparison(pairs(MIN_INTERVIEWS, 5), signed=True)
    assert result["enough"] and result["interviews"] == MIN_INTERVIEWS
    assert result["answers"] == MIN_INTERVIEWS * 5
    assert result["weighted_kappa"] == 1.0 and result["meets_target"] is True
    assert result["mean_difference"] == 0.0 and result["within_one"] == 1.0
    assert set(result["by_dimension"]) == {"correctness", "communication"}


def test_nothing_is_said_from_too_few_interviews_or_answers() -> None:
    few_interviews = comparison(pairs(MIN_INTERVIEWS - 1, 20), signed=True)
    few_answers = comparison(
        pairs(MIN_INTERVIEWS, (MIN_ANSWERS - 1) // MIN_INTERVIEWS), signed=True
    )
    for result in (few_interviews, few_answers):
        assert result["enough"] is False and result["answers"] > 0
        for name in ("weighted_kappa", "mean_difference", "mean_abs_diff", "within_one"):
            assert result[name] is None
        assert result["meets_target"] is None
        assert all(d["weighted_kappa"] is None for d in result["by_dimension"].values())


def test_the_difference_says_which_way_the_ai_leans() -> None:
    """The first scorer is the AI: two points under the person on correctness, 60 percent of it."""
    found = pairs(MIN_INTERVIEWS, 5, shift=2.0)
    result = comparison(found, signed=True)
    assert result["by_dimension"]["correctness"]["mean_difference"] == -2.0
    assert result["by_dimension"]["communication"]["mean_difference"] == 0.0
    assert result["mean_difference"] == -1.2
    assert result["weighted_kappa"] < 1.0
    # Between two people the order means nothing, so no direction is given.
    assert comparison(found, signed=False)["mean_difference"] is None


def test_only_the_dimensions_both_scored_are_compared() -> None:
    found = Pairs()
    found.add(uuid4(), {"correctness": 8.0, "communication": 2.0}, {"correctness": 8.0}, WEIGHTS)
    found.add(uuid4(), {"communication": 2.0}, {"correctness": 8.0}, WEIGHTS)
    assert found.questions == [(8.0, 8.0)] and list(found.by_dimension) == ["correctness"]
    assert len(found.interviews) == 1


def test_a_dimension_few_people_scored_gives_no_figure_of_its_own() -> None:
    found = pairs(MIN_INTERVIEWS, 6)
    found.by_dimension["communication"] = found.by_dimension["communication"][: MIN_ANSWERS - 1]
    result = comparison(found, signed=True)
    assert result["enough"] and result["by_dimension"]["correctness"]["weighted_kappa"] is not None
    assert result["by_dimension"]["communication"]["weighted_kappa"] is None


def test_the_report_gives_totals_and_no_names() -> None:
    people = comparison(pairs(MIN_INTERVIEWS, 5, shift=1.0), signed=False)
    machine = comparison(pairs(2, 5), signed=True)
    report: dict[str, Any] = {
        "minimum": {"interviews": MIN_INTERVIEWS, "answers": MIN_ANSWERS},
        "target_kappa": KAPPA_TARGET,
        "interviews": 12,
        "scored_by_two": 10,
        "reviewers": 3,
        "open_sheets": 1,
        "human_human": people,
        "human_ai": machine,
        "ai_as_close_as_people": None,
    }
    text = report_markdown(report, "Human agreement")
    assert (
        "Interviews scored blind: 12 (10 by two or more people), by 3 people; 1 still open" in text
    )
    assert "| Question score |" in text and "| correctness |" in text
    assert "Not enough yet: 2 interviews and 10 answers." in text
