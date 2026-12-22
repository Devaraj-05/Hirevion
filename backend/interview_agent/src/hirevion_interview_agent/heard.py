"""Whether the candidate heard the interviewer's last question.

Someone who pauses and then adds something ("... and I also ...") can speak just as the next
question starts, or while it is still being worked out. The question is then cut off, or never
spoken, and what they say isn't its answer: it belongs to the answer before (the owner's voice
check of 2026-12-22 found those words marked against questions nobody had heard)."""

from __future__ import annotations

HEARD_SHARE = 0.8
"""The question comes last in what is said, so most of it must have been spoken."""


def heard_enough(said: str, spoken: str) -> bool:
    """`said` is the whole text, `spoken` the part that was played before the interruption."""
    whole = len(said.split())
    return whole == 0 or len(spoken.split()) >= whole * HEARD_SHARE
