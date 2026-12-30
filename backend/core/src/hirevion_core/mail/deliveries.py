"""What became of an email (Q44; ADR-0121), and the addresses that get no more.

Every queued email has a `mail_deliveries` row with the outbox event's id. The mail consumer
writes that it went out, was refused or was given up on; the mail provider's reports and bounce
messages (`mail.events`) say the rest. An event may come late, twice or in the wrong order:

- `delivered` never undoes a bounce, because some servers take an email and return it later.
- A permanent bounce blocks the address: nothing more is sent to it until someone corrects or
  clears it. Someone who marked an email as spam, or asked for no more, gets no more messages
  from recruiters; an interview's own emails still reach them.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import delete, exists, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.db.session import Database
from hirevion_core.models import MailBlock, MailDelivery

log = logging.getLogger(__name__)

DETAIL_MAX = 500
_REFERENCE = re.compile(r"(?<![0-9a-f])([0-9a-f]{32})-([0-9a-f]{32})(?![0-9a-f])")

EventKind = Literal["delivered", "bounced", "delayed", "complaint", "unsubscribed"]


@dataclass(frozen=True, slots=True)
class DeliveryEvent:
    """What a provider or a mail server reports about one email, whoever reports it."""

    kind: EventKind
    reference: str | None = None
    """The text our own reference is in: a header, a tag or the Message-ID."""
    provider_id: str | None = None
    recipient: str | None = None
    permanent: bool = False
    detail: str | None = None


def reference(organization_id: UUID, delivery_id: UUID) -> str:
    """How an email names itself in its headers, so a report can be matched to it."""
    return f"{organization_id.hex}-{delivery_id.hex}"


def parse_reference(value: str | None) -> tuple[UUID, UUID] | None:
    found = _REFERENCE.search(value.lower()) if value else None
    return (UUID(found[1]), UUID(found[2])) if found else None


# RFC 3463: no such person or place, moved away without a new address, or switched off. Other
# refusals are about the text, the sender, a full mailbox or the server's own rules (5.1.7 and
# 5.1.8 are about us), and may be different next time.
_NOBODY = re.compile(r"\b5\.(?:1\.(?:1|2|3|6|10)|2\.1)\b")
_ENHANCED = re.compile(r"\b[245]\.\d{1,3}\.\d{1,3}\b")
_BARE = re.compile(r"^\s*(?:550|551|553)\b")
_RULES = re.compile(r"relay|spam|block|polic|reputation|listed|denied|authenticat", re.IGNORECASE)


def nobody_there(said: str) -> bool:
    """Whether a server's refusal means that the address itself doesn't exist."""
    if _ENHANCED.search(said):
        return _NOBODY.search(said) is not None
    return _BARE.match(said) is not None and _RULES.search(said) is None


def short(detail: str | None) -> str | None:
    return " ".join((detail or "").split())[:DETAIL_MAX] or None


async def block(
    session: AsyncSession,
    organization_id: UUID,
    address: str,
    reason: str,
    *,
    candidate_id: UUID | None = None,
    detail: str | None = None,
) -> None:
    await session.execute(
        insert(MailBlock)
        .values(
            organization_id=organization_id,
            address=address,
            reason=reason,
            candidate_id=candidate_id,
            detail=short(detail),
        )
        .on_conflict_do_nothing()
    )


async def unblock(session: AsyncSession, address: str, reasons: tuple[str, ...]) -> bool:
    """Clears the address; whether there was anything to clear."""
    gone = await session.scalars(
        delete(MailBlock)
        .where(MailBlock.address == address, MailBlock.reason.in_(reasons))
        .returning(MailBlock.id)
    )
    return bool(gone.all())


async def undeliverable(session: AsyncSession, address: str) -> bool:
    return bool(
        await session.scalar(
            select(exists().where(MailBlock.address == address, MailBlock.reason == "bounced"))
        )
    )


async def _found(db: Database, event: DeliveryEvent) -> tuple[UUID, UUID] | None:
    known = parse_reference(event.reference)
    if known is not None or not event.provider_id:
        return known
    async with db.unscoped() as session:
        row = (
            await session.execute(
                text("SELECT * FROM mail_delivery_by_provider_id(:id)"), {"id": event.provider_id}
            )
        ).first()
    return (row.organization_id, row.delivery_id) if row else None


async def apply(db: Database, event: DeliveryEvent, *, now: datetime | None = None) -> bool:
    """Records the event; False when it is about no email of ours."""
    found = await _found(db, event)
    if found is None:
        return False
    organization_id, delivery_id = found
    moment = now or datetime.now(UTC)
    async with db.tenant(organization_id) as session:
        row = await session.get(MailDelivery, delivery_id, with_for_update=True)
        if row is None:
            return False
        if event.recipient and event.recipient.strip().casefold() != row.address.casefold():
            # A forwarded copy's report, or a made-up one: it says nothing about our recipient.
            return False
        if event.kind == "delivered":
            if row.status in ("waiting", "sent"):
                row.status, row.settled_at, row.detail = "delivered", moment, None
        elif event.kind == "delayed":
            if row.status in ("waiting", "sent"):
                row.detail = short(event.detail)
        elif event.kind == "bounced":
            await bounced(session, row, event.detail, permanent=event.permanent, now=moment)
        else:
            await block(
                session,
                organization_id,
                row.address,
                event.kind,
                candidate_id=row.candidate_id,
                detail=event.detail,
            )
    return True


async def bounced(
    session: AsyncSession, row: MailDelivery, detail: str | None, *, permanent: bool, now: datetime
) -> None:
    row.status = "bounced"
    row.permanent = row.permanent or permanent
    row.settled_at = row.settled_at or now
    row.detail = short(detail)
    if permanent:
        await block(
            session,
            row.organization_id,
            row.address,
            "bounced",
            candidate_id=row.candidate_id,
            detail=detail,
        )
        if row.candidate_id is not None:
            # Here and not above: it needs the models of everything, this module those of email.
            from hirevion_core.notifications.events import email_bounced

            await email_bounced(session, row.organization_id, row.candidate_id, now=now)
