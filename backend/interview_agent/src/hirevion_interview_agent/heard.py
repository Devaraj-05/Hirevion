"""Whether the candidate heard the interviewer's last question.

Someone who pauses and then adds something ("... and I also ...") can speak just as the next
question starts, or while it is still being worked out. The question is then cut off, or never
spoken, and what they say isn't its answer: it belongs to the answer before (the owner's voice
check of 2026-12-22 found those words marked against questions nobody had heard).

The desktop shows each question as it is asked (ADR-0103), so someone who has had the time to read
it may answer before it has been read out."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

HEARD_SHARE = 0.8
"""The question comes last in what is said, so most of it must have been spoken."""
REACTION_SECONDS = 1.0
READING_WORDS_PER_SECOND = 4.0
"""A quick reader notices the question, reads it at this pace, and may answer from the screen."""


def heard_enough(said: str, spoken: str) -> bool:
    """`said` is the whole text, `spoken` the part that was played before the interruption."""
    whole = len(said.split())
    return whole == 0 or len(spoken.split()) >= whole * HEARD_SHARE


def time_to_read(question: str, seconds: float) -> bool:
    return (seconds - REACTION_SECONDS) * READING_WORDS_PER_SECOND >= len(question.split())


@dataclass(slots=True)
class Asked:
    """The open question being asked, and how much of it has reached the candidate."""

    id: str
    question: str
    said: str
    """All that is said with it: a thank you, a bridge, then the question."""
    handle: Any
    shown_at: datetime
    done: bool = False
    """It has been heard once; whatever is said about it later can be cut off freely."""

    def cut_off(self) -> bool:
        """It was interrupted before it could be heard."""
        return not self.done and self.handle.interrupted and not self._enough()

    def heard(self, now: Callable[[], datetime], spoke_at: datetime | None = None) -> bool:
        """Whether it was heard, or could be read, before the candidate spoke at `spoke_at`."""
        if not self.done:
            read = time_to_read(
                self.question, ((spoke_at or now()) - self.shown_at).total_seconds()
            )
            finished = self.handle.done() and not self.handle.interrupted
            self.done = finished or read or self._enough()
        return self.done

    def _enough(self) -> bool:
        items = getattr(self.handle, "chat_items", None) or ()
        spoken = " ".join(getattr(item, "text_content", None) or "" for item in items)
        return heard_enough(self.said, spoken)
