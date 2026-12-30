"""The interview waits while the candidate gets help from a person (ADR-0116, product audit Q69).

The clock stops and the open question stays open. The interviewer says once that it will wait,
asks nothing, and hears nothing as an answer until the candidate carries on, or until the wait's
limit. The time away is given back to the interview, and nothing about it touches an answer.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Literal

from hirevion_core.engine import phrasing
from hirevion_core.engine.intents import carries_on
from hirevion_core.engine.state import HelpWait, InterviewState, SilenceState

if TYPE_CHECKING:
    from hirevion_core.engine.orchestrator import Turn

WAIT_SECONDS = 600
"""How long an interview waits in all for help the candidate asked for."""
MORE_SECONDS = 300
"""What a recruiter who is helping can add at a time."""
MOST_SECONDS = 1800
"""The longest an interview waits, whoever adds to it."""
LEAST_SECONDS = 30
"""A wait shorter than this isn't worth starting."""
UNTIMED_SECONDS = 5
"""Words nobody can time are from before the wait only in its first seconds."""

Heard = Literal["before", "carry_on", "aside"]


def left(state: InterviewState, now: datetime, most: int = WAIT_SECONDS) -> int:
    """The seconds of waiting this interview has left, the current wait's so far not counted."""
    spent = state.help_seconds
    if state.help is not None:
        spent += max(0, int((now - state.help.since).total_seconds()))
    return max(0, most - spent)


def begin(state: InterviewState, turn: Turn, now: datetime) -> bool:
    """Starts waiting; False when the interview has waited as long as it may, or is over."""
    if state.ended or state.stage == "start":
        return False
    if state.help is not None:
        return True
    seconds = left(state, now)
    if seconds < LEAST_SECONDS:
        return False
    state.clock.pause(now)
    state.help = HelpWait(since=now, until=now + timedelta(seconds=seconds))
    state.help_over = None
    turn.events.append(("help.paused", {"most_seconds": seconds}))
    return True


def longer(state: InterviewState, turn: Turn, now: datetime, seconds: int = MORE_SECONDS) -> int:
    """A recruiter who is helping gives more time; the seconds really added."""
    if state.help is None:
        return 0
    most = state.help.since + timedelta(seconds=MOST_SECONDS - state.help_seconds)
    until = min(max(state.help.until, now) + timedelta(seconds=seconds), most)
    added = max(0, int((until - state.help.until).total_seconds()))
    if added:
        state.help.until = until
        turn.events.append(("help.more_time", {"seconds": added}))
    return added


def over(
    state: InterviewState, turn: Turn, now: datetime, why: Literal["ready", "limit", "left", "end"]
) -> None:
    """The wait is over: its time goes back to the interview. What to say about it (`ready` and
    `limit`) comes from the next `say`."""
    if state.help is None:
        return
    seconds = state.clock.resume(now, extend=True)
    state.help_seconds += seconds
    state.help = None
    state.help_over = why if why in ("ready", "limit") else None
    question = state.current
    if question is not None:
        # The wait isn't the question's time either.
        question.asked_at += timedelta(seconds=seconds)
    turn.events.append(("help.resumed", {"paused_seconds": seconds, "why": why}))


def due(state: InterviewState, now: datetime) -> bool:
    """Whether `say` has something to do."""
    if state.help is not None:
        return not state.help.told or now >= state.help.until
    return state.help_over is not None


def say(state: InterviewState, turn: Turn, now: datetime) -> None:
    """The one sentence about waiting, or the way back into the interview: a word of welcome and
    the open question again."""
    if state.help is not None and now >= state.help.until:
        over(state, turn, now, "limit")
    if state.help is not None:
        if not state.help.told:
            state.help.told = True
            turn.say.append(phrasing.of(state).waiting_for_help)
        return
    why, state.help_over = state.help_over, None
    if why is None:
        return
    say = phrasing.of(state)
    turn.say.append(say.help_time_up if why == "limit" else say.help_carry_on)
    question = state.current
    state.silence = SilenceState()
    if question is None:
        return
    if question.kind == "coding":
        return  # it stands on the screen, and its time went on from where it stopped
    question.asked_at = now
    turn.say.append(say.once_more(question.text))


def heard(state: InterviewState, text: str, spoken_at: datetime | None, now: datetime) -> Heard:
    """What words heard during a wait are: the end of an answer from before it, the wish to carry
    on, or talk that is none of ours (someone is helping them) and is not kept."""
    waiting = state.help
    if waiting is None:
        return "aside"
    if spoken_at is not None:
        before = spoken_at < waiting.since
    else:
        before = (now - waiting.since).total_seconds() < UNTIMED_SECONDS
    if before:
        return "before"
    return "carry_on" if carries_on(text) else "aside"
