"""Candidates choosing their own time (Q109; ADR-0122), on a real database: nobody shares a place
however many ask at once, and what a choice does to the interview, its emails and its calendar."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import AccessError, Conflict, Invalid, NotFound
from hirevion_core.access.scope import ResourceScope
from hirevion_core.candidate_portal import booking as choices
from hirevion_core.db.session import Database
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7
from hirevion_core.interview_session.attempts import attempt_of
from hirevion_core.interviews import assignment, booking, scheduler
from hirevion_core.interviews.assignment import Assignment
from hirevion_core.interviews.booking import Offer
from hirevion_core.interviews.lifecycle import By
from hirevion_core.mail.sealing import opened_context
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.models import (
    Application,
    Booking,
    BookingPage,
    BookingSlot,
    Candidate,
    CandidateAccount,
    Interview,
    InterviewEvent,
)

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
SETTINGS = IdentitySettings(hibp_enabled=False)
NOW = datetime.now(UTC).replace(second=0, microsecond=0)
FIRST, SECOND, THIRD = (NOW + timedelta(days=2, hours=hour) for hour in (0, 1, 2))
EVERYWHERE = ResourceScope(uuid7(), organization_wide=True, team_ids=frozenset())
BY = By("candidate", "someone")


@dataclass(frozen=True)
class Offered:
    organization_id: UUID
    actor: Actor
    job_id: UUID
    page_id: UUID
    interviews: list[UUID]
    accounts: list[UUID]
    """Of the same candidates, in the same order."""

    async def slot(self, db: Database, starts_at: datetime) -> UUID:
        async with db.tenant(self.organization_id) as session:
            return (
                await session.scalars(
                    select(BookingSlot.id).where(
                        BookingSlot.page_id == self.page_id, BookingSlot.starts_at == starts_at
                    )
                )
            ).one()

    async def book(self, db: Database, who: int, slot_id: UUID, **extra: Any) -> None:
        async with db.tenant(self.organization_id) as session:
            await choices.book(
                session,
                await session.get_one(CandidateAccount, self.accounts[who]),
                self.interviews[who],
                slot_id,
                timezone=extra.get("timezone"),
                settings=SETTINGS,
                by=BY,
                now=extra.get("now", NOW),
            )

    async def interview(self, db: Database, who: int) -> Interview:
        async with db.tenant(self.organization_id) as session:
            return await session.get_one(Interview, self.interviews[who])

    async def times(self, db: Database, who: int) -> choices.CandidateTimes:
        async with db.tenant(self.organization_id) as session:
            account = await session.get_one(CandidateAccount, self.accounts[who])
            return await choices.times(session, account, self.interviews[who], NOW)


async def offered(
    app_db: Database,
    make_organization: MakeOrganization,
    make_hiring: Any,
    *,
    people: int = 1,
    times: tuple[datetime, ...] = (FIRST, SECOND, THIRD),
    **extra: Any,
) -> Offered:
    org = await make_organization("Acme")
    hiring = await make_hiring(org)
    actor = Actor(hiring.recruiter_id, org, frozenset(permissions_for(["recruiter"])))
    applications = [hiring.application_id]
    async with app_db.tenant(org) as session:
        for number in range(1, people):
            candidate = Candidate(
                id=uuid7(),
                organization_id=org,
                name=f"Person {number}",
                email=f"p{number}-{uuid7().hex[-10:]}@example.test",
            )
            session.add(candidate)
            await session.flush()
            application = Application(
                id=uuid7(),
                organization_id=org,
                candidate_id=candidate.id,
                job_id=hiring.job_id,
                stage="shortlisted",
            )
            session.add(application)
            applications.append(application.id)
        await session.flush()
        result = await assignment.assign(
            session,
            actor,
            Assignment(
                application_ids=applications,
                template_id=hiring.template_id,
                offer=Offer(timezone="Asia/Kolkata", slot_minutes=45, times=times, **extra),
            ),
            EVERYWHERE,
            settings=SETTINGS,
            now=NOW,
        )
        assert result.skipped == []
        accounts = {
            account.candidate_id: account.id for account in await session.scalars(
                select(CandidateAccount)
            )
        }  # fmt: skip
        page_id = result.created[0].booking_page_id
        assert page_id is not None
        return Offered(
            org,
            actor,
            hiring.job_id,
            page_id,
            [row.id for row in result.created],
            [accounts[row.candidate_id] for row in result.created],
        )


async def mails(admin_engine: AsyncEngine, organization_id: UUID) -> list[dict[str, Any]]:
    async with admin_engine.connect() as conn:
        payloads = (
            await conn.scalars(
                text(
                    "SELECT payload FROM outbox_events WHERE topic = 'mail' "
                    "AND organization_id = :org ORDER BY created_at, id"
                ),
                {"org": organization_id},
            )
        ).all()
    return [
        {**payload, "context": opened_context(load_mail_settings(), payload)}
        for payload in payloads
    ]


async def test_an_invited_candidate_has_until_the_last_time_to_choose(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring, notice_minutes=60)
    row = await page.interview(app_db, 0)
    assert row.status == "invited" and row.awaits_time
    assert (row.starts_at, row.expires_at) == (NOW, THIRD - timedelta(hours=1))
    # Nothing can be started before a time is chosen, though the window is open.
    assert attempt_of(row, None, jkt=None, now=NOW + timedelta(minutes=5)).state == "not_open"
    [mail] = await mails(admin_engine, page.organization_id)
    assert mail["context"]["when"] == "choose" and "calendar" not in mail
    view = await page.times(app_db, 0)
    assert [one.starts_at for one in view.free] == [FIRST, SECOND, THIRD]
    assert view.booked is None and view.choose_until == THIRD - timedelta(hours=1)


async def test_choosing_makes_the_time_the_window_and_confirms_it(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring)
    slot = await page.slot(app_db, SECOND)
    await page.book(app_db, 0, slot, timezone="America/New_York")
    row = await page.interview(app_db, 0)
    assert (row.starts_at, row.expires_at) == (SECOND, SECOND + timedelta(minutes=45))
    assert row.booked_at == NOW and row.timezone == "America/New_York"
    assert attempt_of(row, None, jkt=None, now=SECOND - timedelta(minutes=1)).state == "not_open"
    assert attempt_of(row, None, jkt=None, now=SECOND).state == "available"
    [_, mail] = await mails(admin_engine, page.organization_id)
    assert mail["template"] == "interview_booking" and mail["context"]["change"] == "booked"
    assert mail["context"]["window"].endswith(("EST", "EDT"))
    assert "METHOD:REQUEST" in mail["calendar"] and "SEQUENCE:1" in mail["calendar"]
    assert f"DTSTART:{SECOND:%Y%m%dT%H%M%SZ}" in mail["calendar"]
    # Asking again for the same time does nothing, and sends nothing.
    await page.book(app_db, 0, slot)
    assert len(await mails(admin_engine, page.organization_id)) == 2


async def test_moving_frees_the_old_time_and_giving_up_waits_for_another(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring, people=2)
    first, second = await page.slot(app_db, FIRST), await page.slot(app_db, SECOND)
    await page.book(app_db, 0, first)
    assert [one.starts_at for one in (await page.times(app_db, 1)).free] == [SECOND, THIRD]
    await page.book(app_db, 0, second)
    assert [one.starts_at for one in (await page.times(app_db, 1)).free] == [FIRST, THIRD]
    async with app_db.tenant(page.organization_id) as session:
        account = await session.get_one(CandidateAccount, page.accounts[0])
        await choices.give_up(
            session, account, page.interviews[0], settings=SETTINGS, by=BY, now=NOW
        )
    row = await page.interview(app_db, 0)
    assert row.status == "invited" and row.awaits_time and row.starts_at == NOW
    assert len((await page.times(app_db, 1)).free) == 3
    sent = [m for m in await mails(admin_engine, page.organization_id) if "calendar" in m]
    assert [m["context"]["change"] for m in sent] == ["booked", "moved", "cancelled"]
    # The calendar moves the one event it has, then takes it out.
    assert {f"UID:interview-{page.interviews[0]}@hirevion" in m["calendar"] for m in sent} == {True}
    assert [n for m in sent for n in (1, 2, 3) if f"SEQUENCE:{n}\r" in m["calendar"]] == [1, 2, 3]
    assert "METHOD:CANCEL" in sent[2]["calendar"]
    assert f"DTSTART:{SECOND:%Y%m%dT%H%M%SZ}" in sent[2]["calendar"]
    async with app_db.tenant(page.organization_id) as session:
        actions = (
            await session.scalars(
                select(InterviewEvent.action)
                .where(InterviewEvent.interview_id == page.interviews[0])
                .order_by(InterviewEvent.created_at, InterviewEvent.id)
            )
        ).all()
    assert [a for a in actions if a.startswith("booking")] == [
        "booking.made",
        "booking.moved",
        "booking.cancelled",
    ]


@pytest.mark.parametrize("places", [1, 3])
async def test_people_who_ask_at_the_same_moment_never_share_a_place(
    app_db: Database, make_organization, make_hiring, places: int
) -> None:
    page = await offered(app_db, make_organization, make_hiring, people=8, per_time=places)
    slot = await page.slot(app_db, FIRST)
    results = await asyncio.gather(
        *(page.book(app_db, who, slot) for who in range(8)), return_exceptions=True
    )
    refused = [one for one in results if one is not None]
    assert len(refused) == 8 - places
    assert {type(one) for one in refused} == {Conflict}
    assert {one.code for one in refused if isinstance(one, AccessError)} == {"time-taken"}
    async with app_db.tenant(page.organization_id) as session:
        seats = (await session.scalars(select(Booking.seat).order_by(Booking.seat))).all()
    assert seats == list(range(1, places + 1))


async def test_the_database_itself_refuses_a_place_twice(
    app_db: Database, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring, people=2)
    slot = await page.slot(app_db, FIRST)
    await page.book(app_db, 0, slot)
    with pytest.raises(IntegrityError):
        async with app_db.tenant(page.organization_id) as session:
            session.add(
                Booking(
                    organization_id=page.organization_id,
                    interview_id=page.interviews[1],
                    slot_id=slot,
                    seat=1,
                )
            )


async def test_two_people_swapping_times_at_once_both_get_an_answer(
    app_db: Database, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring, people=2)
    first, second = await page.slot(app_db, FIRST), await page.slot(app_db, SECOND)
    await page.book(app_db, 0, first)
    await page.book(app_db, 1, second)
    results = await asyncio.gather(
        page.book(app_db, 0, second), page.book(app_db, 1, first), return_exceptions=True
    )
    assert all(one is None or getattr(one, "code", "") == "time-taken" for one in results)
    async with app_db.tenant(page.organization_id) as session:
        held = (await session.scalars(select(Booking.slot_id))).all()
    assert len(held) == len(set(held)) == 2


async def test_limits_for_choosing_and_changing(
    app_db: Database, make_organization, make_hiring
) -> None:
    page = await offered(
        app_db, make_organization, make_hiring, people=2, notice_minutes=60, change_minutes=180
    )
    first, third = await page.slot(app_db, FIRST), await page.slot(app_db, THIRD)
    with pytest.raises(Conflict) as late:
        await page.book(app_db, 0, first, now=FIRST - timedelta(minutes=59))
    assert late.value.code == "time-passed"
    await page.book(app_db, 0, first)
    with pytest.raises(Conflict) as fixed:
        await page.book(app_db, 0, third, now=FIRST - timedelta(minutes=179))
    assert fixed.value.code == "too-late-to-change"
    await page.book(app_db, 0, third, now=FIRST - timedelta(minutes=181))
    # Somebody else's interview isn't theirs to choose for.
    async with app_db.tenant(page.organization_id) as session:
        account = await session.get_one(CandidateAccount, page.accounts[1])
        with pytest.raises(NotFound):
            await choices.times(session, account, page.interviews[0], NOW)


async def test_the_recruiter_is_told_that_no_time_suits_and_the_candidate_of_new_ones(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring, people=2)
    for _ in range(2):
        async with app_db.tenant(page.organization_id) as session:
            account = await session.get_one(CandidateAccount, page.accounts[0])
            await choices.none_suits(
                session,
                account,
                page.interviews[0],
                " Any evening ",
                settings=SETTINGS,
                by=BY,
                now=NOW,
            )
    told = [
        m for m in await mails(admin_engine, page.organization_id)
        if m["template"] == "no_time_suits"
    ]  # fmt: skip
    assert len(told) == 1 and told[0]["context"]["note"] == "Any evening"
    evening = NOW + timedelta(days=4)
    async with app_db.tenant(page.organization_id) as session:
        [view] = await booking.job_pages(session, page.job_id, EVERYWHERE)
        assert (view.choosing, view.no_time) == (2, 1)
        count = await booking.add_times(
            session,
            page.actor,
            view.page,
            Offer(timezone="Asia/Kolkata", slot_minutes=45, times=(evening, FIRST)),
            settings=SETTINGS,
            now=NOW,
        )
    assert count == 1
    row = await page.interview(app_db, 0)
    assert row.no_time_at is None and row.expires_at == evening - timedelta(hours=2)
    last = (await mails(admin_engine, page.organization_id))[-1]
    assert last["context"]["reminder"] == "new_times" and "calendar" not in last


async def test_the_recruiter_takes_back_free_times_only_and_can_close_the_page(
    app_db: Database, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring, people=2)
    first, second = await page.slot(app_db, FIRST), await page.slot(app_db, SECOND)
    third = await page.slot(app_db, THIRD)
    await page.book(app_db, 0, first)
    async with app_db.tenant(page.organization_id) as session:
        row = await booking.get_page(session, page.page_id, EVERYWHERE, lock=True)
        with pytest.raises(Conflict) as used:
            await booking.remove_time(session, page.actor, row, first, now=NOW)
        assert used.value.code == "time-in-use"
        await booking.remove_time(session, page.actor, row, third, now=NOW)
    # Whoever still has to choose now has until the last time that is left.
    assert (await page.interview(app_db, 1)).expires_at == SECOND - timedelta(hours=2)
    with pytest.raises(NotFound):
        await page.book(app_db, 1, third)
    async with app_db.tenant(page.organization_id) as session:
        row = await booking.get_page(session, page.page_id, EVERYWHERE, lock=True)
        await booking.set_open(session, page.actor, row, False, now=NOW)
    assert (await page.times(app_db, 1)).free == []
    with pytest.raises(Conflict) as closed:
        await page.book(app_db, 1, second)
    assert closed.value.code == "choosing-closed"


async def test_taking_and_removing_a_time_at_once_leaves_no_one_without_it(
    app_db: Database, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring)
    slot = await page.slot(app_db, FIRST)

    async def remove() -> None:
        async with app_db.tenant(page.organization_id) as session:
            row = await booking.get_page(session, page.page_id, EVERYWHERE, lock=True)
            await booking.remove_time(session, page.actor, row, slot, now=NOW)

    results = await asyncio.gather(page.book(app_db, 0, slot), remove(), return_exceptions=True)
    codes = [one.code for one in results if isinstance(one, AccessError)]
    assert codes in (["time-in-use"], ["time-gone"])
    async with app_db.tenant(page.organization_id) as session:
        there = await session.get(BookingSlot, slot)
        booked = await session.get(Booking, page.interviews[0])
    assert (there is None) == (booked is None)


async def test_a_recruiters_window_or_cancellation_gives_the_time_back(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring, people=3)
    first, second = await page.slot(app_db, FIRST), await page.slot(app_db, SECOND)
    await page.book(app_db, 0, first)
    await page.book(app_db, 1, second)
    async with app_db.tenant(page.organization_id) as session:
        moved = await session.get_one(Interview, page.interviews[0])
        window = (NOW + timedelta(days=5), NOW + timedelta(days=6))
        await assignment.reschedule(
            session, page.actor, moved, *window, reason=None, settings=SETTINGS, now=NOW
        )
        assert moved.booking_page_id is None and moved.booked_at is None
        off = await session.get_one(Interview, page.interviews[1])
        await assignment.cancel(
            session, page.actor, off, reason="Position filled", settings=SETTINGS, now=NOW
        )
    assert [one.starts_at for one in (await page.times(app_db, 2)).free] == [FIRST, SECOND, THIRD]
    sent = [m for m in await mails(admin_engine, page.organization_id) if "calendar" in m][-2:]
    assert "SEQUENCE:2\r" in sent[0]["calendar"] and "METHOD:REQUEST" in sent[0]["calendar"]
    assert "SEQUENCE:2\r" in sent[1]["calendar"] and "METHOD:CANCEL" in sent[1]["calendar"]
    assert sent[1]["context"]["when"] == "booked"


async def test_who_never_chooses_is_reminded_once_and_then_expires(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring)
    ends = (await page.interview(app_db, 0)).expires_at
    for _ in range(2):
        await scheduler.run_due(app_db, SETTINGS, now=ends - timedelta(hours=20))
    sent = await mails(admin_engine, page.organization_id)
    assert [m["template"] for m in sent] == ["interview_invitation", "interview_reminder"]
    assert sent[1]["context"]["when"] == "choose"
    await scheduler.run_due(app_db, SETTINGS, now=ends + timedelta(minutes=1))
    assert (await page.interview(app_db, 0)).status == "expired"


async def test_more_candidates_can_be_sent_to_times_that_are_offered_already(
    app_db: Database, make_organization, make_hiring
) -> None:
    page = await offered(app_db, make_organization, make_hiring, people=2, per_time=5)
    other = await make_hiring(page.organization_id)
    async with app_db.tenant(page.organization_id) as session:
        off = await session.get_one(Interview, page.interviews[1])
        await assignment.cancel(
            session, page.actor, off, reason="By mistake", settings=SETTINGS, now=NOW
        )
        again = await assignment.assign(
            session,
            page.actor,
            Assignment(
                application_ids=[off.application_id, other.application_id],
                booking_page_id=page.page_id,
            ),
            EVERYWHERE,
            settings=SETTINGS,
            now=NOW,
        )
    assert [row.booking_page_id for row in again.created] == [page.page_id]
    assert [item.code for item in again.skipped] == ["other-job"]


async def test_an_offer_without_anyone_to_choose_leaves_nothing_behind(
    app_db: Database, make_organization, make_hiring
) -> None:
    org = await make_organization("Acme")
    hiring = await make_hiring(org, candidate_email=None)
    actor = Actor(hiring.recruiter_id, org, frozenset(permissions_for(["recruiter"])))
    wanted = Assignment(
        application_ids=[hiring.application_id],
        template_id=hiring.template_id,
        offer=Offer(timezone="UTC", slot_minutes=45, times=(FIRST,)),
    )
    async with app_db.tenant(org) as session:
        result = await assignment.assign(
            session, actor, wanted, EVERYWHERE, settings=SETTINGS, now=NOW
        )
        assert [item.code for item in result.skipped] == ["no-email"]
    async with app_db.tenant(org) as session:
        assert (await session.scalars(select(BookingPage))).all() == []
        with pytest.raises(Invalid):
            await assignment.assign(
                session, actor, wanted, EVERYWHERE, settings=SETTINGS, now=THIRD
            )
