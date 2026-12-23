"""Times a recruiter offers for candidates to choose from (Q109; ADR-0122).

A page belongs to one job and holds the times, made one by one or from a pattern (these days,
from this hour to that, in this time zone). A candidate who is invited with it has an interview
like any other, except that its window is at first the time left to choose: it can't be started
yet, it is reminded and it expires as any window does. Choosing a time makes that time the
window, and from then on every rule about windows applies as it always has.

What the candidate does with a page is in `candidate_portal.booking`.
"""

from __future__ import annotations

import zoneinfo
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.access.scope import ResourceScope, job_scope_clause
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interviews import invitations
from hirevion_core.models import (
    Booking,
    BookingPage,
    BookingSlot,
    Candidate,
    Interview,
    Job,
)

MAX_TIMES = 500
MAX_AHEAD = timedelta(days=120)
SLOT_MINUTES = (15, 1440)
PER_TIME = (1, 200)
LEAD_MINUTES = (0, 14 * 24 * 60)
TO_CHOOSE = ("scheduled", "invited")
"""Statuses of an interview whose candidate may still have to choose."""


@dataclass(frozen=True, slots=True)
class Pattern:
    """The same hours on the same days of the week, by the clock of the page's time zone."""

    weekdays: Sequence[int]
    """0 is Monday."""
    first_day: date
    last_day: date
    opens: time
    closes: time
    gap_minutes: int = 0


@dataclass(frozen=True, slots=True)
class Offer:
    timezone: str
    slot_minutes: int
    per_time: int = 1
    notice_minutes: int = 120
    change_minutes: int = 120
    book_by: datetime | None = None
    pattern: Pattern | None = None
    times: Sequence[datetime] = ()
    """Single times, besides the pattern's."""
    leave_out: Sequence[datetime] = ()
    """Times of the pattern that aren't offered."""


@dataclass(frozen=True, slots=True)
class Taken:
    interview_id: UUID
    candidate_id: UUID
    name: str


@dataclass(slots=True)
class OfferedTime:
    id: UUID
    starts_at: datetime
    ends_at: datetime
    people: list[Taken] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PageView:
    page: BookingPage
    times: list[OfferedTime]
    choosing: int
    """How many still have to choose."""
    no_time: int
    """How many of them said that none of the times suits them."""


def _now() -> datetime:
    return datetime.now(UTC)


def _zone(name: str) -> zoneinfo.ZoneInfo:
    if name not in zoneinfo.available_timezones():
        raise Invalid("invalid-timezone", "Unknown time zone", field="timezone")
    return zoneinfo.ZoneInfo(name)


def _between(value: int, allowed: tuple[int, int], field_name: str) -> None:
    low, high = allowed
    if not low <= value <= high:
        raise Invalid(f"invalid-{field_name}", f"Use {low} to {high}", field=field_name)


def _moment(wall: datetime, zone: zoneinfo.ZoneInfo) -> datetime | None:
    """The moment a clock on the wall there shows `wall`; none on the day it jumps over it. The
    hour a clock shows twice is the first of the two."""
    moment = wall.replace(tzinfo=zone).astimezone(UTC)
    return moment if moment.astimezone(zone).replace(tzinfo=None) == wall else None


def _pattern_times(pattern: Pattern, zone: zoneinfo.ZoneInfo, length: timedelta) -> list[datetime]:
    if not pattern.weekdays or any(not 0 <= day <= 6 for day in pattern.weekdays):
        raise Invalid("invalid-weekdays", "Choose at least one day of the week", field="weekdays")
    if pattern.last_day < pattern.first_day:
        raise Invalid("invalid-days", "The last day must not be before the first", field="last_day")
    if pattern.last_day - pattern.first_day > MAX_AHEAD:
        raise Invalid("too-far-ahead", "Offer times for 120 days at most", field="last_day")
    if pattern.closes <= pattern.opens:
        raise Invalid("invalid-hours", "The day must end after it begins", field="closes")
    _between(pattern.gap_minutes, (0, 1440), "gap_minutes")
    times: list[datetime] = []
    step = length + timedelta(minutes=pattern.gap_minutes)
    day = pattern.first_day
    while day <= pattern.last_day:
        if day.weekday() in pattern.weekdays:
            wall, end = datetime.combine(day, pattern.opens), datetime.combine(day, pattern.closes)
            while wall + length <= end:
                moment = _moment(wall, zone)
                # Where an hour is skipped, the time after it could begin before the last ends.
                if moment is not None and (not times or moment >= times[-1] + length):
                    times.append(moment)
                wall += step
        day += timedelta(days=1)
    return times


