"""The bounce mailbox (Q44; ADR-0121): for a mail server that reports nothing, but returns what it
couldn't deliver to `HV_MAIL_BOUNCE_ADDRESS`. It is read over POP3, which every mail server has,
and emptied: nothing else belongs in it. A message that can't be handled now stays for next time.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import poplib
import ssl
from collections.abc import Callable
from contextlib import suppress

from hirevion_core.db.session import Database
from hirevion_core.mail.deliveries import DeliveryEvent, apply
from hirevion_core.mail.events import MAX_BYTES, bounce_events
from hirevion_core.mail.settings import MailSettings

log = logging.getLogger(__name__)

EVERY_SECONDS = 60
AT_ONCE = 100
TIMEOUT_SECONDS = 20

Connect = Callable[[MailSettings], poplib.POP3]


def connect(settings: MailSettings) -> poplib.POP3:
    host, port = settings.bounce_pop3_host, settings.bounce_pop3_port
    box: poplib.POP3 = (
        poplib.POP3_SSL(host, port, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context())
        if settings.bounce_pop3_tls
        else poplib.POP3(host, port, timeout=TIMEOUT_SECONDS)
    )
    box.user(settings.bounce_pop3_username)
    box.pass_(settings.bounce_pop3_password.get_secret_value())
    return box


def _read(raw: bytes) -> list[DeliveryEvent]:
    """Anyone can write to the mailbox: a message nothing can be made of is thrown away, so it
    can't keep the others from being read."""
    try:
        return bounce_events(raw)
    except Exception:
        log.warning("A message in the bounce mailbox couldn't be read", exc_info=True)
        return []


class BounceMailbox:
    def __init__(self, db: Database, settings: MailSettings, *, connect: Connect = connect) -> None:
        self._db = db
        self._settings = settings
        self._connect = connect

    async def run_once(self) -> int:
        """Reads and removes what has arrived; how many emails it said something about."""
        box = await asyncio.to_thread(self._connect, self._settings)
        noted = 0
        try:
            sizes = (await asyncio.to_thread(box.list))[1][:AT_ONCE]
            for line in sizes:
                number, size = (int(part) for part in line.split()[:2])
                if size <= MAX_BYTES:
                    lines = (await asyncio.to_thread(box.retr, number))[1]
                    for event in _read(b"\r\n".join(lines)):
                        noted += await apply(self._db, event)
                await asyncio.to_thread(box.dele, number)
        except BaseException:
            box.close()  # without QUIT the server keeps every message
            raise
        with contextlib.suppress(OSError, poplib.error_proto):
            await asyncio.to_thread(box.quit)
        return noted

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:
                log.exception("The bounce mailbox couldn't be read; trying again later")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), EVERY_SECONDS)
