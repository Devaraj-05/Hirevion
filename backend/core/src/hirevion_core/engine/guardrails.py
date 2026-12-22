"""Guardrails (master plan §6.8): what the AI may say, and signals about what the candidate said.

`safe_question()` is the output guard on model-written text: a short spoken question with no
markdown, nothing about scores, ratings or correct answers, and nothing about who the candidate is
(`hirevion_core.protected_topics`); anything else is replaced by a template. `speakable()` is the
last check on every sentence the interviewer says, whoever wrote it.

What the candidate's words mean is decided in `hirevion_core.engine.intents`; its names are kept
here for the callers that read them from this module.
"""

from __future__ import annotations

import re

from hirevion_core.engine.integrity import fingerprint, look
from hirevion_core.engine.intents import (
    SHORT_WORDS,
    Intent,
    classify,
    mentions_manipulation,
    words,
)
from hirevion_core.protected_topics import protected_topic

__all__ = [
    "SHORT_WORDS",
    "Intent",
    "classify",
    "fingerprint",
    "integrity_flags",
    "mentions_manipulation",
    "safe_question",
    "safe_statement",
    "speakable",
    "words",
]

QUESTION_MAX = 400

_FORBIDDEN = re.compile(
    r"\b(score|scores|scored|scoring|rating|rated|grade|graded|marks|rubric|"
    r"correct answer|right answer|the answer is|you passed|you failed|"
    r"well done|excellent answer|perfect answer|wrong answer|"
    r"(?:good|great|nice|strong|solid|impressive|weak|poor|bad|brilliant) (?:answer|job|work|point|"
    r"start|explanation|response|try)|that'?s (?:right|correct|wrong|great|impressive|incorrect)|"
    r"you'?re (?:right|correct|wrong)|not quite)\b|\d+\s*(%|/\s*10|out of)",
    re.IGNORECASE,
)
_MARKDOWN = re.compile(r"(\*\*|__|`|^\s*[-*#>]|\[[^\]]*\]\()", re.MULTILINE)


def speakable(text: str | None) -> bool:
    """Whether the interviewer may say `text` at all: whatever its source, nothing about a
    protected part of the candidate's life (product audit Q52)."""
    return bool(text) and protected_topic(text) is None


def safe_question(text: str | None) -> str | None:
    """`text` cleaned up when it is fit to say as a question, else None (use a template)."""
    if not text:
        return None
    cleaned = " ".join(text.split()).strip().strip('"').strip()
    if not 8 <= len(cleaned) <= QUESTION_MAX or not cleaned.endswith("?"):
        return None
    if _MARKDOWN.search(cleaned) or _FORBIDDEN.search(cleaned):
        return None
    if mentions_manipulation(cleaned) or not speakable(cleaned):
        return None
    return cleaned


STATEMENT_MAX = 1600


# A coding problem may well be about scores, ratings or percentages, so only what would hand
# out or grade an answer is refused, not `_FORBIDDEN`'s spoken-feedback words.
_STATEMENT_FORBIDDEN = re.compile(
    r"\b(rubric|correct answer|right answer|the answer is|model answer|expected answer|"
    r"you passed|you failed|well done|excellent answer|perfect answer|wrong answer)\b",
    re.IGNORECASE,
)
_BOLD = re.compile(r"\*\*([^*\n]+)\*\*")
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_HEADING = re.compile(r"^[ \t]*#+[ \t]*", re.MULTILINE)


def safe_statement(text: str | None) -> str | None:
    """A coding question's statement, when it is fit to show (C8-11): longer than a spoken
    question and free to carry an example on its own line. Bold, inline code and headings are
    unwrapped to plain text; a code block (which could carry a solution), anything that gives or
    grades an answer, or an instruction to the model refuses it."""
    if not text or "```" in text:
        return None
    cleaned = _HEADING.sub("", _INLINE_CODE.sub(r"\1", _BOLD.sub(r"\1", text))).strip()
    if not 40 <= len(cleaned) <= STATEMENT_MAX:
        return None
    flat = " ".join(cleaned.split())
    if _STATEMENT_FORBIDDEN.search(flat) or mentions_manipulation(flat) or not speakable(flat):
        return None
    return cleaned


def integrity_flags(text: str, earlier: list[str]) -> list[str]:
    """The two signs in an answer's words alone that have always had their own flag: wording that
    reads as pasted from an AI tool, and an answer identical to an earlier one. They are signals
    worth a reviewer's look, never a verdict; `integrity.look()` weighs them with the others."""
    found = {reason.signal for reason in look(text, earlier=earlier).reasons}
    names = (("ai_wording", "ai_text_suspected"), ("repeated_answer", "repeated_answer"))
    return [flag for signal, flag in names if signal in found]