def offered_times(offer: Offer, now: datetime) -> list[datetime]:
    """The times `offer` comes to, soonest first, without those that nobody could take any
    more. The hours are read by the time zone's own clock, so 10:00 stays 10:00 when the clocks
    change in between."""
    zone = _zone(offer.timezone)
    _between(offer.slot_minutes, SLOT_MINUTES, "slot_minutes")
    length = timedelta(minutes=offer.slot_minutes)
    if any(moment.tzinfo is None for moment in (*offer.times, *offer.leave_out)):
        raise Invalid("invalid-time", "Give each time with its time zone", field="times")
    out = {moment.astimezone(UTC) for moment in offer.leave_out}
    found = {moment.astimezone(UTC) for moment in offer.times}
    if offer.pattern is not None:
        found |= {one for one in _pattern_times(offer.pattern, zone, length) if one not in out}
    first = now + timedelta(minutes=offer.notice_minutes)
    times = sorted(one.replace(second=0, microsecond=0) for one in found)
    times = [one for one in dict.fromkeys(times) if one > first]
    if len(times) > MAX_TIMES:
        raise Invalid("too-many-times", f"Offer {MAX_TIMES} times at most", field="times")
    if times and times[-1] > now + MAX_AHEAD:
        raise Invalid("too-far-ahead", "Offer times for 120 days at most", field="times")
    return times


def _closes(
    last_start: datetime | None, notice_minutes: int, book_by: datetime | None
) -> datetime | None:
    if last_start is None:
        return None
    end = last_start - timedelta(minutes=notice_minutes)
    return min(end, book_by) if book_by is not None else end


async def closes_at(session: AsyncSession, page: BookingPage) -> datetime | None:
    """Until when somebody could still choose one of its times; none when there are none."""
    last = await session.scalar(
        select(func.max(BookingSlot.starts_at)).where(BookingSlot.page_id == page.id)
    )
    return _closes(last, page.notice_minutes, page.book_by)


async def create_page(
    session: AsyncSession, actor: Actor, job: Job, offer: Offer, *, now: datetime | None = None
) -> BookingPage:
    moment = now or _now()
    _between(offer.per_time, PER_TIME, "per_time")
    _between(offer.notice_minutes, LEAD_MINUTES, "notice_minutes")
    _between(offer.change_minutes, LEAD_MINUTES, "change_minutes")
    times = offered_times(offer, moment)
    if not times:
        raise Invalid("no-times", "Offer at least one time that can still be taken", field="times")
    if offer.book_by is not None and offer.book_by <= moment:
        raise Invalid("book-by-past", "Let them choose until a later day", field="book_by")
    page = BookingPage(
        organization_id=job.organization_id,
        job_id=job.id,
        created_by=actor.user_id,
        timezone=offer.timezone,
        slot_minutes=offer.slot_minutes,
        per_time=offer.per_time,
        notice_minutes=offer.notice_minutes,
        change_minutes=offer.change_minutes,
        book_by=offer.book_by,
    )
    session.add(page)
    await session.flush()
    _add(session, page, times)
    await session.flush()
    await record(
        session,
        actor,
        "booking.page.created",
        "booking_page",
        page.id,
        details={"job_id": str(job.id), "times": len(times), "per_time": offer.per_time},
    )
    return page


