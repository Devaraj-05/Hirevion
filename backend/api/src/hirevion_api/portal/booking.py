"""A candidate's own time for an interview (Q109; ADR-0122): `/api/v1/portal/interviews/*/times`,
and the interview as a calendar file (Q40). Everything needs their portal session and is about
their own interviews; someone else's isn't found."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.deps import client_ip, get_db
from hirevion_api.interviews.booking import calendar_response
from hirevion_api.interviews.booking_schemas import (
    CalendarLinksBody,
    FreeTimeItem,
    PortalNoTime,
    PortalTimeChoice,
    PortalTimes,
)
from hirevion_api.portal.deps import CurrentCandidate
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce
from hirevion_api.routing import api_router
from hirevion_core.branding import brand
from hirevion_core.candidate_portal import booking
from hirevion_core.candidate_portal.booking import FreeTime
from hirevion_core.candidate_portal.requests import own_interview
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interviews.calendar import CalendarEvent, add_links, for_candidate
from hirevion_core.interviews.lifecycle import By, reference
from hirevion_core.models import CandidateAccount, Interview, Job
from hirevion_core.ratelimit import RateRule

router = api_router(tags=["portal"])

# Each of these sends an email: a person changes their mind a few times, not hundreds.
CHOICES_BY_ACCOUNT = RateRule("portal-times-account", 30, 3600, fail_closed=True)


def _by(request: Request, account_id: UUID) -> By:
    return By("candidate", str(account_id), client_ip(request), request.headers.get("user-agent"))


def _time(found: FreeTime) -> FreeTimeItem:
    return FreeTimeItem(id=found.id, starts_at=found.starts_at, ends_at=found.ends_at)


async def _event(
    session: AsyncSession, interview: Interview, job_title: str, settings: IdentitySettings
) -> CalendarEvent:
    return for_candidate(
        interview,
        company=(await brand(session, interview.organization_id)).name,
        job=job_title,
        portal=settings.candidate_origin.rstrip("/"),
    )


async def _times(
    session: AsyncSession,
    account: CandidateAccount,
    interview_id: UUID,
    now: datetime,
    settings: IdentitySettings,
) -> PortalTimes:
    view = await booking.times(session, account, interview_id, now)
    links = None
    if view.booked is not None:
        links = add_links(await _event(session, view.interview, view.job_title, settings))
    return PortalTimes(
        now=now,
        interview_id=view.interview.id,
        job_title=view.job_title,
        duration_minutes=view.interview.duration_minutes,
        timezone=view.timezone,
        free=[_time(one) for one in view.free],
        booked=_time(view.booked) if view.booked is not None else None,
        can_change=view.can_change,
        change_until=view.change_until,
        choose_until=view.choose_until,
        no_time_at=view.interview.no_time_at,
        no_time_note=view.interview.no_time_note,
        calendar=CalendarLinksBody.of(links) if links is not None else None,
    )


@router.get("/portal/interviews/{interview_id}/times")
async def get_portal_times(
    interview_id: UUID, request: Request, context: CurrentCandidate
) -> PortalTimes:
    """The free times, the one the candidate has, and until when it can be changed."""
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        settings: IdentitySettings = request.app.state.identity
        return await _times(session, account, interview_id, datetime.now(UTC), settings)


@router.post("/portal/interviews/{interview_id}/times")
async def choose_portal_time(
    interview_id: UUID,
    body: PortalTimeChoice,
    request: Request,
    response: Response,
    context: CurrentCandidate,
) -> PortalTimes:
    """Takes a time, or moves to it from the one they had; a confirmation with a calendar file
    is emailed. Asking again for the same time changes nothing."""
    await enforce(request, response, CHOICES_BY_ACCOUNT, str(context.account_id))
    now = datetime.now(UTC)
    settings: IdentitySettings = request.app.state.identity
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await booking.book(
            session,
            account,
            interview_id,
            body.time_id,
            timezone=body.timezone,
            settings=settings,
            by=_by(request, account.id),
            now=now,
        )
        return await _times(session, account, interview_id, now, settings)


@router.delete("/portal/interviews/{interview_id}/times")
async def give_up_portal_time(
    interview_id: UUID, request: Request, response: Response, context: CurrentCandidate
) -> PortalTimes:
    """Gives the time back. The interview stays, waiting for another."""
    await enforce(request, response, CHOICES_BY_ACCOUNT, str(context.account_id))
    now = datetime.now(UTC)
    settings: IdentitySettings = request.app.state.identity
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await booking.give_up(
            session,
            account,
            interview_id,
            settings=settings,
            by=_by(request, account.id),
            now=now,
        )
        return await _times(session, account, interview_id, now, settings)


@router.post("/portal/interviews/{interview_id}/times/none")
async def say_no_time_suits(
    interview_id: UUID,
    body: PortalNoTime,
    request: Request,
    response: Response,
    context: CurrentCandidate,
) -> PortalTimes:
    """None of the times suits the candidate; the recruiter is told, and may add others."""
    await enforce(request, response, CHOICES_BY_ACCOUNT, str(context.account_id))
    now = datetime.now(UTC)
    settings: IdentitySettings = request.app.state.identity
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await booking.none_suits(
            session,
            account,
            interview_id,
            body.note,
            settings=settings,
            by=_by(request, account.id),
            now=now,
        )
        return await _times(session, account, interview_id, now, settings)


@router.get("/portal/interviews/{interview_id}/calendar.ics", response_class=Response)
async def download_portal_calendar(
    interview_id: UUID, request: Request, context: CurrentCandidate
) -> Response:
    """The interview as a calendar file (409 before a time is chosen, or once it is over)."""
    settings: IdentitySettings = request.app.state.identity
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        interview = await own_interview(session, account, interview_id)
        if interview.status != "invited" or interview.awaits_time:
            raise ProblemError(409, "time-not-chosen", "There is no time to put in a calendar")
        job = await session.get_one(Job, interview.job_id)
        event = await _event(session, interview, job.title, settings)
        return calendar_response(
            event, request.app.state.mail.mail_from, reference(interview.number)
        )
