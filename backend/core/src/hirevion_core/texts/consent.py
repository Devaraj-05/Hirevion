"""A candidate agrees to texts, and stops them (ADR-0153).

- **For each channel on its own,** in the portal, with the words they read kept beside the time.
- **The number is proved with a code** sent to it: nobody can sign somebody else up. Until the
  code is typed in, nothing but that code is sent.
- **Stopping is one step** in the portal, or STOP as an answer, and holds at once, also for what
  is waiting to be sent. Only the candidate can begin again."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.audit import AuditEntry, AuditService
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.models import CandidateAccount, Organization, TextConsent, TextMessage
from hirevion_core.texts import settings as text_settings
from hirevion_core.texts.numbers import normalise
from hirevion_core.texts.service import write
from hirevion_core.texts.wording import CHANNELS, Channel, agreement

CODE_LASTS = timedelta(minutes=10)
CODE_TRIES = 5
CODES_AN_HOUR = 3
StoppedBy = Literal["portal", "reply", "provider"]

_audit = AuditService()


@dataclass(frozen=True, slots=True)
class ChannelState:
    channel: Channel
    offered: bool
    """The organisation can send texts here."""
    wording: str
    consent: TextConsent | None


def _hash(consent: TextConsent, code: str) -> str:
    return hashlib.sha256(f"{consent.id}:{code}".encode()).hexdigest()


async def _of(
    session: AsyncSession, candidate_id: UUID, channel: Channel, *, lock: bool = False
) -> TextConsent | None:
    statement = select(TextConsent).where(
        TextConsent.candidate_id == candidate_id, TextConsent.channel == channel
    )
    return await session.scalar(statement.with_for_update() if lock else statement)


async def states(session: AsyncSession, account: CandidateAccount) -> list[ChannelState]:
    """Each channel the organisation offers, or the candidate once agreed to."""
    row = await text_settings.load(session, account.organization_id)
    found = []
    for channel in CHANNELS:
        consent = await _of(session, account.candidate_id, channel)
        # A number outside India needs less, so what is missing is only said once there is one.
        offered = row is not None and text_settings.lacks(row, channel, "code", number="+") is None
        if row is None or not (offered or (consent and consent.active)):
            continue
        company = await text_settings.company_name(session, account.organization_id, row)
        found.append(ChannelState(channel, offered, agreement(channel, company), consent))
    return found


async def ask(
    session: AsyncSession,
    account: CandidateAccount,
    channel: Channel,
    written: str,
    *,
    sealing: IntegrationSettings,
    now: datetime,
) -> TextConsent:
    """They read the words and agree: a code goes to the number."""
    number = normalise(written, country="US" if account.locale == "en-US" else "IN")
    row = await text_settings.load(session, account.organization_id)
    if row is None or text_settings.lacks(row, channel, "code", number=number, now=now):
        raise Conflict("texts-not-offered", "Texts can't be sent to this number at the moment")
    consent = await _of(session, account.candidate_id, channel, lock=True)
    if consent is None:
        consent = TextConsent(
            organization_id=account.organization_id,
            candidate_id=account.candidate_id,
            channel=channel,
            created_at=now,
        )
        session.add(consent)
        await session.flush()
    lately = await session.scalar(
        select(func.count())
        .select_from(TextMessage)
        .where(
            TextMessage.purpose == "code",
            TextMessage.created_at > now - timedelta(hours=1),
            # The number's owner is protected too, whoever types it in.
            (TextMessage.candidate_id == account.candidate_id) | (TextMessage.number == number),
        )
    )
    if (lately or 0) >= CODES_AN_HOUR:
        raise Conflict("too-many-codes", "Three codes were sent already. Try again in an hour")
    company = await text_settings.company_name(session, account.organization_id, row)
    code = f"{secrets.randbelow(1_000_000):06d}"
    consent.pending_number, consent.pending_wording = number, agreement(channel, company)
    consent.code_hash, consent.code_expires_at = _hash(consent, code), now + CODE_LASTS
    consent.code_attempts = 0
    organization = await session.get_one(Organization, account.organization_id)
    await write(
        session,
        row,
        candidate_id=account.candidate_id,
        channel=channel,
        number=number,
        purpose="code",
        values={"code": code},
        locale=account.locale,
        timezone=organization.timezone,
        useless_after=now + CODE_LASTS,
        sealing=sealing,
        now=now,
    )
    return consent


async def confirm(
    session: AsyncSession,
    account: CandidateAccount,
    channel: Channel,
    code: str,
    *,
    ip: str | None,
    user_agent: str | None,
    now: datetime,
) -> tuple[TextConsent, bool]:
    """The consent, and whether the code was right. A wrong one is counted, so the caller keeps
    the transaction: it must not be undone by an error."""
    consent = await _of(session, account.candidate_id, channel, lock=True)
    if (
        consent is None
        or consent.code_hash is None
        or consent.code_expires_at is None
        or consent.code_expires_at <= now
        or consent.code_attempts >= CODE_TRIES
    ):
        raise Invalid(
            "code-expired", "This code doesn't work any more. Ask for a new one", field="code"
        )
    if not hmac.compare_digest(consent.code_hash, _hash(consent, code.strip())):
        consent.code_attempts += 1
        await session.flush()
        return consent, False
    consent.number, consent.wording = consent.pending_number, consent.pending_wording
    consent.agreed_at, consent.locale = now, account.locale
    consent.stopped_at = consent.stopped_by = None
    _forget_code(consent)
    await session.flush()
    await _note(session, consent, "candidate.texts_agreed", account.id, ip, user_agent)
    return consent, True


def _forget_code(consent: TextConsent) -> None:
    consent.pending_number = consent.pending_wording = None
    consent.code_hash = consent.code_expires_at = None
    consent.code_attempts = 0


async def stop(
    session: AsyncSession,
    account: CandidateAccount,
    channel: Channel,
    *,
    ip: str | None,
    user_agent: str | None,
    now: datetime,
) -> None:
    consent = await _of(session, account.candidate_id, channel, lock=True)
    if consent is None:
        return
    _forget_code(consent)
    await _stop(session, [consent], "portal", now=now, actor_id=account.id, ip=ip, agent=user_agent)


async def stop_number(
    session: AsyncSession, channel: Channel, number: str, by: StoppedBy, *, now: datetime
) -> int:
    """Everybody of this organisation with this number: a number has one owner. Who answers a code
    they didn't ask for with STOP ends that too."""
    for waiting in await session.scalars(
        select(TextConsent)
        .where(TextConsent.channel == channel, TextConsent.pending_number == number)
        .order_by(TextConsent.id)
        .with_for_update()
    ):
        _forget_code(waiting)
    rows = (
        await session.scalars(
            select(TextConsent)
            .where(TextConsent.channel == channel, TextConsent.number == number)
            .order_by(TextConsent.id)
            .with_for_update()
        )
    ).all()
    return await _stop(session, rows, by, now=now)


