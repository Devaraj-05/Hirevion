"""A candidate choosing the time of their interview (Q109; ADR-0122): the times that are free,
taking one, moving to another, giving it up, and saying that none of them suits.

Two people never get the same place. Everyone who wants a time waits for the row of that time, so
each sees what those before them took; and the place itself is unique in the database, which
refuses a second taker even if this code had a mistake.
"""

from __future__ import annotations

import zoneinfo
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.candidate_portal.requests import own_interview
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_session.live_help import helpers
from hirevion_core.interviews import invitations
from hirevion_core.interviews.booking import closes_at
from hirevion_core.interviews.lifecycle import By, record_event, reference
from hirevion_core.mail.sender import queue_mail
from hirevion_core.models import (
    Booking,
    BookingPage,
    BookingSlot,
    Candidate,
    CandidateAccount,
    Interview,
    Job,
)
from hirevion_core.notifications.events import no_time_suits
from hirevion_core.webhooks.events import announce_scheduled

NOTE_MAX = 500


@dataclass(frozen=True, slots=True)
class FreeTime:
    id: UUID
    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True, slots=True)
class CandidateTimes:
    interview: Interview
    job_title: str
    free: list[FreeTime]
    """The times that can be taken now, soonest first; the candidate's own isn't among them."""
    booked: FreeTime | None
    can_change: bool
    """Whether the time they have can still be moved or given up."""
    change_until: datetime | None
    choose_until: datetime | None
    """Until when a time can be chosen; none when no more can."""
    timezone: str


async def _page(session: AsyncSession, interview: Interview) -> BookingPage:
    if interview.booking_page_id is None or interview.status != "invited":
        raise Conflict("no-times-offered", "There is no time to choose for this interview")
    return await session.get_one(BookingPage, interview.booking_page_id)


async def _own_slot(session: AsyncSession, interview: Interview) -> BookingSlot | None:
    return await session.scalar(
        select(BookingSlot)
        .join(Booking, Booking.slot_id == BookingSlot.id)
        .where(Booking.interview_id == interview.id)
    )


def _change_until(page: BookingPage, slot: BookingSlot) -> datetime:
    return slot.starts_at - timedelta(minutes=page.change_minutes)


async def times(
    session: AsyncSession, account: CandidateAccount, interview_id: UUID, now: datetime
) -> CandidateTimes:
    interview = await own_interview(session, account, interview_id)
    page = await _page(session, interview)
    job = await session.get_one(Job, interview.job_id)
    own = await _own_slot(session, interview)
    until = await closes_at(session, page)
    free: list[FreeTime] = []
    if page.closed_at is None and until is not None and now < until:
        taken = (
            select(func.count()).where(Booking.slot_id == BookingSlot.id).correlate(BookingSlot)
        ).scalar_subquery()
        rows = await session.scalars(
            select(BookingSlot)
            .where(
                BookingSlot.page_id == page.id,
                BookingSlot.starts_at >= now + timedelta(minutes=page.notice_minutes),
                taken < page.per_time,
            )
            .order_by(BookingSlot.starts_at)
        )
        free = [
            FreeTime(one.id, one.starts_at, one.ends_at)
            for one in rows
            if own is None or one.id != own.id
        ]
    changes_end = _change_until(page, own) if own is not None else None
    return CandidateTimes(
        interview=interview,
        job_title=job.title,
        free=free,
        booked=FreeTime(own.id, own.starts_at, own.ends_at) if own is not None else None,
        can_change=changes_end is not None and now <= changes_end,
        change_until=changes_end,
        choose_until=until
        if page.closed_at is None and until is not None and now < until
        else None,
        timezone=interview.timezone,
    )


def _require_change(page: BookingPage, own: BookingSlot, now: datetime) -> None:
    if now > _change_until(page, own):
        raise Conflict(
            "too-late-to-change", "It's too late to change this time: write to the company"
        )


def _forget_reminders(interview: Interview) -> None:
    interview.start_reminder_sent_at = interview.expiry_reminder_sent_at = None


