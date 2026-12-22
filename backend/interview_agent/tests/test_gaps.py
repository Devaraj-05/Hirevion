"""What a gap in the connection calls for (product audit Q21, ADR-0113)."""

from __future__ import annotations

import math

import pytest

from hirevion_interview_agent.gaps import GapWatch


class Clock:
    def __init__(self) -> None:
        self.at = 1000.0

    def __call__(self) -> float:
        return self.at


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def gaps(clock: Clock) -> GapWatch:
    return GapWatch(clock)


def test_the_interviewer_says_again_what_was_said_into_a_dead_line(
    gaps: GapWatch, clock: Clock
) -> None:
    gaps.interviewer(True)
    clock.at += 6
    assert gaps.over(4) == "missed"


def test_the_end_of_a_sentence_lost_with_the_connection_counts(
    gaps: GapWatch, clock: Clock
) -> None:
    gaps.interviewer(True)
    clock.at += 5
    gaps.interviewer(False)
    clock.at += 6  # two seconds, then four without a connection
    assert gaps.over(4) == "missed"


def test_a_question_heard_long_before_the_drop_is_not_repeated(
    gaps: GapWatch, clock: Clock
) -> None:
    gaps.interviewer(True)
    gaps.interviewer(False)
    clock.at += 20
    assert gaps.over(4) is None  # nobody was speaking: nothing was lost


def test_a_candidate_cut_off_in_an_answer_is_told_to_carry_on(gaps: GapWatch, clock: Clock) -> None:
    gaps.interviewer(True)
    gaps.interviewer(False)
    clock.at += 30
    gaps.candidate(True)
    clock.at += 10
    gaps.candidate(False)
    clock.at += 3
    assert gaps.over(4) == "go_on"


def test_an_answer_that_has_begun_shows_the_question_was_heard(
    gaps: GapWatch, clock: Clock
) -> None:
    gaps.interviewer(True)
    clock.at += 3
    gaps.interviewer(False)
    gaps.candidate(True)
    clock.at += 2
    assert gaps.over(1) == "go_on"


def test_one_drop_is_answered_once_however_often_it_is_reported(
    gaps: GapWatch, clock: Clock
) -> None:
    gaps.interviewer(True)
    clock.at += 3
    assert gaps.over(2) == "missed"  # the desktop
    clock.at += 1
    assert gaps.over(3) is None  # LiveKit, about the same one
    clock.at += 30
    assert gaps.over(2) == "missed"  # another


def test_the_recap_after_a_return_has_dealt_with_the_drop(gaps: GapWatch, clock: Clock) -> None:
    gaps.interviewer(True)
    clock.at += 2
    gaps.answered()
    clock.at += 1
    assert gaps.over(20) is None


@pytest.mark.parametrize("seconds", [0.0, 0.2, -5.0, math.nan, math.inf])
def test_what_the_candidates_computer_says_is_not_trusted(gaps: GapWatch, seconds: float) -> None:
    gaps.interviewer(True)
    assert gaps.over(seconds) is None


def test_livekits_quality_gives_how_long_the_connection_was_gone(
    gaps: GapWatch, clock: Clock
) -> None:
    assert gaps.quality(lost=False) is None
    assert gaps.quality(lost=True) is None
    clock.at += 2
    assert gaps.quality(lost=True) is None
    clock.at += 3
    assert gaps.quality(lost=False) == pytest.approx(5)
    assert gaps.quality(lost=False) is None