async def _stop(
    session: AsyncSession,
    rows: Sequence[TextConsent],
    by: StoppedBy,
    *,
    now: datetime,
    actor_id: UUID | None = None,
    ip: str | None = None,
    agent: str | None = None,
) -> int:
    stopped = 0
    for consent in rows:
        await session.execute(
            update(TextMessage)
            .where(
                TextMessage.candidate_id == consent.candidate_id,
                TextMessage.channel == consent.channel,
                TextMessage.status == "waiting",
            )
            .values(status="skipped", reason="stopped", sealed=None, settled_at=now)
        )
        if not consent.active:
            continue
        consent.stopped_at, consent.stopped_by = now, by
        stopped += 1
        await _note(session, consent, "candidate.texts_stopped", actor_id, ip, agent)
    await session.flush()
    return stopped


async def _note(
    session: AsyncSession,
    consent: TextConsent,
    action: str,
    actor_id: UUID | None,
    ip: str | None,
    agent: str | None,
) -> None:
    details = {"channel": consent.channel}
    if consent.stopped_by:
        details["by"] = consent.stopped_by
    await _audit.append(
        session,
        consent.organization_id,
        AuditEntry(
            action=action,
            resource_type="candidate",
            resource_id=str(consent.candidate_id),
            actor_type="candidate" if actor_id else "system",
            actor_id=str(actor_id) if actor_id else None,
            ip=ip,
            user_agent=agent,
            details=details,
        ),
    )
