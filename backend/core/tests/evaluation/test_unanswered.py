"""Which unanswered questions count 0 and which are excused (ADR-0107)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest

from hirevion_core.evaluation.unanswered import (
    LAST_MOMENTS,
    Ending,
    coding_excuse,
    excuses,
    gave_no_answer,
    how_unanswered,
)

START = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)
DEADLINE = START + timedelta(minutes=30)


@dataclass
class Asked:
    kind: str = "main"
    status: str = "timed_out"
    at: int = 5
    """Minutes into the interview."""
    closed: int | None = 7
    parent_id: UUID | None = None
    id: UUID = field(default_factory=uuid4)

    @property
    def asked_at(self) -> datetime:
        return START + timedelta(minutes=self.at)

    @property
    def closed_at(self) -> datetime | None:
        return START + timedelta(minutes=self.closed) if self.closed is not None else None


@dataclass
class Said:
    text: str
    analysis: dict[str, Any] = field(default_factory=dict)


def ending(minute: int = 25, reason: str | None = "finished") -> Ending:
    return Ending(START + timedelta(minutes=minute), DEADLINE, reason)


def only(question: Asked, end: Ending, answered: set[UUID] | None = None) -> str | None:
    how = how_unanswered(question, [])
    return excuses([question], {question.id: how}, answered or set(), end)[question.id]


def test_a_question_that_ran_out_of_time_or_was_skipped_counts_zero() -> None:
    assert only(Asked(status="timed_out"), ending()) is None
    assert only(Asked(status="skipped"), ending()) is None


def test_silence_and_a_wish_to_skip_are_no_answer_but_not_knowing_is_one() -> None:
    assert gave_no_answer([Said("", {"intent": "silence"})]) == "silence"
    assert gave_no_answer([Said("Next question please", {"intent": "skip"})]) == "skipped"
    assert gave_no_answer([Said("I don't know", {"intent": "dont_know"})]) is None
    assert gave_no_answer([Said("um", {"intent": "silence"}), Said("An index.")]) is None


def test_the_interview_ending_on_a_question_excuses_it() -> None:
    cut = Asked(status="skipped", at=24, closed=25)
    assert only(cut, ending(25, "candidate_ended")) == "interview_ended"
    assert only(Asked(status="asked", closed=None), ending(25)) == "interview_ended"
    # Its own time ran out just as the interview ended: that is not being cut short.
    assert only(Asked(status="timed_out", at=20, closed=25), ending(25)) is None
    # The candidate stopped answering, which is what ended the interview.
    assert only(cut, ending(25, "no_response")) is None


@pytest.mark.parametrize("reason", ["technical", "candidate_unwell"])
def test_what_came_after_the_last_answer_is_excused_when_the_end_was_not_their_doing(
    reason: str,
) -> None:
    before, answered, after = Asked(at=2, closed=4), Asked(status="answered", at=5), Asked(at=10)
    questions = [before, answered, after]
    silent = {before.id: how_unanswered(before, []), after.id: how_unanswered(after, [])}
    found = excuses(questions, silent, {answered.id}, ending(12, reason))
    assert found == {before.id: None, after.id: reason}


def test_a_question_asked_in_the_last_moments_is_excused() -> None:
    late = Asked(at=0)
    end = Ending(START + timedelta(minutes=5), START + LAST_MOMENTS - timedelta(seconds=1), None)
    assert only(late, end) == "last_moments"
    assert only(late, Ending(end.at, START + LAST_MOMENTS + timedelta(seconds=1), None)) is None


def test_an_answer_we_did_not_keep_is_not_the_candidates_silence() -> None:
    question = Asked(status="answered")
    assert how_unanswered(question, []) == "not_recorded"
    assert how_unanswered(question, [Said("An index helps here")]) == "not_recorded"
    assert only(question, ending()) == "not_recorded"


def test_one_silence_is_counted_once() -> None:
    main = Asked()
    follow_up = Asked(kind="follow_up", at=8, closed=9, parent_id=main.id)
    silent = {q.id: how_unanswered(q, []) for q in (main, follow_up)}
    found = excuses([main, follow_up], silent, set(), ending())
    assert found == {main.id: None, follow_up.id: "already_counted"}
    # With the main question answered, the silent follow-up counts (for half).
    del silent[main.id]
    assert excuses([main, follow_up], silent, {main.id}, ending()) == {follow_up.id: None}


def test_an_empty_coding_question_is_excused_only_when_the_end_was_not_their_doing() -> None:
    cut = Asked(kind="coding", status="skipped", at=15, closed=25)
    assert coding_excuse(cut, ending(25, "candidate_ended")) is None
    assert coding_excuse(cut, ending(25, "finished")) is None
    assert coding_excuse(cut, ending(25, "technical")) == "technical"
    assert coding_excuse(cut, ending(25, "left_early")) == "interview_ended"
    ran_out = Asked(kind="coding", status="timed_out", at=5, closed=20)
    assert coding_excuse(ran_out, ending(25, "technical")) is None
    too_late = Ending(DEADLINE, START + timedelta(minutes=15, seconds=30), "time_up")
    assert coding_excuse(cut, too_late) == "last_moments"
