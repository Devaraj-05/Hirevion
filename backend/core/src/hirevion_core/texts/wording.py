"""Every text there is. They are few and fixed, because India's SMS rules and WhatsApp only let
through texts that were approved beforehand, word for word.

None of them holds a score, a result, a password or a link that signs somebody in: a text shows on
a locked phone, and a number can change hands. They say that there is something, and where."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Literal

Channel = Literal["sms", "whatsapp"]
CHANNELS: tuple[Channel, ...] = ("sms", "whatsapp")
Purpose = Literal["code", "invitation", "reminder", "booking", "change", "help_answered", "message"]
PURPOSES: tuple[Purpose, ...] = (
    "code",
    "invitation",
    "reminder",
    "booking",
    "change",
    "help_answered",
    "message",
)
FIELD_MAX = 30
"""India's DLT templates take no longer value in one place."""

FIELDS: dict[Purpose, tuple[str, ...]] = {
    "code": ("code",),
    "invitation": ("job",),
    "reminder": ("job", "when"),
    "booking": ("job", "when"),
    "change": ("job",),
    "help_answered": (),
    "message": ("job",),
}
"""What differs from text to text, in the order templates number them. The company and the page are
part of the approved text."""

_ENGLISH: dict[Purpose, str] = {
    "code": "{code} is your code for texts from {company}. It works for 10 minutes. "
    "Don't give it to anyone.",
    "invitation": "{company} invites you to an interview for {job}. "
    "Your email says what to do. {page}",
    "reminder": "{company}: reminder of your interview for {job}, {when}. {page}",
    "booking": "{company}: your interview for {job} is booked for {when}. {page}",
    "change": "{company}: something about your interview for {job} has changed. {page}",
    "help_answered": "{company} answered your request for help. Read it in the interview app.",
    "message": "{company} sent you an email about {job}. Please look at your inbox.",
}
TEXTS: dict[str, dict[Purpose, str]] = {"en-IN": _ENGLISH, "en-US": _ENGLISH}
STOP_LINE = " Reply STOP to end."
"""On the first texts somebody gets, where they can answer: a number, not a sender's name."""
_WITH_STOP: frozenset[Purpose] = frozenset({"code", "invitation"})

_AGREE: dict[Channel, str] = {
    "sms": "{company} may send text messages (SMS) about my interviews and applications to this "
    "number. I can stop them at any time. My mobile company may charge me for receiving them.",
    "whatsapp": "{company} may send WhatsApp messages about my interviews and applications to "
    "this number. I can stop them at any time.",
}

_GSM = re.compile(
    r"[A-Za-z0-9 @£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ!\"#¤%&'()*+,\-./:;<=>?¡ÄÖÑܧ¿äöñüà]*"
)


def agreement(channel: Channel, company: str) -> str:
    """What a candidate agrees to. It is kept with their consent, as they read it."""
    return _AGREE[channel].format(company=company)


def short(value: str) -> str:
    """A value that fits its place in an approved template."""
    value = " ".join(value.split())
    return value if len(value) <= FIELD_MAX else f"{value[: FIELD_MAX - 3].rstrip()}..."


def _filled(
    purpose: Purpose, locale: str, company: str, page: str, values: Mapping[str, str], stop: bool
) -> str:
    written = TEXTS.get(locale, _ENGLISH)[purpose].format(company=company, page=page, **values)
    return written + (STOP_LINE if stop and purpose in _WITH_STOP else "")


def text(
    purpose: Purpose,
    values: Mapping[str, str],
    *,
    locale: str,
    company: str,
    page: str,
    stop: bool,
) -> str:
    return _filled(purpose, locale, company, page, values, stop)


def to_register(
    purpose: Purpose,
    *,
    locale: str,
    company: str,
    page: str,
    stop: bool,
    place: str = "{#var#}",
) -> str:
    """The text as it is entered at the operator or provider. `place` stands where a value goes; an
    "N" in it becomes the value's number."""
    marks = {
        name: place.replace("N", str(number)) for number, name in enumerate(FIELDS[purpose], 1)
    }
    return _filled(purpose, locale, company, page, marks, stop)


def segments(body: str) -> int:
    """How many SMS it is charged as: 160 characters of the GSM alphabet, or 70 of any other;
    153 and 67 once it takes several."""
    plain = _GSM.fullmatch(body) is not None
    length = len(body) if plain else len(body.encode("utf-16-le")) // 2
    one, each = (160, 153) if plain else (70, 67)
    return 1 if length <= one else -(-length // each)
