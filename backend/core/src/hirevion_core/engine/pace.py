"""How long each step of a reply may take (product audit Q22, ADR-0113).

The target is the first sound within 2.5 s of the last word for 95 of 100 answers (master plan
§6.8). Every step has a budget, and the steps that wait for somebody else are cut off at theirs:
the reply then goes on with what there is. Nothing is lost by that: the live analysis only picks
the next question, and every answer is judged in full after the interview.
"""

from __future__ import annotations

from typing import Final

SILENCE_SECONDS = 0.55
"""What voice detection (Silero) waits for before it calls the speech over."""
TRANSCRIPT_SECONDS = 1.0
"""From that silence after an answer to its final transcript. After this the words heard so far are
the answer, and what the final transcript adds joins it later."""
ANALYSIS_SECONDS = 3.5
"""The live analysis. After this the rules' own look at the answer picks the next question."""
THINKING_SECONDS = 4.5
"""The analysis and the follow-up's wording together. The follow-up gets what is left; without the
model's wording the prepared one is asked."""
FOLLOW_UP_LEAST_SECONDS = 1.0

BUDGETS: Final[dict[str, float]] = {
    "first_sound": 2.5,
    "stt": SILENCE_SECONDS + TRANSCRIPT_SECONDS + 0.1,
    "analysis": ANALYSIS_SECONDS,
    "follow_up": THINKING_SECONDS - FOLLOW_UP_LEAST_SECONDS,
    "saving": 0.3,
    "thinking": THINKING_SECONDS + 0.5,
    "tts_ttfb": 1.0,
}
"""Each step's budget in seconds, by the name it is measured under (`Signals.voice`)."""


def follow_up_seconds(thought: float) -> float:
    """What the follow-up's wording may still take after `thought` seconds of analysis."""
    return max(FOLLOW_UP_LEAST_SECONDS, THINKING_SECONDS - thought)
