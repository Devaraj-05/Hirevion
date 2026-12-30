"""Signs that an answer may not be the candidate's own, put together for a person (ADR-0109;
product audit Q66). No sign means much alone: people pause, speak evenly and prepare. So signs are
counted together, each says what was seen in plain words, and the result is a note until two weak
ones or a strong one meet. It never touches a score and never ends an interview; a recruiter reads
it next to the answer and the recording.

- strong: wording only an AI tool leaves behind; the same answer as an earlier one, or as another
  candidate's.
- weak: written rather than spoken wording; a long silence followed by long fluent speech; a pace
  too even for speech; the interview window left, or something pasted, while answering.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any, Literal

from hirevion_core.interview_languages import gloss

FLAG = "integrity_review"
LONG_WORDS = 60
SILENCE_SECONDS = 20.0
FLUENT_WORDS_PER_SECOND = 2.0
FILLER_SHARE = 0.01
EVEN_PACE = 0.35
"""The spread of the gaps between words, as a share of their average. Speech is well above 0.6;
reading aloud is lower; a played or synthetic voice is lower still."""
EVEN_PACE_WORDS = 40
NEAR = timedelta(seconds=20)
ALIKE = 0.8
ALIKE_WORDS = 25
_SHINGLE = 4

_AI_TELLS = re.compile(
    r"\b(as an ai(\s+language)?\s+model|as a large language model|i (cannot|can't) browse|"
    r"chatgpt|openai|my training data|knowledge cutoff|certainly!? here(?:'s| is))\b",
    re.IGNORECASE,
)
_WRITTEN = re.compile(
    r"\b(in conclusion|in summary|to summari[sz]e|firstly|secondly|thirdly|furthermore|moreover|"
    r"additionally|it is important to note|it's important to note|it is worth noting|"
    r"it's worth noting|here are (?:some|the|a few)|key (?:points|considerations|takeaways)|"
    r"delve|leverag\w+|ensur\w+ that|a comprehensive|robust and scalable|best practices include|"
    r"plays? a (?:crucial|vital|key) role)\b",
    re.IGNORECASE,
)
WRITTEN_MARKS = 3
_FILLERS = re.compile(
    r"\b(?:um+|uh+|erm*|hmm+|you know|i mean|sort of|kind of|basically|actually|okay so|so yeah)\b",
    re.IGNORECASE,
)
_LEFT_WINDOW = frozenset(
    {"APPLICATION_FOCUS_CHANGE", "UNEXPECTED_WINDOW", "WINDOW_MINIMIZED", "EDITOR_FOCUS_CHANGE"}
)
_PASTE = frozenset({"EDITOR_PASTE"})


@dataclass(frozen=True, slots=True)
class Delivery:
    """How an answer was spoken. Every part is optional: a typed or simulated turn has none."""

    started_at: datetime | None = None
    ended_at: datetime | None = None
    asked_at: datetime | None = None
    question_seconds: float = 0.0
    """About how long the question took to say, taken off the silence before the answer."""
    pace: float | None = None
    """The spread of the gaps between words (see `EVEN_PACE`), when speech-to-text timed them."""

    @property
    def silence(self) -> float | None:
        if self.started_at is None or self.asked_at is None:
            return None
        waited = (self.started_at - self.asked_at).total_seconds() - self.question_seconds
        return max(0.0, waited)

    @property
    def seconds(self) -> float | None:
        if self.started_at is None or self.ended_at is None:
            return None
        return max(0.0, (self.ended_at - self.started_at).total_seconds())


@dataclass(frozen=True, slots=True)
class Around:
    """What else is known about the moment of an answer."""

    events: Sequence[tuple[str, datetime]] = ()
    """The proctoring events of the interview, as (kind, when)."""
    others: Sequence[str] = ()
    """What other candidates answered to the same question."""


@dataclass(frozen=True, slots=True)
class Reason:
    signal: str
    strong: bool
    detail: str


@dataclass(slots=True)
class Integrity:
    reasons: list[Reason] = field(default_factory=list)

    @property
    def level(self) -> Literal["none", "note", "review"]:
        if not self.reasons:
            return "none"
        if len(self.reasons) >= 2 or any(r.strong for r in self.reasons):
            return "review"
        return "note"

    def as_json(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "reasons": [{"signal": r.signal, "detail": r.detail} for r in self.reasons],
        }


def fingerprint(text: str) -> str:
    """The answer with case, punctuation and spacing removed, to spot a repeated paste."""
    return " ".join(re.findall(r"[a-z0-9]+", gloss(text).lower()))


def _shingles(mark: str) -> set[tuple[str, ...]]:
    found = mark.split()
    return {tuple(found[i : i + _SHINGLE]) for i in range(max(0, len(found) - _SHINGLE + 1))}


def alike(first: str, second: str) -> float:
    """How much of the shorter of two fingerprints is in the other, by runs of four words."""
    a, b = _shingles(first), _shingles(second)
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def pace_of(starts: Sequence[float]) -> float | None:
    """The spread of the gaps between words' start times, in seconds; None for too few. Pauses
    between sentences count too: they are what makes speech sound like speech."""
    gaps = [b - a for a, b in pairwise(starts) if b > a]
    if len(gaps) < EVEN_PACE_WORDS:
        return None
    mean = sum(gaps) / len(gaps)
    spread = (sum((g - mean) ** 2 for g in gaps) / len(gaps)) ** 0.5
    return round(spread / mean, 3) if mean else None


def look(
    text: str,
    *,
    earlier: Sequence[str] = (),
    delivery: Delivery | None = None,
    around: Around | None = None,
) -> Integrity:
    """The signs in one answer. `earlier` are the fingerprints of this candidate's answers."""
    result = Integrity()

    def add(signal: str, strong: bool, detail: str) -> None:
        result.reasons.append(Reason(signal, strong, detail))

    count = len(text.split())
    mark = fingerprint(text)
    if _AI_TELLS.search(text):
        add("ai_wording", True, "It uses words that an AI tool uses about itself.")
    if len(mark) >= 40 and mark in earlier:
        add("repeated_answer", True, "It is the same as an earlier answer in this interview.")
    if around is not None and count >= ALIKE_WORDS:
        closest = max((alike(mark, fingerprint(other)) for other in around.others), default=0.0)
        if closest >= ALIKE:
            add(
                "same_as_another_candidate",
                True,
                f"About {round(closest * 100)}% of it matches another candidate's answer to the "
                "same question.",
            )
    marks = {m.group(0).lower() for m in _WRITTEN.finditer(text)}
    if len(marks) >= WRITTEN_MARKS:
        shown = ", ".join(f"“{m}”" for m in sorted(marks)[:3])
        add("written_wording", False, f"It sounds written rather than spoken: {shown}.")
    if delivery is not None:
        silence, seconds = delivery.silence, delivery.seconds
        fillers = len(_FILLERS.findall(text)) / max(1, count)
        if (
            silence is not None
            and seconds
            and silence >= SILENCE_SECONDS
            and count >= LONG_WORDS
            and count / seconds >= FLUENT_WORDS_PER_SECOND
            and fillers <= FILLER_SHARE
        ):
            add(
                "silence_then_fluent",
                False,
                f"About {round(silence)} seconds of silence, then {count} words without a "
                "hesitation.",
            )
        if delivery.pace is not None and delivery.pace < EVEN_PACE and count >= EVEN_PACE_WORDS:
            add("even_pace", False, "The pace is very even, as when reading aloud.")
        if around is not None and delivery.asked_at is not None:
            end = (delivery.ended_at or delivery.started_at or delivery.asked_at) + NEAR
            near = [kind for kind, at in around.events if delivery.asked_at <= at <= end]
            left = sum(1 for kind in near if kind in _LEFT_WINDOW)
            if left:
                times = "once" if left == 1 else f"{left} times"
                add("left_window", False, f"The interview window was left {times} meanwhile.")
            if any(kind in _PASTE for kind in near):
                add("paste", False, "Text was pasted into the code area meanwhile.")
    return result
