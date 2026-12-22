"""Speech and fairness (ADR-0107): an answer reaches the evaluator through speech recognition, so
how the person sounds must not become a score.

- **Transcript confidence.** The recogniser gives each spoken turn a confidence. An answer's is
  the mean of its turns' weighted by their words; under `LOW_TRANSCRIPT_CONFIDENCE` the question
  is flagged `low_transcript_confidence`: a person should listen to it, because the words scored
  may not be the words said. The score itself is not changed.
- **No judgement of speech.** The rubric forbids it, and a rationale, note or finding that still
  talks about an accent, pronunciation or fluency is dropped here and the question flagged
  `speech_style_mentioned`, so a person checks what the score was based on.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Protocol

LOW_TRANSCRIPT_CONFIDENCE = 0.80
LOW_CONFIDENCE_FLAG = "low_transcript_confidence"
SPEECH_STYLE_FLAG = "speech_style_mentioned"

# Words about how someone speaks. The technical senses are left alone: an accent colour, accented
# characters, a fluent interface, a stuttering animation.
_STYLE = re.compile(
    r"\baccents?\b(?![- ](?:colou?rs?|insensitive|sensitive|marks?|characters?|stripping))"
    r"|\b(?:heavily|strongly|thickly|slightly)[- ]accented\b"
    r"|\baccented (?:speech|english|voice|delivery|speaker)\b"
    r"|\bpronunciation\b|\b(?:mis)?pronounc\w*|\benunciat\w*|\bintonation\b|\bdiction\b"
    r"|\bfluency\b|\bdisfluen\w*|\b(?:non-?|not |in)fluent\b"
    r"|\bfluent(?:ly)? (?:in |spoken |english|hindi|speaker|speech|delivery)"
    r"|\bspeaks? fluently\b"
    r"|\b(?:non-?)?native (?:speakers?|english|level english)\b|\bmother tongue\b"
    r"|\bbroken english\b|\b(?:poor|weak|limited|bad) (?:spoken )?english\b"
    r"|\b(?:spoken|verbal) english\b|\benglish (?:skills?|proficiency|language skills?)\b"
    r"|\bstammer\w*|\bstutter(?:s|ed|ing)?\b(?! (?:animation|frames?|playback|video))"
    r"|\bfiller words?\b|\bgrammar slips?\b|\bgrammatical(?:ly)? (?:errors?|mistakes?|slips?)\b",
    re.IGNORECASE,
)


class Spoken(Protocol):
    @property
    def text(self) -> str: ...
    @property
    def confidence(self) -> float | None: ...


def answer_confidence(turns: Sequence[Spoken]) -> float | None:
    """The turns' recognition confidence weighted by their words; None when none is known (a
    typed answer, or an interview from before it was kept)."""
    known = [(turn.confidence, len(turn.text.split())) for turn in turns if turn.confidence]
    words = sum(count for _, count in known)
    if not words:
        return None
    return round(sum(float(value or 0) * count for value, count in known) / words, 3)


def is_low(confidence: float | None) -> bool:
    return confidence is not None and confidence < LOW_TRANSCRIPT_CONFIDENCE


def mentions_speech_style(text: str) -> bool:
    return bool(_STYLE.search(text))


def without_speech_style(text: str) -> tuple[str, bool]:
    """`text`, or nothing when it judges how the person speaks; and whether it was dropped."""
    return ("", True) if mentions_speech_style(text) else (text, False)
