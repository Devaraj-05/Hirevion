"""The language one interview is held in (ADR-0161; product audit Q59): chosen in the template,
again when scheduling, and until the interview starts by a recruiter, or by the candidate where
the recruiter allows it.

`interviews.locale` says it, and nothing else does: a language's pack names the locale its
interviews have (`hi-IN`), and English keeps the organisation's own (`en-IN`, `en-US`).
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.interview_languages import CODES, PACKS, LanguagePack, language_of, pack_for
from hirevion_core.interviews.lifecycle import By, record_event
from hirevion_core.models import Interview, Organization

UNKNOWN_LANGUAGE = "Interviews can't be held in that language"
NOT_STARTED = ("scheduled", "invited")


def require_known(language: str) -> None:
    if language not in CODES:
        raise Invalid("unknown-interview-language", UNKNOWN_LANGUAGE, field="language")


def may_choose(interview: Interview) -> bool:
    """Whether the candidate may still ask for another language."""
    allowed = bool((interview.policy or {}).get("language_choice"))
    return allowed and interview.status in NOT_STARTED


def choices(interview: Interview) -> list[LanguagePack]:
    return list(PACKS.values()) if may_choose(interview) else []


async def change_language(
    session: AsyncSession, interview: Interview, language: str, by: By
) -> bool:
    """Holds `interview` in `language` from now on; False when it is already. The caller holds
    the interview's row, so a start that comes at the same time waits for this or refuses it."""
    from hirevion_core.interviews.plan import queue_plan  # it reads the templates, which read this

    require_known(language)
    if interview.status not in NOT_STARTED:
        raise Conflict(
            "interview-started", "The language can only be changed before the interview starts"
        )
    if by.type == "candidate" and not may_choose(interview):
        raise Conflict("language-fixed", "The recruiting team has set this interview's language")
    before = language_of(interview.locale)
    if language == before:
        return False
    organization = await session.get_one(Organization, interview.organization_id)
    interview.locale = pack_for(language).locale or organization.default_locale
    await session.flush()
    await record_event(
        session,
        interview,
        "language_changed",
        by,
        from_status=interview.status,
        details={"from": before, "to": language},
    )
    # The questions that are prepared already are put into the new language.
    await queue_plan(session, interview, action="translate")
    return True
