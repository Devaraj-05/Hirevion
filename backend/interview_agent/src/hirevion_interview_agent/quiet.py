"""Notices when the candidate has gone quiet, and asks the engine what to do about it (ADR-0106;
product audit Q47).

This only measures: seconds in which nobody speaks, from the end of the interviewer's words, not
while the candidate is away, while a turn is being worked out or while they write code. The engine
decides what each length of quiet calls for (`hirevion_core.engine.silence`), so the steps are the
same however they are driven, and are tested without a room.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from time import monotonic

from hirevion_core.engine.silence import QuietClock

from .bridge import InterviewBridge, Spoken

log = logging.getLogger(__name__)

WORDLESS_SECONDS = 20.0
"""Sound that has gone on this long without a word is a noise in the room, or a microphone nobody
can be understood through: it counts as quiet, so the candidate is told."""
UNHEARD_SECONDS = 30.0
"""A question whose end was never reported (the voice failed) counts as asked after this long."""
RETRY_SECONDS = 5.0


class SilenceWatch:
    def __init__(self, bridge: InterviewBridge, now: Callable[[], float] = monotonic) -> None:
        self._bridge = bridge
        self._now = now
        self._clock = QuietClock()
        self._question: str | None = None
        self._asked_at = 0.0
        self._voice_since: float | None = None
        self._interviewer = False
        self._retry_at = 0.0

    # What happens in the room.

    def interviewer(self, speaking: bool) -> None:
        self._interviewer = speaking
        self._clock.interviewer(speaking, self._now())

    def candidate(self, speaking: bool) -> None:
        """Voice activity: any sound like speech, words or not."""
        now = self._now()
        self._voice_since = now if speaking else None
        self._clock.candidate(speaking, now)

    def words(self) -> None:
        """The recogniser heard words, final or not."""
        now = self._now()
        if self._voice_since is not None:
            self._voice_since = now
            self._clock.candidate(True, now)
        self._clock.heard(now)

    def present(self, here: bool) -> None:
        now = self._now()
        if not here:
            self._voice_since = None
            self._clock.candidate(False, now)
        self._clock.present(here, now)

    def working(self, busy: bool) -> None:
        self._clock.busy(busy, self._now())

    def said(self, *, to_silence: bool = False) -> None:
        """The interviewer has decided what to say: about a new question, or to the candidate.
        Only what is said to a silence leaves the count running."""
        now = self._now()
        self._follow(now)
        if not to_silence:
            self._clock.replied(now)

    def _follow(self, now: float) -> None:
        view = self._bridge.last_view
        question = view.question.id if view is not None and view.question is not None else None
        if question != self._question:
            self._question, self._asked_at, self._retry_at = question, now, 0.0
        self._clock.asked(question, now)

    # What to do about it.

    async def check(self) -> Spoken | None:
        """What to say to the quiet so far, about once a second; None for nothing yet."""
        now = self._now()
        self._follow(now)
        view = self._bridge.last_view
        if view is None or view.question is None or view.silence_after is None:
            return None
        if self._voice_since is not None and now - self._voice_since > WORDLESS_SECONDS:
            self._clock.candidate(False, now)
        if not self._interviewer and now - self._asked_at > UNHEARD_SECONDS:
            self._clock.arm(now)
        quiet = self._clock.quiet(now)
        if not self._clock.running or quiet < view.silence_after or now < self._retry_at:
            return None
        self._retry_at = now + RETRY_SECONDS  # nothing to say to it, or it failed: not at once
        spoken = await self._bridge.silence(quiet)
        if spoken is not None:
            self._retry_at = 0.0
            self.said(to_silence=True)
        return spoken
