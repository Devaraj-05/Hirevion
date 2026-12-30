"""What a provider reports: what became of a text, and STOP from a candidate."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import NotFound
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.models import TextConsent, TextMessage
from hirevion_core.texts import settings as text_settings
from hirevion_core.texts.consent import stop_number
from hirevion_core.texts.providers import Heard, Meta, Provider, Report, means_stop

_ORDER = {"sending": 0, "sent": 1, "delivered": 2, "read": 3}


async def provider_of(
    session: AsyncSession, organization_id: UUID, name: str, sealing: IntegrationSettings
) -> Provider:
    """The organisation's provider, whose keys tell whether a report is real. Texts that are turned
    off still take reports: STOP counts at any time."""
    row = await text_settings.load(session, organization_id)
    found = text_settings.by_name(row, name, text_settings.keys(row, sealing)) if row else None
    if found is None:
        raise NotFound("not-found", "Not found")
    return found


async def answer_meta(
    session: AsyncSession,
    organization_id: UUID,
    query: Mapping[str, str],
    sealing: IntegrationSettings,
) -> str:
    provider = await provider_of(session, organization_id, "meta", sealing)
    if not isinstance(provider, Meta):
        raise NotFound("not-found", "Not found")
    return provider.challenge(query)


async def apply(
    session: AsyncSession, provider: str, found: list[Report | Heard], now: datetime
) -> None:
    for one in found:
        if isinstance(one, Report):
            await _became(session, provider, one, now)
        else:
            await _heard(session, one, now)


async def _became(session: AsyncSession, provider: str, report: Report, now: datetime) -> None:
    message = await session.scalar(
        select(TextMessage)
        .where(TextMessage.provider == provider, TextMessage.provider_id == report.provider_id)
        .with_for_update()
    )
    if message is None:
        return
    if report.opted_out:
        await stop_number(session, message.channel, message.number, "provider", now=now)  # type: ignore[arg-type]
    if report.outcome == "failed":
        # Reports overtake each other: what arrived has arrived.
        if message.status in ("sending", "sent"):
            message.status, message.reason, message.detail = "failed", "refused", report.detail
            message.settled_at = now
        return
    if _ORDER.get(message.status, 9) < _ORDER[report.outcome]:
        message.status, message.settled_at = report.outcome, now


async def _heard(session: AsyncSession, heard: Heard, now: datetime) -> None:
    if means_stop(heard.words):
        await stop_number(session, heard.channel, heard.number, "reply", now=now)
        return
    await session.execute(
        update(TextConsent)
        .where(TextConsent.channel == heard.channel, TextConsent.number == heard.number)
        .values(last_heard_at=now)
    )
