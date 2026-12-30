"""Times for candidates to choose from (Q109; ADR-0122): what an offer comes to, a job's offers,
adding and removing times, closing one; and an interview as a calendar file (Q40)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.interviews.booking_schemas import (
    BookingOffer,
    BookingPageResponse,
    BookingPageUpdate,
    BookingPreview,
    BookingTimes,
    as_offer,
)
from hirevion_api.problems import ProblemError
from hirevion_api.routing import api_router
from hirevion_core.access.scope import resource_scope
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interviews import assignment, booking
from hirevion_core.interviews.calendar import CalendarEvent, calendar_file, for_recruiter
from hirevion_core.interviews.lifecycle import reference
from hirevion_core.jobs import jobs
from hirevion_core.models import BookingPage, Candidate, Job

router = api_router(tags=["interviews"])

Views = Annotated[Principal, requires("interviews.view")]
Manages = Annotated[Principal, requires("interviews.manage")]


async def _view(session: AsyncSession, page: BookingPage, now: datetime) -> BookingPageResponse:
    await session.flush()
    [view] = await booking.view_pages(session, [page])
    return BookingPageResponse.of(view, now)


@router.post("/booking-pages/preview")
async def preview_booking_times(
    body: BookingOffer, request: Request, principal: Manages
) -> BookingPreview:
    """What an offer comes to, before anyone is asked to choose from it. Nothing is stored."""
    return BookingPreview(times=booking.offered_times(body.offer(), datetime.now(UTC)))


@router.get("/jobs/{job_id}/booking-pages")
async def list_booking_pages(
    job_id: UUID, request: Request, principal: Manages
) -> list[BookingPageResponse]:
    """The times offered for the job's interviews, newest first, with who took which."""
    now = datetime.now(UTC)
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        await jobs.get_job(session, job_id, scope)  # another recruiter's job isn't there: 404
        views = await booking.job_pages(session, job_id, scope)
        return [BookingPageResponse.of(view, now) for view in views]


@router.post("/booking-pages/{page_id}/times")
async def add_booking_times(
    page_id: UUID, body: BookingTimes, request: Request, principal: Manages
) -> BookingPageResponse:
    """Offers more times. Candidates who had said that none suited them are told."""
    now = datetime.now(UTC)
    settings: IdentitySettings = request.app.state.identity
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        page = await booking.get_page(session, page_id, scope, lock=True)
        offer = as_offer(
            body,
            timezone=page.timezone,
            slot_minutes=page.slot_minutes,
            per_time=page.per_time,
            notice_minutes=page.notice_minutes,
            change_minutes=page.change_minutes,
            book_by=page.book_by,
        )
        await booking.add_times(
            session, principal.actor(request), page, offer, settings=settings, now=now
        )
        return await _view(session, page, now)


@router.delete("/booking-pages/{page_id}/times/{time_id}")
async def remove_booking_time(
    page_id: UUID, time_id: UUID, request: Request, principal: Manages
) -> BookingPageResponse:
    """Takes back a time that nobody has taken (409 when somebody has)."""
    now = datetime.now(UTC)
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        page = await booking.get_page(session, page_id, scope, lock=True)
        await booking.remove_time(session, principal.actor(request), page, time_id, now=now)
        return await _view(session, page, now)


@router.patch("/booking-pages/{page_id}")
async def update_booking_page(
    page_id: UUID, body: BookingPageUpdate, request: Request, principal: Manages
) -> BookingPageResponse:
    """Stops candidates from choosing, or lets them again. Times already taken stay."""
    now = datetime.now(UTC)
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        page = await booking.get_page(session, page_id, scope, lock=True)
        await booking.set_open(session, principal.actor(request), page, body.is_open, now=now)
        return await _view(session, page, now)


def calendar_response(event: CalendarEvent, organizer: str, name: str) -> Response:
    """The file a calendar program opens; never kept by a browser, because it may change."""
    return Response(
        calendar_file(event, "PUBLISH", now=datetime.now(UTC), organizer=organizer),
        media_type="text/calendar",
        headers={
            "content-disposition": f'attachment; filename="{name}.ics"',
            "cache-control": "no-store",
        },
    )


@router.get("/interviews/{interview_id}/calendar.ics", response_class=Response)
async def download_interview_calendar(
    interview_id: UUID, request: Request, principal: Views
) -> Response:
    """The interview as a calendar file (409 while the candidate still has to choose a time)."""
    settings: IdentitySettings = request.app.state.identity
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        interview = await assignment.get_interview(
            session, interview_id, scope, reviewer_only=principal.reviewer_only
        )
        if interview.awaits_time:
            raise ProblemError(409, "time-not-chosen", "The candidate hasn't chosen a time yet")
        candidate = await session.get_one(Candidate, interview.candidate_id)
        job = await session.get_one(Job, interview.job_id)
        event = for_recruiter(
            interview, candidate=candidate.name, job=job.title, link=recruiter_link(settings, job)
        )
        return calendar_response(
            event, request.app.state.mail.mail_from, reference(interview.number)
        )


def recruiter_link(settings: IdentitySettings, job: Job) -> str:
    return f"{settings.web_origin.rstrip('/')}/jobs/{job.id}?tab=interviews"
