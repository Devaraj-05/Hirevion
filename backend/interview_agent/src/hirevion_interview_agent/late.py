"""A final transcript that is slow to come (product audit Q22, ADR-0113).

The voice pipeline waits for the recogniser's final transcript before it takes an answer. When
the network is slow that took 4 to 8 seconds in the live run of 2026-11-15, and was most of what
made the slowest replies slow. The recogniser has long since said what it heard so far (its
interim transcript), so after `TRANSCRIPT_SECONDS` of silence, and as long without a new word,
that is taken as the answer.

A long answer comes in several final transcripts. The pipeline then ends the turn with the ones it
has, however late the last one is, so the words it lacks are added when the turn ends
(`outstanding`).

The final transcript still comes. It says the same words again, so it is held back: only what it
adds is kept, and joins the answer it belongs to (ADR-0109).
"""

from __future__ import annotations

import asyncio
import copy
import logging
from collections.abc import Callable
from difflib import SequenceMatcher
from time import monotonic
from typing import Any

from livekit.agents import stt

from hirevion_core.engine.pace import TRANSCRIPT_SECONDS

log = logging.getLogger(__name__)

SAME_WORDS = 0.6
"""How much of two transcripts must be the same for them to be of the same speech."""
STILL_COMING_SECONDS = 20.0
"""A final transcript later than this is no longer expected."""


def _words(text: str) -> list[str]:
    return ["".join(c for c in word.lower() if c.isalnum()) or word for word in text.split()]


def added(taken: str, final: str) -> int | None:
    """How many of `final`'s first words were in `taken` already, or None when the two aren't of
    the same speech."""
    before, after = _words(taken), _words(final)
    if not before or not after:
        return None
    blocks = [
        b for b in SequenceMatcher(None, before, after, False).get_matching_blocks() if b.size
    ]
    if sum(block.size for block in blocks) < SAME_WORDS * min(len(before), len(after)):
        return None
    return blocks[-1].b + blocks[-1].size


class TranscriptWatch:
    def __init__(
        self,
        commit: Callable[[], Any],
        seconds: float = TRANSCRIPT_SECONDS,
        now: Callable[[], float] = monotonic,
    ) -> None:
        """`commit` ends the candidate's turn with what was heard so far."""
        self._commit = commit
        self._seconds = seconds
        self._now = now
        self._interim = ""
        self._waiting: asyncio.Task[None] | None = None
        self._taken = ""
        self._taken_at = 0.0
        self.times = 0
        """How often the interim transcript had to do."""

    def speaking(self, speaking: bool) -> None:
        self._stop_waiting()
        if not speaking and self._interim:
            self._waiting = asyncio.create_task(self._wait())

    def close(self) -> None:
        self._stop_waiting()

    def _stop_waiting(self) -> None:
        if self._waiting is not None and self._waiting is not asyncio.current_task():
            self._waiting.cancel()
        self._waiting = None

    async def _wait(self) -> None:
        await asyncio.sleep(self._seconds)
        if self._take():
            log.info("The final transcript is late: the words heard so far are the answer")
            self._commit()

    def _take(self) -> str:
        words, self._interim = self._interim, ""
        if words:
            self._taken, self._taken_at = words, self._now()
            self.times += 1
        return words

    def outstanding(self) -> str:
        """The words at the end of the turn that has just ended whose final transcript is still
        on its way. They are taken now; what it adds comes later."""
        self._stop_waiting()
        return self._take()

    def passes(self, event: stt.SpeechEvent) -> tuple[stt.SpeechEvent | None, bool]:
        """The event to hand on, and whether it belongs to the answer already taken: what a late
        final transcript adds to it, or None when it adds nothing."""
        heard = event.alternatives[0] if event.alternatives else None
        interim = event.type == stt.SpeechEventType.INTERIM_TRANSCRIPT
        final = event.type == stt.SpeechEventType.FINAL_TRANSCRIPT
        if heard is None or not (interim or final) or not heard.text.strip():
            return event, False
        known = self._known(heard.text)
        if known is None:
            more = interim and heard.text != self._interim
            self._interim = heard.text if interim else ""
            if final:
                self._stop_waiting()
            elif more and self._waiting is not None and not self._waiting.done():
                # They go on speaking, whatever the voice activity says: wait anew.
                self.speaking(False)
            return event, False
        if interim:
            return None, True  # the same words, still on their way
        self._taken = ""
        words = heard.text.split()[known:]
        if not words:
            return None, True
        rest = copy.copy(heard)
        rest.text = " ".join(words)
        if heard.words and len(heard.words) == len(heard.text.split()):
            rest.words = heard.words[known:]
            began = getattr(rest.words[0], "start_time", None)
            if isinstance(began, int | float):
                rest.start_time = began
        return stt.SpeechEvent(
            type=event.type, request_id=event.request_id, alternatives=[rest]
        ), True

    def _known(self, text: str) -> int | None:
        if not self._taken or self._now() - self._taken_at > STILL_COMING_SECONDS:
            return None
        return added(self._taken, text)