def _add(session: AsyncSession, page: BookingPage, times: Sequence[datetime]) -> None:
    length = timedelta(minutes=page.slot_minutes)
    session.add_all(
        BookingSlot(
            organization_id=page.organization_id,
            page_id=page.id,
            starts_at=one,
            ends_at=one + length,
        )
        for one in times
    )


async def get_page(
    session: AsyncSession, page_id: UUID, scope: ResourceScope, *, lock: bool = False
) -> BookingPage:
    """The page, when its job is one the reader reaches."""
    statement = (
        select(BookingPage)
        .join(Job, Job.id == BookingPage.job_id)
        .where(BookingPage.id == page_id, job_scope_clause(scope))
    )
    if lock:
        statement = statement.with_for_update(of=BookingPage)
    page = await session.scalar(statement)
    if page is None:
        raise NotFound("booking-page-not-found", "No such times")
    return page


async def view_pages(session: AsyncSession, pages: Sequence[BookingPage]) -> list[PageView]:
    """Each page with its times and who took them, in three queries for all of them."""
    ids = [page.id for page in pages]
    if not ids:
        return []
    times: dict[UUID, list[OfferedTime]] = {id_: [] for id_ in ids}
    by_slot: dict[UUID, OfferedTime] = {}
    slots = await session.scalars(
        select(BookingSlot).where(BookingSlot.page_id.in_(ids)).order_by(BookingSlot.starts_at)
    )
    for slot in slots:
        by_slot[slot.id] = OfferedTime(slot.id, slot.starts_at, slot.ends_at)
        times[slot.page_id].append(by_slot[slot.id])
    people = await session.execute(
        select(Booking.slot_id, Interview.id, Candidate.id, Candidate.name)
        .join(BookingSlot, BookingSlot.id == Booking.slot_id)
        .join(Interview, Interview.id == Booking.interview_id)
        .join(Candidate, Candidate.id == Interview.candidate_id)
        .where(BookingSlot.page_id.in_(ids))
        .order_by(Booking.seat)
    )
    for slot_id, interview_id, candidate_id, name in people:
        by_slot[slot_id].people.append(Taken(interview_id, candidate_id, name))
    waiting = await session.execute(
        select(
            Interview.booking_page_id,
            func.count(),
            func.count().filter(Interview.no_time_at.is_not(None)),
        )
        .where(
            Interview.booking_page_id.in_(ids),
            Interview.booked_at.is_(None),
            Interview.status.in_(TO_CHOOSE),
        )
        .group_by(Interview.booking_page_id)
    )
    counts = {page_id: (choosing, none) for page_id, choosing, none in waiting}
    return [PageView(page, times[page.id], *counts.get(page.id, (0, 0))) for page in pages]


async def job_pages(session: AsyncSession, job_id: UUID, scope: ResourceScope) -> list[PageView]:
    """The job's pages, newest first."""
    pages = await session.scalars(
        select(BookingPage)
        .join(Job, Job.id == BookingPage.job_id)
        .where(BookingPage.job_id == job_id, job_scope_clause(scope))
        .order_by(BookingPage.created_at.desc(), BookingPage.id.desc())
        .limit(20)
    )
    return await view_pages(session, pages.all())


async def choosing(session: AsyncSession, page: BookingPage) -> list[Interview]:
    """The interviews whose candidate still has to choose from `page`, held until the end of the
    transaction."""
    rows = await session.scalars(
        select(Interview)
        .where(
            Interview.booking_page_id == page.id,
            Interview.booked_at.is_(None),
            Interview.status.in_(TO_CHOOSE),
        )
        .order_by(Interview.id)
        .with_for_update()
    )
    return list(rows.all())


async def _refit(session: AsyncSession, page: BookingPage, now: datetime) -> None:
    """Those who still have to choose have until the page's end. A page with nothing left to
    choose keeps the end it had, so that taking away its last time doesn't expire them while the
    recruiter is about to add others."""
    end = await closes_at(session, page)
    if end is None or end <= now:
        return
    for interview in await choosing(session, page):
        interview.expires_at = end
        interview.expiry_reminder_sent_at = None
    await session.flush()


