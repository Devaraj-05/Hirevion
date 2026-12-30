"""The languages an interview can be held in (ADR-0161; product audit Q59).

A pack holds all there is to a language: every sentence, what is recognised in the candidate's
words, the voice, the hearing and what the prompts are told (`pack.py`). `pack_for` gives the one an
interview is held in. Another language is another module like `hi.py` and one line in `PACKS`;
`docs/localisation.md` has the steps.
"""

from __future__ import annotations

from functools import lru_cache

from hirevion_core.interview_languages.en import ENGLISH
from hirevion_core.interview_languages.hi import HINDI
from hirevion_core.interview_languages.pack import (
    Hearing,
    LanguagePack,
    Phrases,
    Prompts,
    Speech,
)
from hirevion_core.interview_languages.text import LETTERS, snippet, words

__all__ = [
    "CODES",
    "DEFAULT",
    "LETTERS",
    "PACKS",
    "Hearing",
    "LanguagePack",
    "Phrases",
    "Prompts",
    "Speech",
    "answered_in",
    "gloss",
    "hearings",
    "language_of",
    "pack_for",
    "pack_of_text",
    "protected_topic",
    "snippet",
    "words",
]

PACKS: dict[str, LanguagePack] = {pack.code: pack for pack in (ENGLISH, HINDI)}
CODES: tuple[str, ...] = tuple(PACKS)
DEFAULT = ENGLISH.code


def language_of(value: str | None) -> str:
    """The language of a locale or a code: `hi-IN` and `hi` are `hi`; one there is no pack for is
    English."""
    code = (value or DEFAULT).replace("_", "-").split("-")[0].lower()
    return code if code in PACKS else DEFAULT


def pack_for(value: str | None) -> LanguagePack:
    return PACKS[language_of(value)]


def pack_of_text(text: str) -> LanguagePack:
    """The language `text` is written in, by its script; English when no other pack's."""
    return next((pack for pack in _SCRIPTS if pack.written_in(text)), ENGLISH)


def answered_in(text: str) -> LanguagePack:
    """The language an answer was given in as far as judging it goes (ADR-0161): one with any
    words in another script is read, and shown to the reviewer, as that language."""
    return _heard_in(text)[0]


_SCRIPTS = tuple(pack for pack in PACKS.values() if pack.hearing.letters is not None)


@lru_cache(maxsize=4096)
def _heard_in(text: str) -> tuple[LanguagePack, ...]:
    own = [p for p in _SCRIPTS if p.hearing.letters and p.hearing.letters.search(text)]
    return (*own, ENGLISH)


def hearings(text: str) -> tuple[Hearing, ...]:
    """What recognises requests in `text`, by the script it is written in and not by the
    interview's language: people mix the two. English comes last, for the words among them."""
    return tuple(pack.hearing for pack in _heard_in(text))


@lru_cache(maxsize=4096)
def gloss(text: str) -> str:
    """`text` read word for word in English where it is in another script; English stays."""
    for pack in _heard_in(text)[:-1]:
        text = pack.gloss(text)
    return text


def protected_topic(text: str) -> str | None:
    """The protected part of a life `text` asks about in a language other than English
    (`hirevion_core.protected_topics` has the English ones)."""
    for pack in _heard_in(text)[:-1]:
        flat = pack.hearing.fold(text)
        for topic, pattern in pack.hearing.protected.items():
            if pattern.search(flat):
                return topic
    return None
