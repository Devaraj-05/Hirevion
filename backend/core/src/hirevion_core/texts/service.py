"""Writing a text down for a candidate who agreed to texts.

- **Only who agreed, to the number they proved,** checked here and again when it is sent.
- **One text for one thing:** by WhatsApp if they agreed to that and it can go there, else by SMS.
- **It comes beside an email, never instead of one,** so a text that can't be sent loses nothing.
- **Telling never undoes what happened:** behind a savepoint, as notifications are (ADR-0152)."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.ids import uuid7
from hirevion_core.integrations.crypto import IntegrationSettings, seal
from hirevion_core.mail.settings import MailSettings, load_mail_settings
from hirevion_core.models import Interview, Organization, TextConsent, TextMessage, TextSettings
from hirevion_core.texts import settings as text_settings
from hirevion_core.texts.wording import FIELDS, Channel, Purpose, segments, short, text

log = logging.getLogger(__name__)

FROM_HOUR, UNTIL_HOUR = 8, 21
"""Texts come between eight in the morning and nine in the evening where the candidate is."""
AT_ONCE: frozenset[Purpose] = frozenset({"code", "help_answered"})
"""Somebody is waiting for these."""
_PREFERRED: tuple[Channel, ...] = ("whatsapp", "sms")
HIDDEN = "••••••"


def next_hour(now: datetime, timezone: str) -> datetime:
    """Now, or eight o'clock on the next morning if it is evening or night there."""
    local = now.astimezone(ZoneInfo(timezone))
    if FROM_HOUR <= local.hour < UNTIL_HOUR:
        return now
    if local.hour >= UNTIL_HOUR:
        local += timedelta(days=1)
    return local.replace(hour=FROM_HOUR, minute=0, second=0, microsecond=0).astimezone(UTC)


def page(mail: MailSettings) -> str:
    return f"{mail.candidate_origin.rstrip('/')}/interviews"


def can_answer(row: TextSettings, channel: Channel) -> bool:
    """Whether a reply reaches us: not one to a sender's name, as India's are."""
    if channel == "whatsapp":
        return True
    sender = str(row.config.get("twilio_sms_from", ""))
    return row.sms_provider == "twilio" and sender.startswith(("+", "MG"))


async def _sent_today(session: AsyncSession, now: datetime) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(TextMessage)
            .where(
                TextMessage.created_at > now - timedelta(days=1), TextMessage.status != "skipped"
            )
        )
        or 0
    )


async def write(
    session: AsyncSession,
    row: TextSettings,
    *,
    candidate_id: UUID,
    channel: Channel,
    number: str,
    purpose: Purpose,
    values: Mapping[str, str],
    locale: str,
    timezone: str,
    now: datetime,
    application_id: UUID | None = None,
    interview_id: UUID | None = None,
    useless_after: datetime | None = None,
    sealing: IntegrationSettings | None = None,
    mail: MailSettings | None = None,
) -> TextMessage:
    """Puts one text into the queue. The caller has checked that it may be sent."""
    values = {name: short(values[name]) for name in FIELDS[purpose]}
    company = await text_settings.company_name(session, row.organization_id, row)
    stop = can_answer(row, channel)
    where = page(mail or load_mail_settings())

    def written(shown: Mapping[str, str]) -> str:
        return text(purpose, shown, locale=locale, company=company, page=where, stop=stop)

    message_id = uuid7()
    sealed = None
    shown = values
    if purpose == "code":
        shown = {"code": HIDDEN}
        sealed = seal(sealing or IntegrationSettings(), message_id, dict(values))
    parts = segments(written(values)) if channel == "sms" else 1
    price = text_settings.price(row, channel)
    due = now if purpose in AT_ONCE else next_hour(now, timezone)
    reason = None
    if purpose != "code" and await _sent_today(session, now) >= row.per_day:
        reason = "limit"
    elif useless_after is not None and due >= useless_after:
        reason = "too_late"
    message = TextMessage(
        id=message_id,
        organization_id=row.organization_id,
        candidate_id=candidate_id,
        application_id=application_id,
        interview_id=interview_id,
        purpose=purpose,
        channel=channel,
        number=number,
        body=written(shown),
        fields=dict(shown),
        sealed=sealed,
        status="skipped" if reason else "waiting",
        reason=reason,
        provider=str(text_settings.provider_for(row, channel)),
        segments=parts,
        cost=price[0] * parts if price else None,
        currency=price[1] if price else None,
        due_at=due,
        useless_after=useless_after,
        created_at=now,
    )
    session.add(message)
    await session.flush()
    return message


