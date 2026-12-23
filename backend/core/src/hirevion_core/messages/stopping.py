"""The link in each message with which a candidate stops them (ADR-0121).

It names the person and the organisation, signed, and holds no address: nobody can make one for
somebody else, and a log that keeps it says nothing. It works without signing in, as mail programs'
own "unsubscribe" button needs it to.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import NotFound
from hirevion_core.branding import brand
from hirevion_core.mail.deliveries import block, unblock
from hirevion_core.mail.sealing import mail_key
from hirevion_core.mail.settings import MailSettings
from hirevion_core.models import Candidate, MailBlock

_PURPOSE = b"stop-messages:"
_TAG = 16


@dataclass(frozen=True, slots=True)
class Preference:
    company: str
    stopped: bool


def _tag(settings: MailSettings, named: bytes) -> bytes:
    return hmac.new(mail_key(settings), _PURPOSE + named, hashlib.sha256).digest()[:_TAG]


def token(settings: MailSettings, organization_id: UUID, candidate_id: UUID) -> str:
    named = organization_id.bytes + candidate_id.bytes
    return base64.urlsafe_b64encode(named + _tag(settings, named)).decode("ascii").rstrip("=")


def read(settings: MailSettings, value: str) -> tuple[UUID, UUID]:
    """The organisation and the candidate the link is for; `NotFound` for one we didn't make."""
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    named, tag = raw[:32], raw[32:]
    if len(raw) != 32 + _TAG or not hmac.compare_digest(tag, _tag(settings, named)):
        raise NotFound("link-not-found", "This link isn't valid")
    return UUID(bytes=named[:16]), UUID(bytes=named[16:])


async def preference(session: AsyncSession, candidate_id: UUID) -> Preference:
    candidate = await _candidate(session, candidate_id)
    stopped = await session.scalar(
        select(
            exists().where(
                MailBlock.address == candidate.email,
                MailBlock.reason.in_(("unsubscribed", "complaint")),
            )
        )
    )
    return Preference((await brand(session, candidate.organization_id)).name, bool(stopped))


async def stop(session: AsyncSession, candidate_id: UUID) -> Preference:
    candidate = await _candidate(session, candidate_id)
    if candidate.email:
        await block(
            session,
            candidate.organization_id,
            candidate.email,
            "unsubscribed",
            candidate_id=candidate.id,
        )
    return await preference(session, candidate_id)


async def resume(session: AsyncSession, candidate_id: UUID) -> Preference:
    """The person wants them again: only they can say so."""
    candidate = await _candidate(session, candidate_id)
    if candidate.email:
        await unblock(session, candidate.email, ("unsubscribed", "complaint"))
    return await preference(session, candidate_id)


async def _candidate(session: AsyncSession, candidate_id: UUID) -> Candidate:
    candidate = await session.get(Candidate, candidate_id)
    if candidate is None:
        raise NotFound("link-not-found", "This link isn't valid")
    return candidate
