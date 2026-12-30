"""Sends the notifications people want by email, and looks for what nothing happens for.

Every half minute it asks whose email is due (`scheduler_due_notifications`): at once, after
their quiet hours, or at the time of their daily summary, as `Preferences.email_at` said when each
was written. Everything due to one person goes in one email. What they have read meanwhile, or may
no longer see, isn't sent."""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.db.session import Database
from hirevion_core.mail.sender import queue_mail
from hirevion_core.mail.settings import MailSettings
from hirevion_core.models import Notification, User
from hirevion_core.notifications.events import look_for_waiting
from hirevion_core.notifications.service import described, reader, visible
from hirevion_core.notifications.words import sentence

log = logging.getLogger(__name__)

BATCH = 200
LINES = 50
"""The most lines in one email; the rest is behind its link."""
LOOK_EVERY = timedelta(hours=1)


async def send_due(
    session: AsyncSession, organization_id: UUID, user_id: UUID, mail: MailSettings, now: datetime
) -> int:
    """Emails one person what is due; how many notifications it told them of."""
    due = (
        await session.scalars(
            select(Notification)
            .where(Notification.user_id == user_id, Notification.email_due_at <= now)
            .order_by(Notification.last_at.desc(), Notification.id)
            .with_for_update(skip_locked=True)
        )
    ).all()
    if not due:
        return 0
    ids = [row.id for row in due]
    who = await reader(session, user_id)
    seen = set(
        await session.scalars(
            select(Notification.id).where(
                Notification.id.in_(ids), Notification.read_at.is_(None), visible(who)
            )
        )
    )
    person = await session.get_one(User, user_id)
    going = [row for row in due if row.id in seen] if person.status == "active" else []
    shown = await described(session, going)
    if shown:
        origin = mail.web_origin.rstrip("/")
        await queue_mail(
            session,
            organization_id=organization_id,
            template="notifications",
            to=person.email,
            locale=person.locale,
            context={
                "name": person.name,
                "count": str(len(shown)),
                "first": sentence(shown[0]),
                "lines": "\n".join(f"{origin}{one.link}\t{sentence(one)}" for one in shown[:LINES]),
                "more": str(max(len(shown) - LINES, 0)),
                "all_link": f"{origin}/notifications",
                "settings_link": f"{origin}/notifications/settings",
            },
            settings=mail,
        )
    await session.execute(
        update(Notification).where(Notification.id.in_(ids)).values(email_due_at=None)
    )
    told = [one.row.id for one in shown]
    await session.execute(
        update(Notification).where(Notification.id.in_(told)).values(emailed_at=now)
    )
    # Those they want by email only have no other place to be read in.
    await session.execute(
        update(Notification)
        .where(Notification.id.in_(told), Notification.in_app.is_(False))
        .values(read_at=now)
    )
    return len(told)


class NotificationWorker:
    def __init__(self, db: Database, mail: MailSettings, interval: float = 30) -> None:
        self._db = db
        self._mail = mail
        self._interval = interval
        self._looked_at: datetime | None = None

    async def run_once(self, now: datetime) -> int:
        async with self._db.unscoped() as session:
            due = (
                await session.execute(
                    text("SELECT * FROM scheduler_due_notifications(:now, :limit)"),
                    {"now": now, "limit": BATCH},
                )
            ).all()
        told = 0
        for organization_id, user_id in due:
            try:
                async with self._db.tenant(organization_id) as session:
                    told += await send_due(session, organization_id, user_id, self._mail, now)
            except Exception:
                log.exception("The notifications of user %s couldn't be emailed", user_id)
        return told

    async def look(self, now: datetime) -> None:
        """Decisions that wait, and requests whose time runs out, in every organisation."""
        async with self._db.unscoped() as session:
            organizations = (
                await session.scalars(text("SELECT * FROM retention_organizations()"))
            ).all()
        for organization_id in organizations:
            try:
                async with self._db.tenant(organization_id) as session:
                    await look_for_waiting(session, organization_id, now)
            except Exception:
                log.exception("Couldn't look for what waits in organisation %s", organization_id)

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            now = datetime.now(UTC)
            try:
                if self._looked_at is None or now - self._looked_at >= LOOK_EVERY:
                    self._looked_at = now
                    await self.look(now)
                await self.run_once(now)
            except Exception:
                log.exception("The notification worker failed; retrying")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval)
