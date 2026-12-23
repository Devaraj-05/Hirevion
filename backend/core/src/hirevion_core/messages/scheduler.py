"""Sends the messages whose time has come (Q112; ADR-0121): the same way the interview scheduler
works. `scheduler_due_messages` lists them for every organisation; each is then sent in its own
tenant's transaction under a row lock and checked again there, so two workers never send one twice.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime

from sqlalchemy import text

from hirevion_core.db.session import Database
from hirevion_core.identity.settings import IdentitySettings, load_identity_settings
from hirevion_core.mail.settings import MailSettings
from hirevion_core.messages.service import send_due

log = logging.getLogger(__name__)

EVERY_SECONDS = 20
BATCH = 200


class MessageScheduler:
    def __init__(
        self, db: Database, mail: MailSettings, settings: IdentitySettings | None = None
    ) -> None:
        self._db = db
        self._mail = mail
        self._settings = settings or load_identity_settings()

    async def run_once(self, now: datetime | None = None) -> int:
        """How many went out."""
        moment = now or datetime.now(UTC)
        async with self._db.unscoped() as session:
            due = (
                await session.execute(
                    text("SELECT * FROM scheduler_due_messages(:now, :limit)"),
                    {"now": moment, "limit": BATCH},
                )
            ).all()
        sent = 0
        for row in due:
            try:
                async with self._db.tenant(row.organization_id) as session:
                    sent += await send_due(
                        session,
                        row.message_id,
                        settings=self._settings,
                        mail=self._mail,
                        now=moment,
                    )
            except Exception:
                # One message that can't go must not hold up the others.
                log.exception("Message %s couldn't be sent; trying again", row.message_id)
        return sent

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                while await self.run_once() == BATCH:
                    pass
            except Exception:
                log.exception("Looking for messages to send failed; trying again")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), EVERY_SECONDS)
