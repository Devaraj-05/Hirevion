"""Being kept for future jobs (audit Q102; ADR-0144): the consent purpose `future_jobs`.

A candidate agrees to it on its own, in the portal or on the careers page, and never as a
condition of anything. It holds until the day they were told (`keep_until`), or less when the
organisation has shortened its retention since. Taking it back works at once: they are out of the
search for past candidates, and what was still open for them there is closed.

`eligible()` is the one place that says who may be found."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Conflict
from hirevion_core.audit import AuditEntry, AuditService
from hirevion_core.branding import brand
from hirevion_core.governance.retention import get_policy
from hirevion_core.locales import resolve_locale
from hirevion_core.models import CandidateAccount, FutureJobConsent, PastCandidateContact

CONSENT_KIND = "future_jobs"
NOTICE_VERSION = "future-jobs-2026-12-23"
_WORDS = (
    "{company} may keep my details and my resume until {day} and look at them for other jobs. "
    "It may write to me about a job that fits. I can take this back here at any time."
)
WORDING: dict[str, str] = {"en-IN": _WORDS, "en-US": _WORDS}
_audit = AuditService()


async def wording(
    session: AsyncSession, organization_id: UUID, locale: str | None, now: datetime
) -> tuple[str, datetime]:
    """What a candidate is asked now, and the day it would hold until."""
    days = (await get_policy(session, organization_id))[CONSENT_KIND]
    until = now + timedelta(days=days)
    company = (await brand(session, organization_id)).name
    text = WORDING[resolve_locale(locale)].format(company=company, day=f"{until.day} {until:%B %Y}")
    return text, until


def eligible(now: datetime, days: int) -> ColumnElement[bool]:
    """A consent that stands: not taken back, and not past its day or the organisation's own
    limit."""
    return and_(
        FutureJobConsent.withdrawn_at.is_(None),
        FutureJobConsent.keep_until > now,
        FutureJobConsent.given_at > now - timedelta(days=days),
    )


async def standing(
    session: AsyncSession, organization_id: UUID, candidate_id: UUID, now: datetime
) -> FutureJobConsent | None:
    days = (await get_policy(session, organization_id))[CONSENT_KIND]
    found: FutureJobConsent | None = await session.scalar(
        select(FutureJobConsent).where(
            FutureJobConsent.candidate_id == candidate_id, eligible(now, days)
        )
    )
    return found


async def _note(
    session: AsyncSession,
    account: CandidateAccount,
    action: str,
    row: FutureJobConsent,
    ip: str | None,
    user_agent: str | None,
) -> None:
    await _audit.append(
        session,
        account.organization_id,
        AuditEntry(
            action=action,
            resource_type="candidate",
            resource_id=str(account.candidate_id),
            actor_type="candidate",
            actor_id=str(account.id),
            ip=ip,
            user_agent=user_agent,
            details={
                "purpose": CONSENT_KIND,
                "consent_id": str(row.id),
                "notice_version": row.notice_version,
            },
        ),
    )


async def agree(
    session: AsyncSession,
    account: CandidateAccount,
    *,
    notice_version: str = NOTICE_VERSION,
    ip: str | None = None,
    user_agent: str | None = None,
    now: datetime | None = None,
) -> FutureJobConsent:
    """The candidate agrees in the portal, or again for a further period: a new record each time,
    with the words they read."""
    if notice_version != NOTICE_VERSION:
        raise Conflict("notice-changed", "The words changed; read them again")
    moment = now or datetime.now(UTC)
    text, until = await wording(session, account.organization_id, account.locale, moment)
    await _close(session, account.candidate_id, moment)
    row = FutureJobConsent(
        organization_id=account.organization_id,
        candidate_id=account.candidate_id,
        channel="portal",
        notice_version=NOTICE_VERSION,
        wording=text,
        locale=resolve_locale(account.locale),
        ip=ip,
        given_at=moment,
        keep_until=until,
    )
    session.add(row)
    await session.flush()
    await _note(session, account, "consent.given", row, ip, user_agent)
    return row


async def _close(session: AsyncSession, candidate_id: UUID, now: datetime) -> None:
    await session.execute(
        update(FutureJobConsent)
        .where(
            FutureJobConsent.candidate_id == candidate_id, FutureJobConsent.withdrawn_at.is_(None)
        )
        .values(withdrawn_at=now)
    )


async def take_back(
    session: AsyncSession,
    account: CandidateAccount,
    *,
    ip: str | None = None,
    user_agent: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Takes the consent back; whether there was one. Invitations not answered yet are closed."""
    moment = now or datetime.now(UTC)
    row = await session.scalar(
        select(FutureJobConsent)
        .where(
            FutureJobConsent.candidate_id == account.candidate_id,
            FutureJobConsent.withdrawn_at.is_(None),
        )
        .with_for_update()
    )
    if row is None:
        return False
    row.withdrawn_at = moment
    await session.execute(
        update(PastCandidateContact)
        .where(
            PastCandidateContact.candidate_id == account.candidate_id,
            PastCandidateContact.status == "waiting",
        )
        .values(status="declined", answered_at=moment)
    )
    await session.flush()
    await _note(session, account, "consent.withdrawn", row, ip, user_agent)
    return True


__all__ = [
    "CONSENT_KIND",
    "NOTICE_VERSION",
    "agree",
    "eligible",
    "standing",
    "take_back",
    "wording",
]
