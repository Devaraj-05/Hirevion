"""The mail stream's consumer: render, send, acknowledge (SP-02 spec, "Email").

Delivery is at least once. A failed send stays pending and is claimed again after
`retry_idle_ms`; after `max_deliveries` attempts the message moves to a dead-letter stream. The
outbox may publish an event twice, so a sent event's id is remembered for a week and a repeat
is dropped. Sent entries are deleted from the stream, so their links don't wait there.

With a database, each email's `mail_deliveries` row follows it (ADR-0121): sent, refused, given up
on, or not sent because the address doesn't exist or the person was deleted meanwhile. A few
emails go out at once, as many as the sender keeps connections.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from aiosmtplib import SMTPResponseException
from redis.asyncio import Redis
from redis.exceptions import ResponseError

from hirevion_core.branding import Brand
from hirevion_core.db.session import Database
from hirevion_core.mail import deliveries
from hirevion_core.mail.render import render
from hirevion_core.mail.sealing import unseal
from hirevion_core.mail.sender import MAIL_TOPIC, MailSender
from hirevion_core.mail.settings import MailSettings, load_mail_settings
from hirevion_core.mail.smtp import RecipientRefused, SmtpSender
from hirevion_core.models import MailDelivery
from hirevion_core.outbox import stream_name

log = logging.getLogger(__name__)

MAIL_STREAM = stream_name(MAIL_TOPIC)
DEAD_LETTER_STREAM = "hv:dead:mail"
_SENT_PREFIX = "hv:mail:sent:"
_SENT_TTL_SECONDS = 7 * 86_400
_BATCH = 20


def _text(value: Any) -> str:
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


class MailConsumer:
    def __init__(
        self,
        redis: Redis,
        sender: MailSender,
        *,
        group: str = "mail",
        consumer: str | None = None,
        retry_idle_ms: int = 60_000,
        max_deliveries: int = 5,
        web_origin: str = "https://app.hirevion.localhost",
        settings: MailSettings | None = None,
        db: Database | None = None,
        at_once: int = 4,
    ) -> None:
        self._redis = redis
        # Opens sealed values (ADR-0091); read from .env the first time one is needed.
        self._settings = settings
        self._web_origin = web_origin.rstrip("/")
        self._sender = sender
        self._group = group
        self._consumer = consumer or f"{socket.gethostname()}-{os.getpid()}"
        self._retry_idle_ms = retry_idle_ms
        self._max_deliveries = max_deliveries
        self._group_ready = False
        self._db = db
        self._room = asyncio.Semaphore(at_once)

    async def _ensure_group(self) -> None:
        if self._group_ready:
            return
        try:
            # From the start of the stream, so mail queued before the first consumer still goes.
            await self._redis.xgroup_create(MAIL_STREAM, self._group, id="0", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise
        self._group_ready = True

    async def run_once(self, block_ms: int | None = None) -> int:
        """Retries stale pending messages, then reads new ones; returns how many were sent."""
        await self._ensure_group()
        sent = 0
        # redis-py types stream replies loosely; their shape is fixed by the commands.
        claimed: Any = await self._redis.xautoclaim(
            MAIL_STREAM,
            self._group,
            self._consumer,
            min_idle_time=self._retry_idle_ms,
            start_id="0-0",
            count=_BATCH,
        )
        sent += await self._handle_all(claimed[1])
        fresh: Any = await self._redis.xreadgroup(
            self._group, self._consumer, {MAIL_STREAM: ">"}, count=_BATCH, block=block_ms
        )
        for _stream, messages in fresh or []:
            sent += await self._handle_all(messages)
        if not fresh and isinstance(self._sender, SmtpSender):
            await self._sender.close_idle()
        return sent

    async def _handle_all(self, messages: Any) -> int:
        async def one(message_id: Any, fields: Mapping[Any, Any]) -> int:
            async with self._room:
                return await self._handle(_text(message_id), fields)

        # Each one is awaited to its end, so a failure of one never leaves another half done.
        done = await asyncio.gather(
            *(one(message_id, fields) for message_id, fields in messages), return_exceptions=True
        )
        for result in done:
            if isinstance(result, BaseException):
                raise result
        return sum(result for result in done if isinstance(result, int))

    async def run_forever(self, stop: asyncio.Event, block_ms: int = 1000) -> None:
        while not stop.is_set():
            try:
                await self.run_once(block_ms=block_ms)
            except Exception:
                log.exception("Reading the mail stream failed; retrying in 1s")
                await asyncio.sleep(1)

    async def _handle(self, message_id: str, raw: Mapping[Any, Any]) -> int:
        fields = {_text(key): _text(value) for key, value in raw.items()}
        event_id = fields.get("id", message_id)
        sent_key = _SENT_PREFIX + event_id
        already = await self._redis.get(sent_key)
        if already is not None:
            # Out already: the event was published twice, or its state wasn't written down.
            if await self._mark(fields, "sent", provider_id=_text(already)):
                await self._finish(message_id)
            return 0
        if await self._deliveries(message_id) > self._max_deliveries:
            entry: dict[Any, Any] = dict(fields)
            await self._redis.xadd(DEAD_LETTER_STREAM, entry, maxlen=10_000, approximate=True)
            await self._mark(fields, "failed")
            await self._finish(message_id)
            log.error("Gave up on email %s after %d attempts", event_id, self._max_deliveries)
            return 0
        try:
            payload = json.loads(fields["payload"])
            if not await self._wanted(fields, payload):
                await self._finish(message_id)
                return 0
            mail = render(
                payload["template"],
                payload["locale"],
                self._opened(payload),
                Brand.from_payload(payload.get("brand")).as_mail(self._web_origin),
            )
            mail = replace(
                mail,
                reference=self._reference(fields),
                headers={str(k): str(v) for k, v in (payload.get("headers") or {}).items()},
            )
            taken = await self._sender.send(payload["to"], mail)
        except RecipientRefused as refused:
            # The address doesn't exist: trying again would only be refused again.
            log.info("Email %s was refused by the mail server", event_id)
            if await self._mark(fields, "bounced", detail=refused.detail):
                await self._finish(message_id)
            return 0
        except Exception as error:
            if isinstance(error, SMTPResponseException):
                # The server's own words, for whoever wonders why it is still waiting.
                await self._mark(fields, "waiting", detail=f"{error.code} {error.message}")
            # Never log the payload: it may hold a single-use link.
            log.warning("Sending email %s failed; it will be retried", event_id, exc_info=True)
            return 0
        await self._redis.set(sent_key, taken or "", ex=_SENT_TTL_SECONDS)
        if await self._mark(fields, "sent", provider_id=taken):
            await self._finish(message_id)
        return 1

    @staticmethod
    def _ids(fields: Mapping[str, str]) -> tuple[UUID, UUID] | None:
        try:
            return UUID(fields["org"]), UUID(fields["id"])
        except (KeyError, ValueError):
            return None

    def _reference(self, fields: Mapping[str, str]) -> str | None:
        ids = self._ids(fields)
        return deliveries.reference(*ids) if ids else None

    async def _wanted(self, fields: Mapping[str, str], payload: Mapping[str, Any]) -> bool:
        """False when the email shouldn't go: its address doesn't exist, or the person it was for
        has been deleted since it was queued."""
        ids = self._ids(fields)
        if self._db is None or ids is None or not payload.get("tracked"):
            return True
        async with self._db.tenant(ids[0]) as session:
            row = await session.get(MailDelivery, ids[1])
            if row is None:
                return False
            if await deliveries.undeliverable(session, row.address):
                row.status, row.settled_at = "skipped", datetime.now(UTC)
                return False
        return True

    async def _mark(
        self,
        fields: Mapping[str, str],
        status: str,
        *,
        provider_id: str | None = None,
        detail: str | None = None,
    ) -> bool:
        """Writes down what became of it. False when the database is away: the entry then stays in
        the stream and comes back, and since it is remembered as sent, only this is done again."""
        ids = self._ids(fields)
        if self._db is None or ids is None:
            return True
        now = datetime.now(UTC)
        try:
            async with self._db.tenant(ids[0]) as session:
                row = await session.get(MailDelivery, ids[1], with_for_update=True)
                if row is None:
                    return True
                if status == "sent":
                    row.provider_id = provider_id or row.provider_id
                    row.sent_at = row.sent_at or now
                    if row.status == "waiting":  # a report can be quicker than this line
                        row.status = "sent"
                elif status == "bounced":
                    await deliveries.bounced(session, row, detail, permanent=True, now=now)
                elif row.status == "waiting" and status == "waiting":
                    row.detail = deliveries.short(detail)
                elif row.status == "waiting":
                    row.status, row.settled_at = status, now
        except Exception:
            log.exception("The state of email %s couldn't be written down; trying again", ids[1])
            return False
        return True

    def _opened(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """The email's context with its sealed values opened, only to write it."""
        context = dict(payload["context"])
        sealed = payload.get("sealed") or []
        if sealed:
            if self._settings is None:
                self._settings = load_mail_settings()
            for name in sealed:
                context[name] = unseal(self._settings, payload["to"], str(context[name]))
        return context

    async def _deliveries(self, message_id: str) -> int:
        pending = await self._redis.xpending_range(
            MAIL_STREAM, self._group, min=message_id, max=message_id, count=1
        )
        return int(pending[0]["times_delivered"]) if pending else 1

    async def _finish(self, message_id: str) -> None:
        await self._redis.xack(MAIL_STREAM, self._group, message_id)
        await self._redis.xdel(MAIL_STREAM, message_id)