async def text_candidate(
    session: AsyncSession,
    organization_id: UUID,
    candidate_id: UUID,
    purpose: Purpose,
    values: Mapping[str, str],
    *,
    locale: str,
    timezone: str | None = None,
    application_id: UUID | None = None,
    interview_id: UUID | None = None,
    useless_after: datetime | None = None,
    now: datetime | None = None,
) -> TextMessage | None:
    """The text beside an email or an answer, if the candidate agreed to it and it can be sent."""
    await session.flush()
    try:
        async with session.begin_nested():
            row = await text_settings.load(session, organization_id)
            if row is None or not row.enabled:
                return None
            moment = now or datetime.now(UTC)
            agreed = {
                one.channel: one
                for one in await session.scalars(
                    select(TextConsent).where(TextConsent.candidate_id == candidate_id)
                )
                if one.active
            }
            for channel in _PREFERRED:
                consent = agreed.get(channel)
                if consent is None or consent.number is None:
                    continue
                if text_settings.lacks(
                    row,
                    channel,
                    purpose,
                    number=consent.number,
                    heard_at=consent.last_heard_at,
                    now=moment,
                ):
                    continue
                if timezone is None:
                    timezone = await _timezone(session, organization_id, candidate_id)
                return await write(
                    session,
                    row,
                    candidate_id=candidate_id,
                    channel=channel,
                    number=consent.number,
                    purpose=purpose,
                    values=values,
                    locale=locale,
                    timezone=timezone,
                    application_id=application_id,
                    interview_id=interview_id,
                    useless_after=useless_after,
                    now=moment,
                )
    except Exception:
        log.exception("The text (%s) to candidate %s couldn't be written", purpose, candidate_id)
    return None


async def _timezone(session: AsyncSession, organization_id: UUID, candidate_id: UUID) -> str:
    """Where the candidate is, as far as we know: their latest interview's zone."""
    theirs = await session.scalar(
        select(Interview.timezone)
        .where(Interview.candidate_id == candidate_id)
        .order_by(Interview.created_at.desc())
        .limit(1)
    )
    return theirs or (await session.get_one(Organization, organization_id)).timezone


@dataclass(frozen=True, slots=True)
class Spent:
    currency: str
    amount: Decimal


async def month(session: AsyncSession, now: datetime) -> tuple[int, int, list[Spent]]:
    """This month so far (UTC): how many went out, how many failed, and what they cost."""
    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = await session.execute(
        select(
            TextMessage.currency,
            func.count().filter(TextMessage.sent_at.is_not(None)),
            func.count().filter(TextMessage.status == "failed"),
            func.coalesce(func.sum(TextMessage.cost).filter(TextMessage.sent_at.is_not(None)), 0),
        )
        .where(TextMessage.created_at >= start)
        .group_by(TextMessage.currency)
        .order_by(TextMessage.currency)
    )
    sent = failed = 0
    spent = []
    for currency, went, lost, amount in rows:
        sent, failed = sent + went, failed + lost
        if currency is not None:
            spent.append(Spent(currency, amount or Decimal(0)))
    return sent, failed, spent


async def texts_of(session: AsyncSession, application_id: UUID) -> list[TextMessage]:
    """The texts about one application, the latest first."""
    return list(
        await session.scalars(
            select(TextMessage)
            .where(TextMessage.application_id == application_id, TextMessage.purpose != "code")
            .order_by(TextMessage.created_at.desc(), TextMessage.id.desc())
            .limit(100)
        )
    )