async def book(
    session: AsyncSession,
    account: CandidateAccount,
    interview_id: UUID,
    slot_id: UUID,
    *,
    timezone: str | None,
    settings: IdentitySettings,
    by: By,
    now: datetime,
) -> Interview:
    """Takes a time, or moves to it from the one they had, and confirms it by email. Asking twice
    for the time they have changes nothing. `timezone` is where the candidate is: their emails
    say the time as it is there."""
    if timezone is not None and timezone not in zoneinfo.available_timezones():
        raise Invalid("invalid-timezone", "Unknown time zone", field="timezone")
    interview = await own_interview(session, account, interview_id, lock=True)
    page = await _page(session, interview)
    own = await _own_slot(session, interview)
    if own is not None:
        if own.id == slot_id:
            return interview
        _require_change(page, own, now)
    if page.closed_at is not None or (page.book_by is not None and now >= page.book_by):
        raise Conflict("choosing-closed", "Times can't be chosen any more: write to the company")
    # Everyone who wants this time waits here for the one before them.
    slot = await session.get(BookingSlot, slot_id, with_for_update=True, populate_existing=True)
    if slot is None or slot.page_id != page.id:
        raise NotFound("time-gone", "This time isn't offered any more")
    if slot.starts_at < now + timedelta(minutes=page.notice_minutes):
        raise Conflict("time-passed", "It's too late to choose this time")
    taken = set(await session.scalars(select(Booking.seat).where(Booking.slot_id == slot.id)))
    seat = next((one for one in range(1, page.per_time + 1) if one not in taken), None)
    if seat is None:
        raise Conflict("time-taken", "Somebody has just taken this time: choose another")
    row = await session.get(Booking, interview.id)
    if row is None:
        session.add(
            Booking(
                organization_id=interview.organization_id,
                interview_id=interview.id,
                slot_id=slot.id,
                seat=seat,
            )
        )
    else:
        row.slot_id, row.seat, row.created_at = slot.id, seat, now
    interview.starts_at, interview.expires_at = slot.starts_at, slot.ends_at
    interview.booked_at = now
    interview.timezone = timezone or interview.timezone
    interview.no_time_at = interview.no_time_note = None
    interview.calendar_sequence += 1
    _forget_reminders(interview)
    await session.flush()
    await record_event(
        session,
        interview,
        "booking.made" if own is None else "booking.moved",
        by,
        from_status=interview.status,
        details={
            "starts_at": slot.starts_at.isoformat(),
            **({"previous": own.starts_at.isoformat()} if own is not None else {}),
        },
    )
    await announce_scheduled(session, interview)
    await invitations.send(
        session,
        interview,
        "booking",
        settings=settings,
        now=now,
        change="booked" if own is None else "moved",
    )
    return interview


async def give_up(
    session: AsyncSession,
    account: CandidateAccount,
    interview_id: UUID,
    *,
    settings: IdentitySettings,
    by: By,
    now: datetime,
) -> Interview:
    """Gives their time back for others to take. The interview stays, and waits for them to
    choose another."""
    interview = await own_interview(session, account, interview_id, lock=True)
    page = await _page(session, interview)
    own = await _own_slot(session, interview)
    if own is None:
        return interview
    _require_change(page, own, now)
    await session.delete(await session.get_one(Booking, interview.id))
    interview.calendar_sequence += 1
    # The email takes the event out of their calendar, so it is written while it still has a time.
    await invitations.send(
        session, interview, "booking", settings=settings, now=now, change="cancelled"
    )
    until = await closes_at(session, page)
    # With no time left to choose they have until the one they gave up, to say so.
    interview.starts_at, interview.expires_at = (
        now,
        until if until is not None and until > now else own.ends_at,
    )
    interview.booked_at = None
    _forget_reminders(interview)
    await session.flush()
    await record_event(
        session,
        interview,
        "booking.cancelled",
        by,
        from_status=interview.status,
        details={"previous": own.starts_at.isoformat()},
    )
    return interview


async def none_suits(
    session: AsyncSession,
    account: CandidateAccount,
    interview_id: UUID,
    note: str,
    *,
    settings: IdentitySettings,
    by: By,
    now: datetime,
) -> Interview:
    """The candidate can make none of the times. The recruiter is told by email, once until there
    are new ones, and sees it with the interview."""
    interview = await own_interview(session, account, interview_id, lock=True)
    await _page(session, interview)
    first = interview.no_time_at is None
    interview.no_time_at = now
    interview.no_time_note = note.strip()[:NOTE_MAX] or None
    await session.flush()
    await record_event(
        session,
        interview,
        "booking.none_suits",
        by,
        from_status=interview.status,
        reason=interview.no_time_note,
    )
    if first:
        await _tell_recruiter(session, interview, settings)
    return interview


async def _tell_recruiter(
    session: AsyncSession, interview: Interview, settings: IdentitySettings
) -> None:
    candidate = await session.get_one(Candidate, interview.candidate_id)
    job = await session.get_one(Job, interview.job_id)
    origin = settings.web_origin.rstrip("/")
    people = await helpers(session, interview)
    emailed = await no_time_suits(session, interview, [user.id for user in people])
    for user in people:
        if user.id not in emailed:
            continue
        await queue_mail(
            session,
            organization_id=interview.organization_id,
            template="no_time_suits",
            to=user.email,
            locale=user.locale,
            context={
                "name": candidate.name,
                "job": job.title,
                "interview": reference(interview.number),
                "note": interview.no_time_note or "",
                "link": f"{origin}/jobs/{job.id}?tab=interviews",
            },
        )


__all__ = ["CandidateTimes", "FreeTime", "book", "give_up", "none_suits", "times"]
