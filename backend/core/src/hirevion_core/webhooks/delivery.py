"""Sending the events (Q164; ADR-0127).

- **Claiming:** `scheduler_due_webhooks` lists what is due in every organisation. Each is claimed
  under a row lock in its own tenant's transaction, which counts the attempt and gives the sender
  `LEASE` to come back; no transaction is open while another company's system answers. A worker
  that dies in between leaves the event to be tried again: receivers may get one twice, with the
  same `webhook-id`.
- **Answers:** 2xx is delivered. Anything else, redirects included, is tried again after `DELAYS`,
  or later if the receiver asks for that. What the receiver writes in its answer isn't read.
- **Giving up:** 410 Gone turns the address off at once. An event that failed every time, with
  nothing delivered in between for `STOP_AFTER`, turns it off too. The administrators are told by
  email, and nothing more is written down for it until someone turns it on again.
- **Where to:** HTTPS to public addresses only, checked again at each connection (`net.py`)."""

from __future__ import annotations

import asyncio
import logging
import random
import ssl
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Literal
from uuid import UUID

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Unavailable
from hirevion_core.audit import AuditEntry, AuditService, canonical_json
from hirevion_core.db.session import Database
from hirevion_core.ids import uuid7
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.integrations.model import AdapterError
from hirevion_core.integrations.net import public_transport
from hirevion_core.mail.sender import queue_mail
from hirevion_core.mail.settings import MailSettings
from hirevion_core.models import Role, User, UserRole, WebhookDelivery, WebhookEndpoint
from hirevion_core.notifications.events import connection_failing
from hirevion_core.webhooks import signing
from hirevion_core.webhooks.events import TEST_EVENT, envelope
from hirevion_core.webhooks.service import get_endpoint, host_of, signing_secrets

log = logging.getLogger(__name__)

Problem = Literal[
    "refused",  # an answer that isn't a 2xx
    "redirect",
    "gone",
    "timeout",
    "address",  # can't be found, or isn't a public one
    "certificate",
    "connection",
    "secret",  # ours can't be read: the server's key changed
]
DELAYS: tuple[timedelta, ...] = (
    timedelta(seconds=30),
    timedelta(minutes=5),
    timedelta(minutes=30),
    timedelta(hours=2),
    timedelta(hours=5),
    timedelta(hours=10),
    timedelta(hours=24),
)
"""After each failed attempt; the one after the last is not made: 8 tries in 42 hours."""
STOP_AFTER = timedelta(hours=24)
LONGEST_WAIT = timedelta(hours=24)
ANSWER_SECONDS = 15.0
CONNECT_SECONDS = 10.0
LEASE = timedelta(seconds=90)
EVERY_SECONDS = 5
BATCH = 200
EACH = 10
"""How many of one address's events a round takes, so a slow one leaves room for the others."""
AT_ONCE = 8
ADMINS_TOLD = 5
AGENT = "Hirevion-Webhooks/1"

_audit = AuditService()


@dataclass(frozen=True, slots=True)
class Request:
    """A claimed delivery: all that's needed to send it, without the database."""

    organization_id: UUID
    delivery_id: UUID
    url: str
    event_id: UUID
    body: bytes
    secrets: Sequence[str]


@dataclass(frozen=True, slots=True)
class Answer:
    problem: Problem | None
    status: int | None = None
    took_ms: int = 0
    wait: timedelta | None = None
    """How long the receiver asks us to wait."""


def new_client(
    settings: IntegrationSettings, transport: httpx.AsyncBaseTransport | None = None
) -> httpx.AsyncClient:
    private = settings.integrations_allow_private
    return httpx.AsyncClient(
        timeout=httpx.Timeout(ANSWER_SECONDS, connect=CONNECT_SECONDS),
        follow_redirects=False,
        transport=transport or (None if private else public_transport()),
        trust_env=False,
        headers={"user-agent": AGENT, "content-type": "application/json"},
    )


def _why(error: BaseException) -> Problem:
    seen: BaseException | None = error
    while seen is not None:
        if isinstance(seen, ssl.SSLError):
            return "certificate"
        if isinstance(seen, AdapterError):
            return "address"
        seen = seen.__cause__ or seen.__context__
    return "connection"