async def add_times(
    session: AsyncSession,
    actor: Actor,
    page: BookingPage,
    offer: Offer,
    *,
    settings: IdentitySettings,
    now: datetime,
) -> int:
    """Adds the times of `offer` that the page doesn't have yet, and opens it if it was closed.
    Those who had said that no time suited them are told that there are new ones; how many that
    were is returned."""
    have = set(
        await session.scalars(select(BookingSlot.starts_at).where(BookingSlot.page_id == page.id))
    )
    new = [one for one in offered_times(offer, now) if one not in have]
    if not new:
        raise Invalid("no-times", "Add at least one time that isn't there yet", field="times")
    if len(have) + len(new) > MAX_TIMES:
        raise Invalid("too-many-times", f"Offer {MAX_TIMES} times at most", field="times")
    if page.book_by is not None and page.book_by <= now:
        page.book_by = None
    _add(session, page, new)
    page.closed_at = None
    await session.flush()
    await _refit(session, page, now)
    told = [one for one in await choosing(session, page) if one.no_time_at is not None]
    for interview in told:
        interview.no_time_at = interview.no_time_note = None
        if interview.status == "invited":
            await invitations.send(
                session,
                interview,
                "reminder",
                settings=settings,
                now=now,
                sent_by=actor.user_id,
                reminder="new_times",
            )
    await session.flush()
    await record(
        session,
        actor,
        "booking.times.added",
        "booking_page",
        page.id,
        details={"times": len(new), "told": len(told)},
    )
    return len(told)


async def remove_time(
    session: AsyncSession, actor: Actor, page: BookingPage, slot_id: UUID, *, now: datetime
) -> None:
    """Takes a time away that nobody has taken. Someone taking it at this moment either has it
    first, and it stays, or finds it gone."""
    # Interviews before the time, as someone choosing holds them, so neither waits for the other.
    await choosing(session, page)
    slot = await session.get(BookingSlot, slot_id, with_for_update=True)
    if slot is None or slot.page_id != page.id:
        raise NotFound("time-gone", "This time isn't offered any more")
    if await session.scalar(select(Booking.seat).where(Booking.slot_id == slot_id).limit(1)):
        raise Conflict("time-in-use", "Somebody has taken this time: move their interview first")
    starts_at = slot.starts_at
    await session.delete(slot)
    await session.flush()
    await _refit(session, page, now)
    await record(
        session,
        actor,
        "booking.time.removed",
        "booking_page",
        page.id,
        details={"starts_at": starts_at.isoformat()},
    )


async def set_open(
    session: AsyncSession, actor: Actor, page: BookingPage, is_open: bool, *, now: datetime
) -> None:
    """Closes a page, so nobody chooses from it any more, or opens it again. Times that are taken
    stay as they are."""
    if (page.closed_at is None) == is_open:
        return
    page.closed_at = None if is_open else now
    await session.flush()
    await record(
        session,
        actor,
        "booking.page.opened" if is_open else "booking.page.closed",
        "booking_page",
        page.id,
    )


async def release(session: AsyncSession, interview: Interview, *, keep_page: bool = False) -> None:
    """Gives up the time an interview has, when it is cancelled or gets another window from the
    recruiter. `keep_page` leaves its history saying where the time came from."""
    row = await session.get(Booking, interview.id)
    if row is not None:
        await session.delete(row)
    if not keep_page:
        interview.booking_page_id = None
        interview.booked_at = None
    interview.no_time_at = interview.no_time_note = None
    await session.flush()


__all__ = [
    "MAX_TIMES",
    "Offer",
    "OfferedTime",
    "PageView",
    "Pattern",
    "Taken",
    "add_times",
    "choosing",
    "closes_at",
    "create_page",
    "get_page",
    "job_pages",
    "offered_times",
    "release",
    "remove_time",
    "set_open",
    "view_pages",
]
