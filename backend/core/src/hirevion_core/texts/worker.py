"""Sends the texts that are due, and settles what became of them.

A text is claimed in a transaction of its own ("sending"), sent without one, and then written down.
**It is never sent twice:** what surely wasn't accepted is tried again; where that isn't known, also
after a crash in between, it ends as failed with the reason `unknown`."""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Unavailable
from hirevion_core.db.session import Database
from hirevion_core.integrations.crypto import IntegrationSettings, open_sealed
from hirevion_core.mail.settings import MailSettings
from hirevion_core.models import Interview, TextConsent, TextMessage
from hirevion_core.texts import settings as text_settings
from hirevion_core.texts.consent import stop_number
from hirevion_core.texts.providers import (
    SECONDS,
    Accepted,
    Outgoing,
    Provider,
    Refused,
    TryLater,
    Uncertain,
)
from hirevion_core.texts.service import page
from hirevion_core.texts.wording import FIELDS, Channel, Purpose
from hirevion_core.texts.wording import text as words

log = logging.getLogger(__name__)

EVERY_SECONDS = 5.0
BATCH = 100
AT_ONCE = 5
LEASE = timedelta(minutes=5)
AGAIN: tuple[timedelta, ...] = (
    timedelta(seconds=30),
    timedelta(minutes=2),
    timedelta(minutes=10),
    timedelta(minutes=30),
)
_NEWS: frozenset[str] = frozenset({"invitation", "reminder", "booking"})
"""About an interview that must still be ahead when the text goes."""


@dataclass(frozen=True, slots=True)
class Claim:
    organization_id: UUID
    message_id: UUID
    provider: Provider
    text: Outgoing


async def _why_not(session: AsyncSession, message: TextMessage, now: datetime) -> str | None:
    """Asked again just before it goes: they may have stopped, or it may be about nothing now."""
    if message.useless_after is not None and message.useless_after <= now:
        return "too_late"
    consent = await session.scalar(
        select(TextConsent).where(
            TextConsent.candidate_id == message.candidate_id,
            TextConsent.channel == message.channel,
        )
    )
    if message.purpose == "code":
        waits = consent is not None and consent.pending_number == message.number
        return None if waits else "stopped"
    if consent is None or not consent.active or consent.number != message.number:
        return "stopped"
    if message.interview_id is not None and message.purpose in _NEWS:
        status = await session.scalar(
            select(Interview.status).where(Interview.id == message.interview_id)
        )
        if status == "cancelled":
            return "too_late"
    return None


async def claim(
    session: AsyncSession,
    message_id: UUID,
    *,
    sealing: IntegrationSettings,
    mail: MailSettings,
    now: datetime,
) -> Claim | None:
    message = await session.scalar(
        select(TextMessage)
        .where(
            TextMessage.id == message_id,
            TextMessage.status.in_(("waiting", "sending")),
            TextMessage.due_at <= now,
        )
        .with_for_update(skip_locked=True)
    )
    if message is None:
        return None
    if message.status == "sending":
        _settle(message, "failed", now, reason="unknown")
        return None
    reason = await _why_not(session, message, now)
    if reason:
        _settle(message, "skipped", now, reason=reason)
        return None
    channel: Channel = message.channel  # type: ignore[assignment]
    purpose: Purpose = message.purpose  # type: ignore[assignment]
    row = await text_settings.load(session, message.organization_id)
    try:
        provider = (
            text_settings.build(row, channel, text_settings.keys(row, sealing))
            if row is not None and row.enabled
            else None
        )
        hidden = open_sealed(sealing, message.id, message.sealed)
    except Unavailable as error:
        log.error("The text %s can't be sent: %s", message.id, error.title)
        _settle(message, "failed", now, reason="keys")
        return None
    if row is None or provider is None:
        _settle(message, "skipped", now, reason="not_set_up")
        return None
    values = {name: str({**message.fields, **hidden}[name]) for name in FIELDS[purpose]}
    ids = text_settings.template(row, channel, purpose)
    body = message.body
    if hidden:
        body = words(
            purpose,
            values,
            locale="en-IN",
            company=await text_settings.company_name(session, message.organization_id, row),
            page=page(mail),
            stop=message.body.endswith("end."),
        )
    message.status, message.attempts = "sending", message.attempts + 1
    message.provider = str(text_settings.provider_for(row, channel))
    message.due_at = now + LEASE
    return Claim(
        message.organization_id,
        message.id,
        provider,
        Outgoing(
            channel,
            message.number,
            body,
            tuple(values[name] for name in FIELDS[purpose]),
            ids.get("id"),
            ids.get("language", "en"),
            text_settings.callback(mail.web_origin, message.provider, message.organization_id),
            is_code=purpose == "code",
        ),
    )


