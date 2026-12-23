"""Bodies for the times candidates choose from (Q109; ADR-0122)."""

from __future__ import annotations

import datetime as dt
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from hirevion_core.interviews.booking import MAX_TIMES, Offer, PageView, Pattern
from hirevion_core.interviews.calendar import CalendarLinks

LEAD_MAX = 14 * 24 * 60
BookingChange = Literal["booked", "moved", "cancelled"]


class CalendarLinksBody(BaseModel):
    """Pages that open with the interview filled in, for their reader to save."""

    google: str
    outlook: str

    @classmethod
    def of(cls, links: CalendarLinks) -> CalendarLinksBody:
        return cls(google=links.google, outlook=links.outlook)


class BookingPattern(BaseModel):
    """The same hours on the same days of the week, by the clock of the offer's time zone: 10:00
    stays 10:00 when the clocks change."""

    model_config = ConfigDict(extra="forbid")

    weekdays: list[int] = Field(min_length=1, max_length=7, description="0 is Monday.")
    first_day: dt.date
    last_day: dt.date
    opens: dt.time
    closes: dt.time
    gap_minutes: int = Field(0, ge=0, le=1440, description="Between one time and the next.")


class BookingTimes(BaseModel):
    """Times to offer: a pattern, single ones, or both."""

    model_config = ConfigDict(extra="forbid")

    pattern: BookingPattern | None = None
    times: list[AwareDatetime] = Field(default_factory=list, max_length=MAX_TIMES)
    leave_out: list[AwareDatetime] = Field(
        default_factory=list, max_length=MAX_TIMES, description="Times of the pattern to skip."
    )


class BookingOffer(BookingTimes):
    timezone: str = Field(max_length=64, description="The time zone the pattern's hours are in.")
    slot_minutes: int = Field(ge=15, le=1440, description="How long each time is.")
    per_time: int = Field(1, ge=1, le=200, description="How many people may take the same time.")
    notice_minutes: int = Field(
        120, ge=0, le=LEAD_MAX, description="A time can be taken until this long before it starts."
    )
    change_minutes: int = Field(
        120,
        ge=0,
        le=LEAD_MAX,
        description="A taken time can be moved or given up until this long before it starts.",
    )
    book_by: AwareDatetime | None = Field(
        None, description="After it nobody can choose any more; null: until the last time."
    )

    def offer(self) -> Offer:
        return as_offer(
            self,
            timezone=self.timezone,
            slot_minutes=self.slot_minutes,
            per_time=self.per_time,
            notice_minutes=self.notice_minutes,
            change_minutes=self.change_minutes,
            book_by=self.book_by,
        )


def as_offer(
    body: BookingTimes,
    *,
    timezone: str,
    slot_minutes: int,
    per_time: int,
    notice_minutes: int,
    change_minutes: int,
    book_by: dt.datetime | None,
) -> Offer:
    pattern = body.pattern
    return Offer(
        timezone=timezone,
        slot_minutes=slot_minutes,
        per_time=per_time,
        notice_minutes=notice_minutes,
        change_minutes=change_minutes,
        book_by=book_by,
        pattern=Pattern(
            weekdays=tuple(pattern.weekdays),
            first_day=pattern.first_day,
            last_day=pattern.last_day,
            opens=pattern.opens,
            closes=pattern.closes,
            gap_minutes=pattern.gap_minutes,
        )
        if pattern is not None
        else None,
        times=tuple(body.times),
        leave_out=tuple(body.leave_out),
    )


class BookingPreview(BaseModel):
    times: list[dt.datetime]
    """When each one starts, soonest first, without those nobody could take any more."""


class TakenBy(BaseModel):
    interview_id: UUID
    name: str


class OfferedTimeItem(BaseModel):
    id: UUID
    starts_at: dt.datetime
    ends_at: dt.datetime
    people: list[TakenBy]


class BookingPageResponse(BaseModel):
    id: UUID
    job_id: UUID
    timezone: str
    slot_minutes: int
    per_time: int
    notice_minutes: int
    change_minutes: int
    book_by: dt.datetime | None
    is_open: bool
    created_at: dt.datetime
    times: list[OfferedTimeItem]
    free: int
    """The places that can still be taken."""
    choosing: int
    """How many candidates still have to choose."""
    no_time: int
    """How many of them said that none of the times suits them."""

    @classmethod
    def of(cls, view: PageView, now: dt.datetime) -> BookingPageResponse:
        page = view.page
        first = now + dt.timedelta(minutes=page.notice_minutes)
        is_open = page.closed_at is None and (page.book_by is None or now < page.book_by)
        return cls(
            id=page.id,
            job_id=page.job_id,
            timezone=page.timezone,
            slot_minutes=page.slot_minutes,
            per_time=page.per_time,
            notice_minutes=page.notice_minutes,
            change_minutes=page.change_minutes,
            book_by=page.book_by,
            is_open=is_open,
            created_at=page.created_at,
            times=[
                OfferedTimeItem(
                    id=one.id,
                    starts_at=one.starts_at,
                    ends_at=one.ends_at,
                    people=[TakenBy(interview_id=p.interview_id, name=p.name) for p in one.people],
                )
                for one in view.times
            ],
            free=sum(
                page.per_time - len(one.people)
                for one in view.times
                if is_open and one.starts_at >= first
            ),
            choosing=view.choosing,
            no_time=view.no_time,
        )


class BookingPageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_open: bool


class BookingState(BaseModel):
    """How a candidate's own choice of time stands."""

    page_id: UUID
    booked: bool
    """False: they still have to choose, until the interview's `expires_at`."""
    no_time_at: dt.datetime | None
    """When they said that none of the times suits them."""
    no_time_note: str | None


class PortalBookingState(BaseModel):
    """How the candidate's own choice of time stands."""

    booked: bool
    change_until: dt.datetime | None = Field(
        description="Until when their time can be moved or given up; null before they have one."
    )
    no_time_at: dt.datetime | None = Field(
        description="When they said that none of the times suits them."
    )


class FreeTimeItem(BaseModel):
    id: UUID
    starts_at: dt.datetime
    ends_at: dt.datetime


class PortalTimes(BaseModel):
    """The times a candidate can choose from for one interview."""

    now: dt.datetime = Field(description="The server's clock.")
    interview_id: UUID
    job_title: str
    duration_minutes: int
    timezone: str = Field(description="Where the company thinks they are, or they said they are.")
    free: list[FreeTimeItem]
    booked: FreeTimeItem | None
    can_change: bool
    change_until: dt.datetime | None
    choose_until: dt.datetime | None = Field(description="Null: no time can be chosen any more.")
    no_time_at: dt.datetime | None
    no_time_note: str | None
    calendar: CalendarLinksBody | None = Field(
        description="Links that add their time to their calendar, once they have one."
    )


class PortalTimeChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    time_id: UUID
    timezone: str | None = Field(
        None, max_length=64, description="Where the candidate is, for the times in their emails."
    )


class PortalNoTime(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field("", max_length=500, description="When they could, in their own words.")
