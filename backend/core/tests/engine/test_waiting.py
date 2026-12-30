"""The interview waits while a person helps the candidate (ADR-0116): the clock stops, one sentence
is said, nothing is heard as an answer, and nothing about it costs the candidate anything."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from hirevion_core.engine import phrasing, waiting
from hirevion_core.engine.intents import carries_on
from hirevion_core.engine.orchestrator import EngineError, Orchestrator, Turn
from hirevion_core.engine.state import InterviewState

from .factory import NOW, library, make_state


def under_way(**kw: object) -> tuple[Orchestrator, InterviewState, datetime]:
    """The first main question is open, and has been for 20 seconds."""
    engine, state = Orchestrator(), make_state(**kw)  # type: ignore[arg-type]
    engine.begin(state, NOW)
    now = NOW + timedelta(seconds=30)
    engine.answer(state, "I'm a backend engineer who builds Python services.", now)
    assert state.current is not None and state.current.kind != "introduction"
    return engine, state, now + timedelta(seconds=20)


def names(turn: Turn) -> list[str]:
    return [name for name, _ in turn.events]


def test_waiting_stops_the_clock_and_says_so_once() -> None:
    engine, state, now = under_way()
    left, question = state.clock.remaining(now), state.current
    turn = engine.wait_for_help(state, now)
    assert turn is not None and names(turn) == ["help.paused"] and not turn.say
    assert engine.due(state, now)
    assert engine.tick(state, now).text == phrasing.of("en").waiting_for_help
    later = now + timedelta(minutes=5)
    assert not engine.due(state, later) and not engine.tick(state, later).say
    assert state.clock.remaining(later) == left
    assert engine.silence_after(state) is None and not engine.silence(state, 600, later).say
    assert state.current is question


def test_the_time_comes_back_and_the_question_is_asked_again() -> None:
    engine, state, now = under_way()
    assert state.current is not None
    left, text = state.clock.remaining(now), state.current.text
    engine.wait_for_help(state, now)
    engine.tick(state, now)
    back = now + timedelta(minutes=4)
    turn = engine.carry_on(state, back)
    assert turn.events == [("help.resumed", {"paused_seconds": 240, "why": "ready"})]
    said = engine.tick(state, back)
    assert said.text == f"{phrasing.of('en').help_carry_on} {phrasing.of('en').once_more(text)}"
    assert state.clock.remaining(back) == left
    assert state.clock.paused_seconds == 240
    assert state.current is not None and state.current.asked_at == back
    assert not engine.due(state, back) and engine.silence_after(state) is not None


def test_a_wait_ends_by_itself_at_its_limit_and_is_not_had_twice() -> None:
    engine, state, now = under_way()
    engine.wait_for_help(state, now)
    engine.tick(state, now)
    end = now + timedelta(seconds=waiting.WAIT_SECONDS)
    assert engine.due(state, end)
    turn = engine.tick(state, end)
    assert turn.text.startswith(phrasing.of("en").help_time_up)
    assert names(turn) == ["help.resumed"] and turn.events[0][1]["why"] == "limit"
    assert engine.wait_for_help(state, end + timedelta(minutes=1)) is None
    assert state.clock.paused_since is None


def test_two_short_waits_share_the_same_ten_minutes() -> None:
    engine, state, now = under_way()
    engine.wait_for_help(state, now)
    now += timedelta(minutes=7)
    engine.carry_on(state, now)
    engine.tick(state, now)
    now += timedelta(minutes=1)
    engine.wait_for_help(state, now)
    assert state.help is not None and state.help.until == now + timedelta(minutes=3)


def test_the_person_who_helps_can_give_more_time_up_to_half_an_hour() -> None:
    engine, state, now = under_way()
    assert engine.wait_longer(state, now)[1] == 0
    engine.wait_for_help(state, now)
    added = [engine.wait_longer(state, now)[1] for _ in range(6)]
    assert added == [300, 300, 300, 300, 0, 0]
    assert state.help is not None
    assert state.help.until == now + timedelta(seconds=waiting.MOST_SECONDS)


def test_words_said_meanwhile_are_not_an_answer() -> None:
    engine, state, now = under_way()
    question = state.current
    engine.wait_for_help(state, now)
    engine.tick(state, now)
    later = now + timedelta(minutes=1)
    talk = "The headset shows up but nothing comes out of it, which cable do you mean?"
    assert engine.heard_while_helped(state, talk, later, later) == "aside"
    assert not engine.needs_analysis(state, talk, later)
    turn = engine.answer(state, talk, later, spoken_at=later)
    assert not turn.say and turn.answer is None and state.current is question


def test_what_they_had_said_before_asking_stays_part_of_the_answer() -> None:
    engine, state, now = under_way()
    question = state.current
    assert question is not None
    engine.wait_for_help(state, now)
    said = "I would start with an index on the customer column, and then"
    turn = engine.answer(state, said, now, spoken_at=now - timedelta(seconds=8))
    assert turn.answer is not None
    assert (turn.answer.question_id, turn.answer.text) == (question.id, said)
    assert turn.answer.quality is None and not turn.answer.flags and not turn.say
    assert state.current is question


@pytest.mark.parametrize(
    ("said", "ready"),
    [
        ("Okay, let's continue", True),
        ("I'm ready", True),
        ("I am back", True),
        ("It's working now", True),
        ("Yes, we can carry on", True),
        ("I can't continue yet", False),
        ("I'm not ready", False),
        ("Please wait, don't go on", False),
        ("The headset is on the table", False),
        ("Should I restart the computer and then continue with the cable in the other port", False),
    ],
)
def test_saying_that_they_are_ready_carries_on(said: str, ready: bool) -> None:
    assert carries_on(said) is ready
    engine, state, now = under_way()
    engine.wait_for_help(state, now)
    engine.tick(state, now)
    later = now + timedelta(minutes=2)
    turn = engine.answer(state, said, later, spoken_at=later)
    assert (state.help is None) is ready
    assert turn.text.startswith(phrasing.of("en").help_carry_on) is ready


def test_the_controls_do_nothing_while_waiting() -> None:
    engine, state, now = under_way()
    engine.wait_for_help(state, now)
    with pytest.raises(EngineError) as refused:
        engine.control(state, "repeat", now)
    assert refused.value.code == "waiting-for-help"


def test_a_coding_question_keeps_the_time_it_had() -> None:
    engine, state, now = under_way(
        questions=[
            library("Python", rung, f"Python {rung} {n}: how would you do it?")
            for rung in ("easy", "medium", "hard")
            for n in range(3)
        ],
        coding={"enabled": True, "languages": ["python"], "minutes": 20},
    )
    assert state.current is not None
    state.current.kind, state.current.time_limit_seconds = "coding", 1200
    asked = state.current.asked_at
    engine.wait_for_help(state, now)
    engine.tick(state, now)
    back = now + timedelta(minutes=6)
    engine.carry_on(state, back)
    assert engine.tick(state, back).text == phrasing.of("en").help_carry_on
    assert state.current.asked_at == asked + timedelta(minutes=6)


def test_submitting_code_or_ending_ends_the_wait() -> None:
    engine, state, now = under_way()
    assert state.current is not None
    engine.wait_for_help(state, now)
    turn = engine.finish(state, now + timedelta(minutes=1), "candidate_ended")
    assert names(turn)[0] == "help.resumed" and turn.events[0][1]["why"] == "end"
    assert state.help is None and state.ended and not engine.due(state, now)

    engine, state, now = under_way()
    assert state.current is not None
    state.current.kind = "coding"
    engine.wait_for_help(state, now)
    turn = engine.submit_code(state, now + timedelta(minutes=1), language="python", chars=10)
    assert state.help is None and state.help_over is None
    assert phrasing.of("en").help_carry_on not in turn.text


def test_a_restarted_interviewer_goes_on_waiting() -> None:
    engine, state, now = under_way()
    engine.wait_for_help(state, now)
    engine.tick(state, now)
    again = InterviewState.from_json(state.to_json())
    later = now + timedelta(minutes=1)
    assert not engine.resume(again, later, recovered=True).say
    assert engine.tick(again, later).text == phrasing.of("en").waiting_for_help


def test_a_dropped_connection_ends_the_wait_without_a_word() -> None:
    engine, state, now = under_way()
    engine.wait_for_help(state, now)
    turn = engine.stop_waiting(state, now + timedelta(minutes=2))
    assert turn.events == [("help.resumed", {"paused_seconds": 120, "why": "left"})]
    assert not engine.due(state, now + timedelta(minutes=2))


def test_no_waiting_before_it_starts_or_once_it_is_over() -> None:
    engine, state = Orchestrator(), make_state()
    assert engine.wait_for_help(state, NOW) is None
    engine.begin(state, NOW)
    engine.finish(state, NOW, "candidate_ended")
    assert engine.wait_for_help(state, NOW) is None