def _asked_to_wait(value: str | None, now: datetime) -> timedelta | None:
    """`Retry-After`: seconds, or a date."""
    if not value:
        return None
    if value.isascii() and value.isdigit():
        # Longer than anyone could mean, and than a timedelta can hold.
        return LONGEST_WAIT if len(value) > 6 else min(timedelta(seconds=int(value)), LONGEST_WAIT)
    try:
        when = parsedate_to_datetime(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return min(max(when - now, timedelta(0)), LONGEST_WAIT)


async def send(client: httpx.AsyncClient, request: Request, *, now: datetime) -> Answer:
    """One attempt. It never raises for what the other side does."""
    if not request.secrets:
        return Answer("secret")
    started = time.monotonic()
    status: int | None = None
    wait: timedelta | None = None
    problem: Problem | None
    try:
        async with (
            asyncio.timeout(CONNECT_SECONDS + ANSWER_SECONDS),
            client.stream(
                "POST",
                request.url,
                content=request.body,
                headers=signing.headers(
                    request.secrets, str(request.event_id), request.body, now=now
                ),
            ) as response,
        ):
            status = response.status_code
            if status in (429, 503):
                wait = _asked_to_wait(response.headers.get("retry-after"), now)
    except (TimeoutError, httpx.TimeoutException):
        problem = "timeout"
    except (httpx.HTTPError, httpx.InvalidURL, OSError) as error:
        problem = _why(error)
    else:
        if 200 <= status < 300:
            problem = None
        elif 300 <= status < 400:
            problem = "redirect"
        else:
            problem = "gone" if status == 410 else "refused"
    return Answer(problem, status, int((time.monotonic() - started) * 1000), wait)


def _request(
    settings: IntegrationSettings,
    endpoint: WebhookEndpoint,
    delivery: WebhookDelivery,
    *,
    now: datetime,
) -> Request:
    try:
        secrets = signing_secrets(settings, endpoint, now=now)
    except Unavailable as error:
        log.error("Webhook %s can't be signed: %s", endpoint.id, error.title)
        secrets = []
    return Request(
        organization_id=delivery.organization_id,
        delivery_id=delivery.id,
        url=endpoint.url,
        event_id=delivery.event_id,
        body=canonical_json(delivery.payload),
        secrets=secrets,
    )


async def claim(
    session: AsyncSession, settings: IntegrationSettings, delivery_id: UUID, *, now: datetime
) -> Request | None:
    """None when another worker has it, or it is no longer due."""
    delivery = await session.scalar(
        select(WebhookDelivery)
        .where(
            WebhookDelivery.id == delivery_id,
            WebhookDelivery.status == "waiting",
            WebhookDelivery.next_attempt_at <= now,
        )
        .with_for_update(skip_locked=True)
    )
    if delivery is None:
        return None
    endpoint = await get_endpoint(session, delivery.endpoint_id)
    if not endpoint.enabled:
        return None
    delivery.attempts += 1
    delivery.last_attempt_at = now
    delivery.next_attempt_at = now + LEASE
    await session.flush()
    return _request(settings, endpoint, delivery, now=now)


async def start_test(
    session: AsyncSession,
    actor: Actor,
    settings: IntegrationSettings,
    endpoint_id: UUID,
    *,
    now: datetime,
) -> Request:
    """A test event, claimed already. It works for an address that is off, and is tried once."""
    endpoint = await get_endpoint(session, endpoint_id)
    delivery = WebhookDelivery(
        organization_id=endpoint.organization_id,
        endpoint_id=endpoint.id,
        event_id=uuid7(),
        event=TEST_EVENT,
        payload=envelope(TEST_EVENT, {"webhook_id": str(endpoint.id)}, now=now),
        attempts=1,
        last_attempt_at=now,
        next_attempt_at=now + LEASE,
    )
    session.add(delivery)
    await session.flush()
    await _note(
        session,
        endpoint,
        "webhook.tested",
        actor_type="user",
        actor_id=str(actor.user_id),
        ip=actor.ip,
        user_agent=actor.user_agent,
    )
    return _request(settings, endpoint, delivery, now=now)


async def _note(session: AsyncSession, endpoint: WebhookEndpoint, action: str, **who: Any) -> None:
    details = {"name": endpoint.name, "host": host_of(endpoint.url)}
    if endpoint.stopped_because:
        details["because"] = endpoint.stopped_because
    await _audit.append(
        session,
        endpoint.organization_id,
        AuditEntry(
            action=action,
            resource_type="webhook",
            resource_id=str(endpoint.id),
            details=details,
            **who,
        ),
    )


async def _administrators(session: AsyncSession, endpoint: WebhookEndpoint) -> list[User]:
    """Whoever added the address, and some of the organisation's administrators."""
    admins = (
        await session.scalars(
            select(User)
            .join(UserRole, UserRole.user_id == User.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.key == "org_admin", User.status == "active")
            .order_by(User.id != endpoint.created_by, User.created_at)
            .limit(ADMINS_TOLD)
        )
    ).all()
    return list({user.id: user for user in admins}.values())


async def _stop(
    session: AsyncSession,
    endpoint: WebhookEndpoint,
    because: Literal["gone", "failing"],
    mail: MailSettings,
    *,
    now: datetime,
) -> None:
    endpoint.enabled = False
    endpoint.stopped_at, endpoint.stopped_because = now, because
    await session.flush()
    await _note(session, endpoint, "webhook.stopped", actor_type="system", actor_id="webhooks")
    people = await _administrators(session, endpoint)
    if not people:
        log.warning("Webhook %s was turned off and there is nobody to tell", endpoint.id)
    emailed = await connection_failing(
        session,
        endpoint.organization_id,
        "webhook",
        endpoint.id,
        endpoint.name,
        [person.id for person in people],
        own_email=True,
    )
    for person in people:
        if person.id not in emailed:
            continue
        await queue_mail(
            session,
            organization_id=endpoint.organization_id,
            template="webhook_stopped",
            to=person.email,
            locale=person.locale,
            context={
                "name": endpoint.name,
                "host": host_of(endpoint.url),
                "because": because,
                "link": f"{mail.web_origin.rstrip('/')}/settings/webhooks",
            },
            settings=mail,
        )


async def settle(
    session: AsyncSession,
    delivery_id: UUID,
    answer: Answer,
    mail: MailSettings,
    *,
    now: datetime,
) -> WebhookDelivery | None:
    """Writes down what came of an attempt. None when the address was removed meanwhile."""
    delivery = await session.get(WebhookDelivery, delivery_id, with_for_update=True)
    if delivery is None:
        return None
    delivery.response_status, delivery.took_ms = answer.status, answer.took_ms
    delivery.problem = answer.problem
    endpoint = await get_endpoint(session, delivery.endpoint_id, lock=True)
    test = delivery.event == TEST_EVENT
    if answer.problem is None:
        delivery.status = "delivered"
        if not test:
            endpoint.failing_since, endpoint.last_success_at = None, now
        await session.flush()
        return delivery
    last = test or answer.problem == "gone" or delivery.attempts > len(DELAYS)
    if last:
        delivery.status = "failed"
    else:
        # Spread out, so events that failed together don't all come back together.
        delay = DELAYS[delivery.attempts - 1] * random.uniform(0.9, 1.1)  # noqa: S311
        delivery.next_attempt_at = now + max(delay, answer.wait or timedelta(0))
    if test:
        await session.flush()
        return delivery
    if endpoint.failing_since is None:
        endpoint.failing_since = now
    if endpoint.enabled:
        if answer.problem == "gone":
            await _stop(session, endpoint, "gone", mail, now=now)
        elif last and now - endpoint.failing_since >= STOP_AFTER:
            await _stop(session, endpoint, "failing", mail, now=now)
    await session.flush()
    return delivery


class WebhookWorker:
    def __init__(
        self,
        db: Database,
        mail: MailSettings,
        settings: IntegrationSettings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._db, self._mail = db, mail
        self._settings = settings or IntegrationSettings()
        self._transport = transport

    async def _deliver(
        self,
        client: httpx.AsyncClient,
        turn: asyncio.Semaphore,
        organization_id: UUID,
        delivery_id: UUID,
        now: datetime | None,
    ) -> bool:
        async with turn:
            try:
                started = now or datetime.now(UTC)
                async with self._db.tenant(organization_id) as session:
                    request = await claim(session, self._settings, delivery_id, now=started)
                if request is None:
                    return False
                answer = await send(client, request, now=started)
                async with self._db.tenant(organization_id) as session:
                    await settle(
                        session, delivery_id, answer, self._mail, now=now or datetime.now(UTC)
                    )
                return True
            except Exception:
                # One that can't be handled must not hold up the others; its lease runs out.
                log.exception("Webhook delivery %s failed; trying again", delivery_id)
                return False

    async def run_once(self, now: datetime | None = None) -> int:
        """How many were tried."""
        async with self._db.unscoped() as session:
            due = (
                await session.execute(
                    text("SELECT * FROM scheduler_due_webhooks(:now, :limit, :each)"),
                    {"now": now or datetime.now(UTC), "limit": BATCH, "each": EACH},
                )
            ).all()
        if not due:
            return 0
        turn = asyncio.Semaphore(AT_ONCE)
        async with new_client(self._settings, self._transport) as client:
            tried = await asyncio.gather(
                *(
                    self._deliver(client, turn, row.organization_id, row.delivery_id, now)
                    for row in due
                )
            )
        return sum(tried)

    async def run_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                while await self.run_once() and not stop.is_set():
                    pass
            except Exception:
                log.exception("Looking for webhooks to send failed; trying again")
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), EVERY_SECONDS)