def _settle(
    message: TextMessage,
    status: str,
    now: datetime,
    *,
    reason: str | None = None,
    detail: str | None = None,
) -> None:
    message.status, message.reason, message.detail = status, reason, detail
    message.sealed = None
    message.settled_at = now


async def finish(
    session: AsyncSession, claimed: Claim, answer: Accepted | Exception, now: datetime
) -> None:
    message = await session.scalar(
        select(TextMessage).where(TextMessage.id == claimed.message_id).with_for_update()
    )
    if message is None or message.status != "sending":
        return
    if isinstance(answer, Accepted):
        message.status, message.sent_at, message.sealed = "sent", now, None
        message.provider_id = answer.provider_id
        if answer.segments and answer.segments != message.segments:
            if message.cost is not None:
                message.cost = message.cost / message.segments * answer.segments
            message.segments = answer.segments
        if answer.cost is not None:
            message.cost, message.currency = answer.cost, answer.currency
        return
    if isinstance(answer, TryLater) and message.attempts <= len(AGAIN):
        message.status, message.due_at = "waiting", now + AGAIN[message.attempts - 1]
        return
    message.cost = None
    if isinstance(answer, Refused):
        _settle(message, "failed", now, reason=answer.reason, detail=answer.detail)
        if answer.opted_out:
            await stop_number(session, claimed.text.channel, message.number, "provider", now=now)
        return
    reason = "unreachable" if isinstance(answer, TryLater) else "unknown"
    _settle(message, "failed", now, reason=reason, detail=str(answer)[:300])


class TextWorker:
    def __init__(
        self,
        db: Database,
        mail: MailSettings,
        sealing: IntegrationSettings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        interval: float = EVERY_SECONDS,
    ) -> None:
        self._db, self._mail, self._interval = db, mail, interval
        self._sealing = sealing or IntegrationSettings()
        self._transport = transport

    async def run_once(self, now: datetime | None = None) -> int:
        """How many were handed to a provider."""
        moment = now or datetime.now(UTC)
        async with self._db.unscoped() as session:
            due = (
                await session.execute(
                    text("SELECT * FROM scheduler_due_texts(:now, :limit)"),
                    {"now": moment, "limit": BATCH},
                )
            ).all()
        if not due:
            return 0
        room = asyncio.Semaphore(AT_ONCE)
        async with httpx.AsyncClient(
            timeout=SECONDS, follow_redirects=False, transport=self._transport, trust_env=False
        ) as client:

            async def one(organization_id: UUID, message_id: UUID) -> bool:
                async with room:
                    try:
                        return await self._send(client, organization_id, message_id, moment)
                    except Exception:
                        log.exception("The text %s couldn't be sent", message_id)
                        return False

            return sum(await asyncio.gather(*(one(row[0], row[1]) for row in due)))

    async def _send(
        self, client: httpx.AsyncClient, organization_id: UUID, message_id: UUID, now: datetime
    ) -> bool:
        async with self._db.tenant(organization_id) as session:
            claimed = await claim(
                session, message_id, sealing=self._sealing, mail=self._mail, now=now
            )
        if claimed is None:
            return False
        answer: Accepted | Exception
        try:
            answer = await claimed.provider.send(client, claimed.text)
        except (Refused, TryLater, Uncertain) as error:
            answer = error
        async with self._db.tenant(organization_id) as session:
            await finish(session, claimed, answer, now)
        return isinstance(answer, Accepted)

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.run_once()
            except Exception:
                log.exception("The text worker failed; retrying")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval)
