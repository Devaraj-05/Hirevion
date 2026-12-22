"""What a gap in the connection calls for (product audit Q21, ADR-0113).

LiveKit bridges a short drop by itself: nobody leaves the room, and what was said meanwhile is
simply lost. The desktop says so (`hv.control`, `audio_gap`), and so does LiveKit's connection
quality. If the interviewer was speaking, it says that again; if the candidate was, they are told
that their answer so far was kept. One drop is answered once, however many times it is reported.

Nothing here is evidence of anything: the message comes from the candidate's computer. It can only
make the interviewer repeat itself and give the lost seconds back, within the engine's limit.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from time import monotonic
from typing import Literal

Answer = Literal["missed", "go_on"]

SHORTEST_SECONDS = 0.5
LONGEST_SECONDS = 120.0
JUST_BEFORE_SECONDS = 3.0
"""The end of a sentence is often lost with the connection, before anyone notices it."""
ONE_DROP_SECONDS = 15.0
"""Reports this close together are about the same drop."""
REPLYING_SECONDS = 1.0


class GapWatch:
    def __init__(self, now: Callable[[], float] = monotonic) -> None:
        self._now = now
        self._interviewer_since: float | None = None
        self._interviewer_until: float | None = None
        self._candidate_since: float | None = None
        self._candidate_until: float | None = None
        self._lost_at: float | None = None
        self._answered_at: float | None = None

    def interviewer(self, speaking: bool) -> None:
        now = self._now()
        if speaking:
            self._interviewer_since = self._interviewer_since or now
        elif self._interviewer_since is not None:
            self._interviewer_since, self._interviewer_until = None, now

    def candidate(self, speaking: bool) -> None:
        now = self._now()
        if speaking:
            self._candidate_since = self._candidate_since or now
        elif self._candidate_since is not None:
            self._candidate_since, self._candidate_until = None, now

    def quality(self, *, lost: bool) -> float | None:
        """LiveKit's view of the candidate's connection; the seconds it was gone, once it is
        back."""
        if lost:
            self._lost_at = self._lost_at if self._lost_at is not None else self._now()
            return None
        began, self._lost_at = self._lost_at, None
        return None if began is None else self._now() - began

    def answered(self) -> None:
        """Something else has just dealt with the drop: the recap after a return."""
        self._answered_at = self._now()

    def over(self, seconds: float) -> Answer | None:
        """A gap of `seconds` has just ended: what to say to it."""
        now = self._now()
        if not math.isfinite(seconds) or seconds < SHORTEST_SECONDS:
            return None
        if self._answered_at is not None and now - self._answered_at < ONE_DROP_SECONDS:
            return None
        began = now - min(seconds, LONGEST_SECONDS)
        spoke = self._interviewer_since is not None or (
            self._interviewer_until is not None
            and self._interviewer_until >= began - JUST_BEFORE_SECONDS
        )
        if spoke and not self._replying(now):
            self._answered_at = now
            return "missed"
        if self._candidate_since is not None or (
            self._candidate_until is not None and self._candidate_until >= began
        ):
            self._answered_at = now
            return "go_on"
        return None

    def _replying(self, now: float) -> bool:
        """The candidate has begun to answer what was said last: they heard enough of it."""
        return (
            self._interviewer_since is None
            and self._candidate_since is not None
            and now - self._candidate_since >= REPLYING_SECONDS
        )
