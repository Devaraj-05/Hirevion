"""What a person agrees to when they apply, one purpose at a time (ADR-0128's rule, ADR-0151).

The words are kept here and not in the web app, because they are the record: the form shows them,
and the application stores the very words and the version of each policy that was linked beside
them. A change of the words is a new `NOTICE_VERSION`.

Two purposes are needed to apply at all. Being kept for later jobs is not: it is a separate box,
never ticked in advance, and saying no changes nothing about this application.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from hirevion_core.access.errors import Invalid
from hirevion_core.candidate_portal.notices import current_versions
from hirevion_core.locales import resolve_locale

ApplyPurpose = Literal["application", "ai_screening", "future_jobs"]
PURPOSES: tuple[ApplyPurpose, ...] = ("application", "ai_screening", "future_jobs")
REQUIRED: frozenset[ApplyPurpose] = frozenset({"application", "ai_screening"})
NOTICE_VERSION = "2026-12-23"
POLICIES: Mapping[ApplyPurpose, tuple[str, ...]] = {
    "application": ("privacy", "data-retention"),
    "ai_screening": ("privacy",),
    "future_jobs": ("data-retention", "deletion"),
}
_WORDS: Mapping[ApplyPurpose, str] = {
    "application": (
        "{company} may keep what I send here, with my resume, and use it to consider me for "
        "this job."
    ),
    "ai_screening": (
        "Software may read my resume and compare it with what the job asks for. A person at "
        "{company} makes every decision."
    ),
    "future_jobs": (
        "{company} may also keep my details for up to {days} days and write to me about "
        "other jobs that fit. I can take this back at any time."
    ),
}
# Both shipped languages are English and say the same; a language with words of its own goes here.
WORDING: Mapping[str, Mapping[ApplyPurpose, str]] = {"en-IN": _WORDS, "en-US": _WORDS}


@dataclass(frozen=True, slots=True)
class Ask:
    purpose: ApplyPurpose
    required: bool
    text: str
    policies: tuple[str, ...]


def asks(company: str, locale: str | None, *, future_days: int) -> list[Ask]:
    """The boxes of the form, in order. `future_days` is the organisation's own limit."""
    words = WORDING[resolve_locale(locale)]
    return [
        Ask(
            purpose,
            purpose in REQUIRED,
            words[purpose].format(company=company, days=future_days),
            POLICIES[purpose],
        )
        for purpose in PURPOSES
    ]


def answered(
    company: str,
    locale: str | None,
    agreed: Collection[str],
    now: datetime,
    *,
    future_days: int,
) -> dict[str, Any]:
    """The record of what they agreed to, and what they left out. Refused without the purposes
    that applying needs."""
    for purpose in PURPOSES:
        if purpose in REQUIRED and purpose not in agreed:
            raise Invalid("consent-required", "Agree to this to apply", field=f"agree/{purpose}")
    return {
        "notice_version": NOTICE_VERSION,
        "locale": resolve_locale(locale),
        "given_at": now.isoformat(),
        "policies": current_versions(),
        "items": [
            {"purpose": ask.purpose, "text": ask.text, "accepted": ask.purpose in agreed}
            for ask in asks(company, locale, future_days=future_days)
        ],
        "future_days": future_days,
    }
