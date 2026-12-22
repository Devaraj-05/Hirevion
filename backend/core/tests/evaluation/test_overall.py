"""The overall score, and when there isn't one (ADR-0107): silence never beats trying, too little
covered gives no number, and the coding score counts by the interview's weight."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest

from hirevion_core.evaluation.aggregate import Aggregate, SkillPlan, aggregate
from hirevion_core.evaluation.coding import CRITERIA, CodingScore, CriterionScore
from hirevion_core.evaluation.evidence import Evidence
from hirevion_core.evaluation.overall import COVERAGE_MIN, coding_weight
from hirevion_core.evaluation.points import slot_points
from hirevion_core.evaluation.registry import DIMENSIONS, EVALUATION_V1, rubric_from_policy
from hirevion_core.evaluation.scoring import DimensionScore, QuestionScore, unanswered_score
from hirevion_core.evaluation.unanswered import UnansweredQuestion

EVEN = rubric_from_policy(None)
FOUR = ("Python", "PostgreSQL", "Docker", "React")


def answered(skill: str, overall: float, *, kind: str = "main") -> QuestionScore:
    quote = [Evidence(f"{skill} quote", 1, 1000, 2000, "q")]
    return QuestionScore(
        question_id=f"{skill}-{kind}-{overall}",
        kind=kind,
        skill=skill,
        weight=1.0 if kind == "main" else 0.5,
        dimensions={d: DimensionScore(overall, overall, True, quote, "") for d in DIMENSIONS},
        overall=overall,
        missing_concepts=[],
        note="",
        flags=[],
        model="m",
        input_digest="d",
    )


def silent(skill: str, *, kind: str = "main", excused: Any = None) -> UnansweredQuestion:
    return UnansweredQuestion(
        f"{skill}-{kind}-silent", kind, skill, "medium", "A question?", "timed_out", excused
    )


def plan(*names: str, required: bool = True) -> list[SkillPlan]:
    return [SkillPlan(name, 25, required) for name in names]


def code(
    score: float, *, status: Any = "scored", question_id: str = "c1", skill: str | None = None
) -> CodingScore:
    criteria = (
        {n: CriterionScore(score, score, True, [], "") for n in CRITERIA}
        if status == "scored"
        else {}
    )
    return CodingScore(
        question_id=question_id,
        skill=skill,
        prompt_version="p",
        rubric_version="r",
        status=status,
        overall=score,
        criteria=criteria,
        summary="",
        edge_cases_missed=[],
        language="python",
        submission_id=None,
        source="submitted" if status == "scored" else "none",
        flags=[],
    )


def evaluate(
    scores: Sequence[QuestionScore],
    unanswered: Sequence[UnansweredQuestion] = (),
    skills: Sequence[SkillPlan] | None = None,
    coding: Sequence[CodingScore] = (),
    **options: Any,
) -> Aggregate:
    zeros = [unanswered_score(item) for item in unanswered if item.excused is None]
    return aggregate(
        [*scores, *zeros],
        skills if skills is not None else plan(*FOUR),
        EVEN,
        coding,
        unanswered=unanswered,
        **options,
    )


def test_the_audits_example_silence_never_beats_trying() -> None:
    """One strong answer and three silences against one strong answer and three weak tries."""
    quiet = evaluate([answered("Python", 8.0)], [silent(name) for name in FOUR[1:]])
    tried = evaluate([answered("Python", 8.0), *(answered(name, 2.0) for name in FOUR[1:])])
    assert (quiet.overall, tried.overall) == (2.0, 3.5)
    # The version it replaces gave the silent candidate 8.0 out of 10.
    before = aggregate([answered("Python", 8.0)], plan(*FOUR), EVEN, version=EVALUATION_V1)
    assert before.overall == 8.0 and before.result is None and before.coverage is None


def test_an_unanswered_question_shows_as_a_zero_in_its_skill() -> None:
    result = evaluate([answered("Python", 8.0)], [silent("Python"), silent("Docker")])
    by_name = {skill.skill: skill for skill in result.skills}
    python, docker = by_name["Python"], by_name["Docker"]
    assert (python.score, python.questions, python.not_answered) == (4.0, 2, 1)
    assert (docker.score, docker.not_answered) == (0.0, 1)
    assert docker.as_json()["not_answered"] == 1
    assert "skill_not_answered:Docker" in result.flags
    assert "unsupported_skill:Docker" not in result.flags  # there was nothing to support


@pytest.mark.parametrize(
    "excused", ["interview_ended", "technical", "candidate_unwell", "last_moments", "not_recorded"]
)
def test_an_excused_question_is_not_counted_but_lowers_the_coverage(excused: str) -> None:
    result = evaluate(
        [answered(name, 8.0) for name in FOUR[:3]], [silent("React", excused=excused)]
    )
    assert result.skills[3].score is None
    assert result.coverage is not None and result.coverage.skill_weight == 0.75
    assert result.coverage.excused == [
        {
            "question_id": "React-main-silent",
            "kind": "main",
            "skill": "React",
            "how": "timed_out",
            "excused": excused,
        }
    ]
    assert (result.coverage.asked, result.coverage.answered) == (4, 3)


def test_an_unanswered_follow_up_costs_half_a_question_and_never_twice() -> None:
    main = answered("Python", 8.0)
    one = plan("Python")
    tried = evaluate([main, answered("Python", 2.0, kind="follow_up")], skills=one)
    quiet = evaluate([main], [silent("Python", kind="follow_up")], skills=one)
    assert (tried.overall, quiet.overall) == (6.0, 5.33)
    # The main question already counts 0: its follow-up adds nothing to that.
    twice = [silent("Python"), silent("Python", kind="follow_up", excused="already_counted")]
    result = evaluate([main], twice, skills=one)
    assert result.overall == 4.0 and result.skills[0].questions == 2


def test_too_little_covered_gives_no_overall_score_and_says_why() -> None:
    result = evaluate([answered("Python", 8.0), answered("Docker", 6.0)])
    assert result.overall is None and result.result is not None
    assert result.result.withheld == "low_coverage"
    assert result.result.provisional == 7.0  # for the reader, never for sorting
    assert result.coverage is not None
    assert result.coverage.skill_weight == 0.5 < COVERAGE_MIN
    assert result.coverage.not_assessed == ["PostgreSQL", "React"]


def test_a_required_skill_never_assessed_gives_no_overall_score() -> None:
    result = evaluate([answered(name, 7.0) for name in FOUR[:3]])
    assert result.overall is None and result.result is not None
    assert result.result.withheld == "required_skill_not_assessed"
    assert result.coverage is not None and result.coverage.required_not_assessed == ["React"]


def test_optional_skills_do_not_hold_the_score_back() -> None:
    skills = [SkillPlan("Python", 60, True), SkillPlan("React", 40, False)]
    result = evaluate([answered("Python", 7.0)], skills=skills)
    assert result.overall == 7.0 and result.coverage is not None
    assert result.coverage.basis == "required" and result.coverage.skill_weight == 1.0
    assert result.coverage.not_assessed == ["React"]
    assert result.coverage.required_not_assessed == []


def test_with_no_required_skill_the_planned_weight_decides() -> None:
    skills = [SkillPlan("PostgreSQL", 60), SkillPlan("Python", 40)]
    most = evaluate([answered("PostgreSQL", 7.0)], skills=skills)
    least = evaluate([answered("Python", 7.0)], skills=skills)
    assert most.overall == 7.0 and most.coverage is not None and most.coverage.basis == "planned"
    assert least.overall is None and least.result is not None
    assert least.result.withheld == "low_coverage"


def test_nothing_answered_gives_no_overall_score_whatever_counts_zero() -> None:
    result = evaluate([], [silent(name) for name in FOUR])
    assert result.overall is None and result.result is not None
    assert (result.result.withheld, result.result.provisional) == ("too_few_answers", 0.0)
    assert result.communication.score is None  # silence says nothing about it
    assert "no_scored_answers" in result.flags
    empty = evaluate([])
    assert empty.result is not None and empty.result.withheld == "too_few_answers"


def test_the_share_of_the_planned_questions_is_kept() -> None:
    result = evaluate(
        [answered(name, 7.0) for name in FOUR], [silent("Python")], planned_questions=8
    )
    assert result.coverage is not None
    assert result.coverage.questions == 0.62 and result.coverage.not_answered == 1
    assert evaluate([answered("Python", 7.0)]).coverage.questions is None  # type: ignore[union-attr]


def test_silence_is_left_out_of_communication_and_the_follow_up_comparison() -> None:
    result = evaluate(
        [answered("Python", 8.0)], [silent("Docker"), silent("Python", kind="follow_up")]
    )
    assert result.communication.score == 8.0
    assert result.follow_ups == {"asked": 0, "mean": None, "main_mean": 8.0, "delta": None}


# The coding weight.


def test_the_default_weight_keeps_the_coding_score_beside_the_overall() -> None:
    result = evaluate([answered(name, 6.0) for name in FOUR], coding=[code(10.0)])
    assert result.overall == 6.0 and result.result is not None
    assert result.result.coding_points == 100.0 and not result.result.coding_counted


def test_the_coding_score_counts_by_its_weight() -> None:
    result = evaluate([answered(name, 6.0) for name in FOUR], coding=[code(9.0)], coding_weight=30)
    assert result.overall == pytest.approx(0.7 * 6.0 + 0.3 * 9.0)
    assert result.result is not None
    assert result.result.as_json() == {
        "answers": 6.0,
        "coding_points": 90.0,
        "coding_weight": 30,
        "coding_counted": True,
        "withheld_reason": None,
        "provisional": None,
    }


def test_with_no_coding_question_the_weight_does_nothing() -> None:
    result = evaluate([answered(name, 6.0) for name in FOUR], coding_weight=50)
    assert result.overall == 6.0 and result.result is not None
    assert result.result.coding_points is None and not result.result.coding_counted


def test_a_coding_question_left_empty_counts_zero() -> None:
    result = evaluate(
        [answered(name, 6.0) for name in FOUR],
        coding=[code(0.0, status="no_code")],
        coding_weight=50,
    )
    assert result.overall == 3.0


def test_a_coding_question_cut_short_is_not_a_zero_and_holds_a_weighted_score_back() -> None:
    answers = [answered(name, 6.0) for name in FOUR]
    interrupted = [code(0.0, status="interrupted")]
    beside = evaluate(answers, coding=interrupted)
    assert beside.overall == 6.0 and beside.coding["score"] is None
    weighted = evaluate(answers, coding=interrupted, coding_weight=40)
    assert weighted.overall is None and weighted.result is not None
    assert (weighted.result.withheld, weighted.result.provisional) == ("low_coverage", 6.0)


def test_code_that_counts_assessed_its_skill() -> None:
    skills = plan("Python", "PostgreSQL")
    postgres = [code(8.0, skill="PostgreSQL")]
    counted = evaluate([answered("Python", 6.0)], skills=skills, coding=postgres, coding_weight=20)
    assert counted.overall == pytest.approx(0.8 * 6.0 + 0.2 * 8.0)
    # With no weight the overall says nothing about the code, so the skill is still open.
    beside = evaluate([answered("Python", 6.0)], skills=skills, coding=postgres)
    assert beside.overall is None


def test_the_overall_uses_the_same_coding_total_as_the_report() -> None:
    result = evaluate(
        [answered(name, 5.0) for name in FOUR],
        coding=[code(7.3), code(4.4, question_id="c2")],
        coding_weight=50,
    )
    assert result.result is not None
    assert result.result.coding_points == slot_points(result.coding) == 58.5


@pytest.mark.parametrize(
    ("policy", "weight"),
    [
        ({}, 0),
        ({"coding": None}, 0),
        ({"coding": {"enabled": True}}, 0),
        ({"coding": {"weight": 35}}, 35),
        ({"coding": {"weight": 80}}, 50),
        ({"coding": {"weight": -5}}, 0),
        ({"coding": {"weight": "40"}}, 0),
        ({"coding": {"weight": True}}, 0),
    ],
)
def test_the_weight_comes_from_the_policy_and_stays_in_bounds(
    policy: dict[str, Any], weight: int
) -> None:
    assert coding_weight(policy) == weight
