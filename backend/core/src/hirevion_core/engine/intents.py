"""What a candidate's words ask of the interviewer (ADR-0109), decided before any model sees
them. An answer is the default: everything else has to be plain, because an answer taken for a
request would be lost, and because engineers stop containers, end transactions and skip lists in
their answers all day long.

Two guards keep that so. Most requests are recognised only in a short utterance, and the ones that
share their words with engineering (stopping, leaving, skipping) only when they are the whole of
what was said, or when they name the interview itself.

The words themselves are the language packs' (`hirevion_core.interview_languages`, ADR-0161); here
is the order they are tried in, and how long an utterance may be.
"""

from __future__ import annotations

import re
from typing import Literal, get_args

from hirevion_core import interview_languages as languages
from hirevion_core.engine import faq
from hirevion_core.engine.meaning import plain
from hirevion_core.interview_languages import Hearing

Intent = Literal[
    "answer",
    "repeat",
    "clarify",
    "moment",
    "dont_know",
    "silence",
    "manipulation",
    "no_more",
    "stop",
    "unwell",
    "hearing",
    "identity",
    "time_left",
    "hint",
    "skip",
    "complaint",
    "abuse",
    "language",
    "job_question",
    "feedback",
    "scope",
    "filler",
]
INTENTS: tuple[str, ...] = get_args(Intent)
KEEPS_OPEN = frozenset(
    {
        "repeat",
        "clarify",
        "moment",
        "hearing",
        "identity",
        "time_left",
        "hint",
        "complaint",
        "abuse",
        "language",
        "job_question",
        "feedback",
        "scope",
        "filler",
    }
)
"""The candidate said something, but not an answer: the question stays open."""

SHORT_WORDS = 12
STOP_WORDS = 40
UNWELL_WORDS = 30


def words(text: str) -> list[str]:
    return languages.words(text)


def mentions_manipulation(text: str) -> bool:
    return any(h.manipulation.search(h.fold(text)) for h in languages.hearings(text))


def wants_to_stop(text: str) -> Literal["stop", "unwell"] | None:
    """Whether the candidate asks to stop, or says they aren't well enough to go on."""
    count = len(words(text))
    for hearing in languages.hearings(text):
        flat = hearing.fold(text)
        if count <= UNWELL_WORDS and hearing.unwell.search(flat):
            return "unwell"
        if (
            count <= STOP_WORDS
            and not hearing.not_stopping.search(flat)
            and hearing.stop.search(flat)
        ):
            return "stop"
    return None


def carries_on(text: str) -> bool:
    """Whether someone the interview waits for says that they are ready to go on."""
    if len(words(text)) > SHORT_WORDS:
        return False
    for hearing in languages.hearings(text):
        flat = hearing.fold(text)
        if (
            (hearing.carry_on.search(flat) or hearing.ready.search(flat))
            and not hearing.cannot_carry_on.search(flat)
            and not hearing.not_yet.search(flat)
        ):
            return True
    return False


def confirms(text: str) -> bool | None:
    """The answer to "would you like to stop here?": True to stop, False to carry on, None when
    it is neither. Stopping can't be undone, so a mumbled "okay" isn't taken for a yes."""
    flat = plain(text)
    if len(words(flat)) > SHORT_WORDS:
        return None if wants_to_stop(flat) is None else True
    for hearing in languages.hearings(flat):
        said = _confirms(hearing.fold(flat), hearing, wants_to_stop(flat) is not None)
        if said is not None:
            return said
    return None


def _confirms(flat: str, hearing: Hearing, stopping: bool) -> bool | None:
    if hearing.cannot_carry_on.search(flat):
        return True
    if hearing.carry_on.search(flat) or hearing.not_stopping.search(flat):
        return False
    if stopping or hearing.yes.search(flat):
        return True
    if hearing.no.search(flat):
        return False
    return None


def language_named(text: str) -> str | None:
    """The code of the language someone asks for by name: "can we do this in Hindi?" is `hi`."""
    for hearing in languages.hearings(text):
        flat = hearing.fold(plain(text))
        for code, pattern in hearing.languages.items():
            if code != "en" and pattern.search(flat):
                return code
        if hearing.languages["en"].search(flat):
            return "en"
    return None


def classify(text: str, *, final_questions: bool = False) -> Intent:
    """What the candidate's words ask for. Requests are only recognised in short utterances, so
    an answer that happens to contain "let me think" is still an answer.

    Which language they are read in follows from their script, not from the interview's language:
    in an interview in Hindi people also ask in English, and the other way round."""
    stripped = plain(text)
    found = words(stripped)
    if not found:
        return "silence"
    if mentions_manipulation(stripped):
        return "manipulation"
    for hearing in languages.hearings(stripped):
        intent = _classify(hearing.fold(stripped), hearing, found, final_questions)
        if intent != "answer":
            return intent
    return "answer"


def _classify(stripped: str, hearing: Hearing, found: list[str], final_questions: bool) -> Intent:
    if len(found) <= 6 and all(w.strip(".'-") in hearing.filler for w in words(stripped.lower())):
        return "filler"
    stopping = wants_to_stop(stripped)
    if stopping is not None:
        return stopping
    short = len(found) <= SHORT_WORDS
    if final_questions and short and hearing.no_more.search(stripped):
        return "no_more"
    if len(found) <= SHORT_WORDS + 8:
        if hearing.abuse.search(stripped):
            return "abuse"
        if hearing.complaint.search(stripped):
            return "complaint"
        if hearing.language.search(stripped):
            return "language"
    if short:
        requests: tuple[tuple[Intent, re.Pattern[str]], ...] = (
            ("feedback", hearing.feedback),
            ("clarify", hearing.clarify),
            ("hearing", hearing.hearing),
            ("repeat", hearing.repeat),
            ("identity", hearing.identity),
            ("time_left", hearing.time_left),
            ("moment", hearing.moment),
            ("dont_know", hearing.dont_know),
            ("hint", hearing.hint),
            ("skip", hearing.skip),
        )
        for intent, pattern in requests:
            if pattern.search(stripped):
                return intent
    if faq.about_the_job(stripped):
        return "job_question"
    if short and not final_questions and hearing.scope.search(stripped):
        return "scope"
    return "answer"
