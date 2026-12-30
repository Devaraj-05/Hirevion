"""Every email about an interview with a time carries its calendar invitation (Q108; ADR-0122):
the invitation, a new time, a reminder and a cancellation, all the same event."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from email import message_from_bytes
from email.message import EmailMessage
from email.policy import default
from typing import Any
from uuid import UUID

import aiohttp
import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.scope import ResourceScope
from hirevion_core.db.session import Database
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7
from hirevion_core.interviews import assignment, scheduler
from hirevion_core.interviews.assignment import Assignment
from hirevion_core.mail.consumer import MailConsumer
from hirevion_core.mail.settings import MailSettings
from hirevion_core.mail.smtp import SmtpSender
from hirevion_core.models import Interview
from hirevion_core.outbox import OutboxRelay

from ..ical_reader import read

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
SETTINGS = IdentitySettings(hibp_enabled=False)
NOW = datetime.now(UTC).replace(microsecond=0)
OPENS, CLOSES = NOW + timedelta(days=5), NOW + timedelta(days=6)


async def received(address: str, count: int) -> list[EmailMessage]:
    """The emails the test mail server took for the address, the oldest first, as they arrived."""
    api = os.environ.get("MAILPIT_API", "http://127.0.0.1:8025/api/v1")
    async with aiohttp.ClientSession() as http:
        found: list[dict[str, Any]] = []
        for _ in range(50):
            async with http.get(f"{api}/search", params={"query": f'to:"{address}"'}) as answer:
                found = (await answer.json())["messages"]
            if len(found) >= count:
                break
            await asyncio.sleep(0.1)
        messages = []
        for one in found:
            async with http.get(f"{api}/message/{one['ID']}/raw") as answer:
                message = message_from_bytes(await answer.read(), policy=default)
            assert isinstance(message, EmailMessage)
            messages.append(message)
    return messages


async def test_each_email_carries_the_same_event_as_it_is_then(
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring,  # type: ignore[no-untyped-def]
) -> None:
    address = f"calendar-{uuid7().hex[-12:]}@example.test"
    hiring = await make_hiring(await make_organization("Acme"), candidate_email=address)
    org = hiring.organization_id
    actor = Actor(hiring.recruiter_id, org, frozenset(permissions_for(["recruiter"])))
    everywhere = ResourceScope(hiring.recruiter_id, organization_wide=True, team_ids=frozenset())
    async with app_db.tenant(org) as session:
        made = await assignment.assign(
            session,
            actor,
            Assignment(
                application_ids=[hiring.application_id],
                template_id=hiring.template_id,
                starts_at=OPENS,
                expires_at=CLOSES,
            ),
            everywhere,
            settings=SETTINGS,
        )
        interview_id = made.created[0].id
    moved = (OPENS + timedelta(days=2), CLOSES + timedelta(days=2))
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, interview_id)
        await assignment.reschedule(
            session, actor, interview, *moved, reason=None, settings=SETTINGS
        )
    # A day before it opens, long after the invitation went out.
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET invited_at = :at WHERE id = :id"),
            {"at": NOW - timedelta(days=1), "id": interview_id},
        )
    due = await scheduler.run_due(app_db, SETTINGS, now=moved[0] - timedelta(hours=3))
    assert due.start_reminders >= 1
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, interview_id)
        await assignment.cancel(session, actor, interview, reason="Filled", settings=SETTINGS)

    relay = OutboxRelay(relay_db, valkey)
    while await relay.run_once():
        pass
    port = int(os.environ.get("MAILPIT_SMTP_PORT", "1025"))
    consumer = MailConsumer(valkey, SmtpSender(MailSettings(smtp_host="127.0.0.1", smtp_port=port)))
    while await consumer.run_once():
        pass

    seen = []
    for message in await received(address, 4):
        [invitation] = [p for p in message.walk() if p.get_content_type() == "text/calendar"]
        [file] = [p for p in message.walk() if p.get_content_type() == "application/ics"]
        data = invitation.get_payload(decode=True)
        assert isinstance(data, bytes) and data == file.get_payload(decode=True)
        calendar = read(data)
        [event] = calendar.inside
        assert event["UID"].value == f"interview-{interview_id}@hirevion"
        assert event["ATTENDEE"].value == f"mailto:{address}"
        assert "https://" in event["DESCRIPTION"].text
        assert "What you need:" in event["DESCRIPTION"].text
        assert calendar["METHOD"].value == invitation["content-type"].params["method"]
        seen.append(
            (int(event["SEQUENCE"].value), calendar["METHOD"].value, event["DTSTART"].moment)
        )
    # They may arrive in another order than they were sent: a calendar goes by the number.
    assert sorted(seen) == [
        (0, "REQUEST", OPENS),
        (1, "REQUEST", moved[0]),
        (1, "REQUEST", moved[0]),
        (2, "CANCEL", moved[0]),
    ]
