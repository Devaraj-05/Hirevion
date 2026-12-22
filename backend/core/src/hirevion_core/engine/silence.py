"""What to do about silence (ADR-0106; product audit Q47). Counted in seconds of quiet: nobody
speaking, from the end of the interviewer's words, never while the candidate or the interviewer
speaks, while the candidate is away or disconnected, or during the coding question.

The steps are decided here and in the orchestrator, so a test can walk them with a fake clock. The
voice agent only measures the quiet (`QuietClock`) and asks, about once a second, whether something
is due.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from hirevion_core.engine.state import InterviewState

LOST_LIMIT = 2
"""Questions in a row without a word before the interviewer waits for the microphone."""
STEP_GAP = 8.0
"""The least quiet between two prompts, should the clock ever jump."""

Step = Literal["nudge", "repeat", "microphone", "lost", "end", "confirm", "stop", "finish"]
STEPS: tuple[Step, ...] = ("nudge", "repeat", "microphone")


@dataclass(frozen=True, slots=True)
class SilenceSettings:
    """Seconds of quiet. The voice agent's settings can change each of them
    (`HV_SILENCE_<NAME>`), as they can the endpointing delays: they are tuned from what a real
    room sounds like."""

    nudge: float = 12.0
    """A gentle prompt."""
    repeat: float = 30.0
    """The question again."""
    microphone: float = 60.0
    """Asking them to check the microphone."""
    give_up: float = 90.0
    """The question is closed as not answered."""
    pause: float = 60.0
    """With two lost in a row, how much longer the interviewer waits before ending."""
    moment: float = 60.0
    """How much "I need a moment" adds to all of the above."""
    stop_confirm: float = 12.0
    """After "would you like to stop?": asked once more."""
    stop_give_up: float = 45.0
    """And then taken as a yes: they said they wanted to stop, and have gone quiet."""
    final: float = 30.0
    """At the final questions, nothing asked is nothing to ask."""


def due(state: InterviewState, settings: SilenceSettings) -> tuple[float, Step] | None:
    """The next thing silence calls for, and after how many seconds of quiet; None when silence
    calls for nothing: no question open, or the candidate is writing code."""
    question = state.current
    if state.ended or question is None:
        return None
    silence = state.silence
    floor = silence.at + STEP_GAP if silence.step else 0.0
    if state.stopping is not None:
        if state.stopping.asks <= 1:
            return settings.stop_confirm, "confirm"
        return max(floor, settings.stop_give_up), "stop"
    if question.kind == "coding":
        return None
    if silence.paused:
        return silence.at + settings.pause, "end"
    if question.kind == "final":
        if silence.step == 0:
            return settings.nudge + silence.hold, "nudge"
        return max(floor, settings.final + silence.hold), "finish"
    if silence.step < len(STEPS):
        step = STEPS[silence.step]
        return max(floor, getattr(settings, step) + silence.hold), step
    return max(floor, settings.give_up + silence.hold), "lost"


class QuietClock:
    """Measures the quiet, from times the caller passes in seconds of any steady clock. Nothing
    counts until the interviewer has finished asking; what they say to a silence doesn't start
    it again, and what the candidate says does."""

    def __init__(self, settings: SilenceSettings | None = None) -> None:
        self.settings = settings or SilenceSettings()
        self._question: str | None = None
        self._armed = False
        self._interviewer = False
        self._candidate = False
        self._present = True
        self._busy = False
        self._quiet = 0.0
        self._since: float | None = None

    @property
    def running(self) -> bool:
        """Whether the quiet is counting now: nobody speaks, and an answer is awaited."""
        return (
            self._armed
            and self._present
            and not self._interviewer
            and not self._candidate
            and not self._busy
        )

    def _mark(self, now: float) -> None:
        """Banks the quiet up to `now`; the caller then changes what is going on."""
        if self._since is not None:
            self._quiet += max(0.0, now - self._since)
            self._since = None

    def _settle(self, now: float) -> None:
        self._since = now if self.running else None

    def asked(self, question_id: str | None, now: float) -> None:
        """A question was put (or none is open any more): the count starts with its last word."""
        self._mark(now)
        if question_id != self._question:
            self._question = question_id
            self._quiet = 0.0
            self._armed = False
        self._settle(now)

    def replied(self, now: float) -> None:
        """The interviewer is answering the candidate: the count starts again after it."""
        self._mark(now)
        self._quiet = 0.0
        self._settle(now)

    def interviewer(self, speaking: bool, now: float) -> None:
        self._mark(now)
        self._interviewer = speaking
        if not speaking:
            self._armed = self._question is not None
        self._settle(now)

    def candidate(self, speaking: bool, now: float) -> None:
        self._mark(now)
        self._candidate = speaking
        self._settle(now)

    def heard(self, now: float) -> None:
        """Words, not just a noise: the count starts again. A cough or a door only pauses it."""
        self._mark(now)
        self._quiet = 0.0
        self._armed = self._question is not None
        self._settle(now)

    def present(self, here: bool, now: float) -> None:
        self._mark(now)
        self._present = here
        self._settle(now)

    def busy(self, busy: bool, now: float) -> None:
        """A turn is being worked out: the wait is ours, not theirs."""
        self._mark(now)
        self._busy = busy
        self._settle(now)

    def arm(self, now: float) -> None:
        """The question's last word was never reported (the voice failed): count from here."""
        if not self._armed and self._question is not None:
            self._mark(now)
            self._armed = True
            self._settle(now)

    @property
    def armed(self) -> bool:
        return self._armed

    def quiet(self, now: float) -> float:
        running = max(0.0, now - self._since) if self._since is not None else 0.0
        return self._quiet + running
