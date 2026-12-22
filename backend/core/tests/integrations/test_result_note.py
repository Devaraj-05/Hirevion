"""The plain-text note written to an ATS that takes notes: a result without an overall score says
so in words (ADR-0107), because "not scored" or 0 would read as a judgement."""

from dataclasses import replace
from uuid import UUID

from hirevion_core.integrations.adapters.common import note
from hirevion_core.integrations.model import OutboundResult

RESULT = OutboundResult(
    application_external_id="app-1",
    candidate_external_id="cand-1",
    interview_id=UUID(int=1),
    evaluation_id=UUID(int=2),
    overall_score=7.5,
    communication_score=8.0,
    hiring_status="under_review",
    completed_at=None,
    skills={"Python": 8.0, "PostgreSQL": None},
)


def test_a_scored_result_gives_the_score() -> None:
    assert "Overall score: 7.5 / 10" in note(RESULT)


def test_a_withheld_score_is_said_in_words() -> None:
    text = note(replace(RESULT, overall_score=None, withheld_reason="low_coverage"))
    assert "Overall score: not enough of the interview was assessed to give one" in text
    assert "PostgreSQL: not scored" in text and "Python: 8.0 / 10" in text
