"""Notifications on a real database (Q115; ADR-0152): who is told, what repeats, what is no longer
shown, and which emails go out."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.session import Database
from hirevion_core.ids import uuid7
from hirevion_core.mail.settings import MailSettings
from hirevion_core.models import Notification, User, WebSession
from hirevion_core.notifications import events, preferences, service
from hirevion_core.notifications.preferences import Choice
from hirevion_core.notifications.service import About, notify
from hirevion_core.notifications.worker import NotificationWorker
from hirevion_core.webhooks.events import announce

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
NOON = datetime.now(UTC).replace(hour=6, minute=30, second=0, microsecond=0)  # 12:00 in India


async def shown_to(db: Database, org: UUID, user_id: UUID) -> list[service.Shown]:
    async with db.tenant(org) as session:
        who = await service.reader(session, user_id)
        return await service.described(session, await session.scalars(service.listed(who)))


async def choose(db: Database, org: UUID, user_id: UUID, **choices: Choice) -> None:
    async with db.tenant(org) as session:
        await preferences.save(
            session, org, user_id, choices=choices, timezone=None, quiet=None, daily_at=540
        )


async def emails(admin_engine: AsyncEngine, org: UUID) -> list[dict[str, Any]]:
    async with admin_engine.connect() as conn:
        rows = await conn.scalars(
            text(
                "SELECT payload FROM outbox_events WHERE topic = 'mail' AND organization_id = :org "
                "AND payload->>'template' = 'notifications' ORDER BY created_at, id"
            ),
            {"org": org},
        )
        return list(rows.all())


async def screened(db: Database, hiring: Any, now: datetime = NOON) -> None:
    async with db.tenant(hiring.organization_id) as session:
        data = {
            "application_id": str(hiring.application_id),
            "candidate_id": str(hiring.candidate_id),
            "job_id": str(hiring.job_id),
        }
        await announce(session, hiring.organization_id, "screening.completed", data, now=now)


async def test_what_repeats_is_counted_until_it_is_read(
    app_db: Database, make_organization: MakeOrganization, make_hiring: Any
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    org, recruiter = hiring.organization_id, hiring.recruiter_id
    for _ in range(12):
        await screened(app_db, hiring)
    [one] = await shown_to(app_db, org, recruiter)
    assert (one.row.kind, one.row.count) == ("resumes_screened", 12)
    assert one.job_title == "Backend Engineer"
    assert one.link == f"/jobs/{hiring.job_id}?tab=ranking"
    async with app_db.tenant(org) as session:
        who = await service.reader(session, recruiter)
        assert await service.unread_count(session, who) == 1
        await service.mark(session, who, one.row.id, read=True, now=NOON)
        assert await service.unread_count(session, who) == 0
    await screened(app_db, hiring)
    assert [s.row.count for s in await shown_to(app_db, org, recruiter)] == [12, 1]


async def test_only_who_may_see_it_is_told_and_still_shown_it(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_user, make_hiring
) -> None:
    org = await make_organization("Acme")
    hiring = await make_hiring(org)
    stranger = await make_user(org, roles=["recruiter"])
    interviewer = await make_user(org, roles=["interviewer"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'own' WHERE id = ANY(:ids)"),
            {"ids": [hiring.recruiter_id, stranger]},
        )
    about = About(job_id=hiring.job_id)
    people = [hiring.recruiter_id, stranger, interviewer]
    async with app_db.tenant(org) as session:
        await notify(session, org, "resumes_screened", people, about, group="g", now=NOON)
        told = (await session.scalars(select(Notification.user_id))).all()
        # Not the recruiter of other jobs, nor somebody who may not see candidates.
        assert told == [hiring.recruiter_id]
    assert len(await shown_to(app_db, org, hiring.recruiter_id)) == 1
    # The job goes to somebody else: what was said about it goes with it.
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET recruiter_id = :to WHERE id = :id"),
            {"to": stranger, "id": hiring.job_id},
        )
    assert await shown_to(app_db, org, hiring.recruiter_id) == []


async def test_a_role_taken_away_hides_it_too(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_user
) -> None:
    org = await make_organization("Acme")
    admin = await make_user(org, roles=["org_admin"])
    async with app_db.tenant(org) as session:
        await events.connection_failing(session, org, "webhook", uuid7(), "Payroll")
    [one] = await shown_to(app_db, org, admin)
    assert one.link == "/settings/webhooks"
    async with admin_engine.begin() as conn:
        await conn.execute(text("DELETE FROM user_roles WHERE user_id = :id"), {"id": admin})
    assert await shown_to(app_db, org, admin) == []


async def test_the_one_who_did_it_is_not_told_and_failing_to_tell_undoes_nothing(
    app_db: Database, make_organization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    org, recruiter = hiring.organization_id, hiring.recruiter_id
    async with app_db.tenant(org) as session:
        about = About(job_id=hiring.job_id)
        await notify(session, org, "resumes_screened", [recruiter], about, group="g", by=recruiter)
        (await session.get_one(User, recruiter)).name = "Changed"
        # What can't be written down breaks the notification, not the change around it.
        gone = About(data={"what": object()})
        await notify(session, org, "new_sign_in", [recruiter], gone, group="g")
    async with app_db.tenant(org) as session:
        assert (await session.get_one(User, recruiter)).name == "Changed"
        assert (await session.scalars(select(Notification))).all() == []


async def test_emails_gather_what_is_due_and_leave_out_what_was_read(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    org, recruiter = hiring.organization_id, hiring.recruiter_id
    await choose(
        app_db,
        org,
        recruiter,
        resumes_screened=Choice(True, "now"),
        connection_failing=Choice(True, "now"),
        email_bounced=Choice(False, "now"),
    )
    await screened(app_db, hiring)
    await screened(app_db, hiring)
    async with app_db.tenant(org) as session:
        await events.email_bounced(session, org, hiring.candidate_id, now=NOON)
    # The bounce is wanted by email only, so the app doesn't list it.
    assert [s.row.kind for s in await shown_to(app_db, org, recruiter)] == ["resumes_screened"]
    worker = NotificationWorker(app_db, MailSettings(web_origin="https://app.example.test"))
    await worker.run_once(NOON + timedelta(minutes=1))
    assert await emails(admin_engine, org) == []
    await worker.run_once(NOON + timedelta(minutes=3))
    [mail] = await emails(admin_engine, org)
    assert mail["context"]["count"] == "2"
    lines = sorted(line.split("\t")[1] for line in mail["context"]["lines"].split("\n"))
    assert lines == [
        "2 resumes screened: Backend Engineer",
        "Email to Asha Rao can't be delivered: Backend Engineer",
    ]
    assert "https://app.example.test/jobs/" in mail["context"]["lines"]
    # More of the same, unread, is emailed again an hour later and not before.
    await screened(app_db, hiring, NOON + timedelta(minutes=5))
    await worker.run_once(NOON + timedelta(minutes=30))
    assert len(await emails(admin_engine, org)) == 1
    [one] = await shown_to(app_db, org, recruiter)
    async with app_db.tenant(org) as session:
        who = await service.reader(session, recruiter)
        await service.mark(session, who, one.row.id, read=True, now=NOON)
    # Read in the app meanwhile: there is nothing left to say.
    await worker.run_once(NOON + timedelta(hours=3))
    assert len(await emails(admin_engine, org)) == 1


async def test_a_kind_with_an_email_of_its_own_says_who_gets_that(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_user
) -> None:
    org = await make_organization("Acme")
    first, second, third = [await make_user(org, roles=["org_admin"]) for _ in range(3)]
    await choose(app_db, org, first, connection_failing=Choice(True, "now"))
    await choose(app_db, org, second, connection_failing=Choice(True, "daily"))
    await choose(app_db, org, third, connection_failing=Choice(False, "off"))
    async with app_db.tenant(org) as session:
        now = await events.connection_failing(
            session, org, "webhook", uuid7(), "Payroll", [first, second, third], own_email=True
        )
        assert now == {first}
        rows = {row.user_id: row for row in await session.scalars(select(Notification))}
    assert rows.keys() == {first, second}
    assert rows[first].email_due_at is None and rows[second].email_due_at is not None


async def test_a_new_device_is_mentioned_and_a_known_one_is_not(
    app_db: Database, make_organization, make_user
) -> None:
    org = await make_organization("Acme")
    user = await make_user(org, roles=["recruiter"])
    seen = []
    for agent in ("Chrome/1 Windows", "Chrome/2 Windows", "Firefox/1 Linux", "Firefox/2 Linux"):
        async with app_db.tenant(org) as session:
            row = WebSession(
                organization_id=org,
                user_id=user,
                token_hash=uuid7().bytes * 2,
                csrf_hash=uuid7().bytes * 2,
                last_seen_at=NOON,
                expires_at=NOON + timedelta(days=1),
                user_agent=agent,
            )
            session.add(row)
            await session.flush()
            await events.signed_in(session, row, now=NOON)
        seen.append(len(await shown_to(app_db, org, user)))
    assert seen == [0, 0, 1, 1]


async def test_what_waits_is_mentioned_once_a_week(
    app_db: Database, admin_engine: AsyncEngine, make_organization, make_completed_interview
) -> None:
    org = await make_organization("Acme")
    scene = await make_completed_interview(org, status="evaluated")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE applications SET hiring_status = 'interview_completed' "
                "WHERE organization_id = :org"
            ),
            {"org": org},
        )
        await conn.execute(
            text("UPDATE interviews SET completed_at = :at WHERE organization_id = :org"),
            {"at": NOON - timedelta(days=4), "org": org},
        )
    recruiter = scene.hiring.recruiter_id
    for days, times in ((0, 1), (1, 1), (8, 1)):
        async with app_db.tenant(org) as session:
            await events.look_for_waiting(session, org, NOON + timedelta(days=days))
        found = [
            s for s in await shown_to(app_db, org, recruiter) if s.row.kind == "decision_needed"
        ]
        assert [(s.row.count, len(found)) for s in found] == [(1, times)]
    assert found[0].row.last_at == NOON + timedelta(days=8)


async def test_old_ones_are_deleted(app_db: Database, make_organization, make_hiring) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    org, recruiter = hiring.organization_id, hiring.recruiter_id
    await screened(app_db, hiring)
    async with app_db.tenant(org) as session:
        assert await service.forget_old(session, NOON + timedelta(days=60)) == 0
        assert await service.forget_old(session, NOON + timedelta(days=91)) == 1
    assert await shown_to(app_db, org, recruiter) == []
