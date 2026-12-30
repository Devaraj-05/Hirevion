"""Telling a person from a program that fills in forms, without anybody else's help.

No tracker, no puzzle and no request to another company. What is checked, in order:

1. **A field people don't see.** A program that fills in everything fills it in too. It is told the
   same as everyone else, and nothing is kept.
2. **The page's own ticket.** Each page carries one, signed for this job and this moment: a form
   can't be sent without opening the page, sooner than a person could, days later, or twice.
3. **A little work for the sender's computer** (`WORK_BITS`), about a second in the background
   while the person types. A program that wants to send thousands pays it thousands of times.
   Someone whose browser runs no scripts can't do it: their application is taken as well, but fewer
   of those are taken from one address.

The limits per address, per network and per mailbox are the API's (`careers/routes.py`).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import ipaddress
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from redis.asyncio import Redis

from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.mail.sealing import mail_key
from hirevion_core.mail.settings import MailSettings

LEAST_SECONDS = 3
TICKET_HOURS = 24
WORK_BITS = 16
_PURPOSE = b"careers-form:v1:"
_NONCE, _TAG = 12, 16
_LENGTH = 8 + _NONCE + 16 + _TAG
_USED = "hv:careers:form:"
_SOLUTION_MAX = 20


@dataclass(frozen=True, slots=True)
class Ticket:
    issued_at: datetime
    nonce: str


def _tag(settings: MailSettings, body: bytes) -> bytes:
    return hmac.new(mail_key(settings), _PURPOSE + body, hashlib.sha256).digest()[:_TAG]


def issue(settings: MailSettings, job_id: UUID, now: datetime) -> str:
    body = int(now.timestamp() * 1000).to_bytes(8, "big") + os.urandom(_NONCE) + job_id.bytes
    return base64.urlsafe_b64encode(body + _tag(settings, body)).decode("ascii").rstrip("=")


def _stale() -> Invalid:
    return Invalid("form-stale", "Reload the page and send the form again", field="ticket")


def read(settings: MailSettings, ticket: str, job_id: UUID, now: datetime) -> Ticket:
    """The ticket, when we made it for this job and it is neither too new nor too old."""
    try:
        raw = base64.b64decode(ticket + "=" * (-len(ticket) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise _stale() from None
    body, tag = raw[:-_TAG], raw[-_TAG:]
    if (
        len(raw) != _LENGTH
        or not hmac.compare_digest(tag, _tag(settings, body))
        or body[8 + _NONCE :] != job_id.bytes
    ):
        raise _stale()
    issued = datetime.fromtimestamp(int.from_bytes(body[:8], "big") / 1000, tz=now.tzinfo)
    if now - issued > timedelta(hours=TICKET_HOURS) or issued - now > timedelta(minutes=5):
        raise _stale()
    if now - issued < timedelta(seconds=LEAST_SECONDS):
        raise Conflict("form-too-fast", "That was quick. Check the form and send it again")
    return Ticket(issued, body[8 : 8 + _NONCE].hex())


def worked(ticket: str, solution: str, bits: int = WORK_BITS) -> bool:
    """Whether `solution` makes the ticket's hash start with `bits` zero bits."""
    if (
        not solution
        or len(solution) > _SOLUTION_MAX
        or not (solution.isascii() and solution.isdigit())
    ):
        return False
    digest = hashlib.sha256(f"{ticket}:{solution}".encode("ascii", "replace")).digest()
    return int.from_bytes(digest, "big") >> (256 - bits) == 0


async def use(redis: Redis, ticket: Ticket, content: str) -> bool:
    """Takes the ticket for a form saying `content` (a digest); False when that very form was sent
    before (a second press, a retry). A used ticket with other content is someone who went back to
    correct something: they are asked for a new one, or their correction would be lost."""
    key = _USED + ticket.nonce
    if await redis.set(key, content, nx=True, ex=TICKET_HOURS * 3600):
        return True
    before = await redis.get(key)
    if (before.decode() if isinstance(before, bytes) else before) != content:
        raise _stale()
    return False


async def give_back(redis: Redis, ticket: Ticket) -> None:
    """The application couldn't be kept: the same form may be sent again."""
    await redis.delete(_USED + ticket.nonce)


def network(address: str) -> str:
    """The network an address belongs to: a /24, or a /48 for IPv6."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return address
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        parsed = parsed.ipv4_mapped
    prefix = 24 if parsed.version == 4 else 48
    return str(ipaddress.ip_network(f"{parsed}/{prefix}", strict=False))
