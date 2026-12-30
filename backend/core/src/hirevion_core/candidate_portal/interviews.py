"""The candidate's interviews as the portal shows them (master plan §6.3 "Interview status and
window"): every interview they were invited to, with its window and whether it can be taken
now. Times are UTC with the interview's time zone; the page formats them for its language."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.branding import brand
from hirevion_core.candidate_access.service import AVAILABLE
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_languages import language_of
from hirevion_core.interview_session.attempts import window_end
from hirevion_core.interviews.browser import allowed, browser_page
from hirevion_core.interviews.calendar import CalendarLinks, add_links, for_candidate
from hirevion_core.interviews.invitations import recorded
from hirevion_core.interviews.lifecycle import reference
from hirevion_core.models import BookingPage, CandidateAccount, Interview, Job


@dataclass(frozen=True, slots=True)
class PortalBooking:
    """How the candidate's own choice of time stands (ADR-0122)."""

    booked: bool
    change_until: datetime | None
    no_time_at: datetime | None


@dataclass(frozen=True, slots=True)
class PortalInterview:
    id: UUID
    reference: str
    job_title: str
    status: str
    starts_at: datetime
    expires_at: datetime
    timezone: str
    duration_minutes: int
    can_take: bool
    third_eye: str
    recorded: str
    language: str
    browser_link: str | None = None
    """Where it can be taken in a browser, if it may be (ADR-0164)."""
    booking: PortalBooking | None = None
    calendar: CalendarLinks | None = None
    """Only for one still to come, whose time is known."""


STILL_TO_TAKE = ("invited", "in_progress", "interrupted")


async def portal_interviews(
    session: AsyncSession, account: CandidateAccount, now: datetime, settings: IdentitySettings
) -> list[PortalInterview]:
    """Those still to take first, then soonest window first. Interviews not yet sent to the
    candidate aren't theirs to see."""
    company = (await brand(session, account.organization_id)).name
    portal = settings.candidate_origin.rstrip("/")

    def booking(interview: Interview, change_minutes: int | None) -> PortalBooking | None:
        if change_minutes is None or interview.status != "invited":
            return None
        booked = interview.booked_at is not None
        until = interview.starts_at - timedelta(minutes=change_minutes)
        return PortalBooking(booked, until if booked else None, interview.no_time_at)

    def calendar(interview: Interview, job: Job) -> CalendarLinks | None:
        if interview.status != "invited" or interview.awaits_time:
            return None
        return add_links(for_candidate(interview, company=company, job=job.title, portal=portal))

    rows = await session.execute(
        select(Interview, Job, BookingPage.change_minutes)
        .join(Job, Job.id == Interview.job_id)
        .outerjoin(BookingPage, BookingPage.id == Interview.booking_page_id)
        .where(Interview.candidate_id == account.candidate_id, Interview.status != "scheduled")
        .order_by(Interview.status.in_(STILL_TO_TAKE).desc(), Interview.starts_at, Interview.id)
    )
    return [
        PortalInterview(
            id=interview.id,
            reference=reference(interview.number),
            job_title=job.title,
            status=interview.status,
            starts_at=interview.starts_at,
            expires_at=interview.expires_at,
            timezone=interview.timezone,
            duration_minutes=interview.duration_minutes,
            can_take=job.status == "open"
            and interview.status in AVAILABLE
            and not interview.awaits_time
            and interview.starts_at <= now < window_end(interview),
            third_eye=str(interview.policy.get("third_eye", "optional")),
            recorded=recorded(interview.policy),
            language=language_of(interview.locale),
            browser_link=browser_page(settings)
            if allowed(interview.policy) and interview.status in STILL_TO_TAKE
            else None,
            booking=booking(interview, change_minutes),
            calendar=calendar(interview, job),
        )
        for interview, job, change_minutes in rows.all()
    ]
