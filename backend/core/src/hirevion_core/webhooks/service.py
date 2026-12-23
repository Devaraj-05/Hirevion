"""The addresses: adding, changing, turning off, a new secret, and sending an event again.

Only `admin.webhooks.manage` may (the API checks). Everything here is audited with the address's
host alone, since the rest of a URL may hold a token. The signing secret is sealed under
`HV_INTEGRATIONS_KEY` and shown once."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound, Unavailable
from hirevion_core.integrations.crypto import IntegrationSettings, open_sealed, seal
from hirevion_core.integrations.model import AdapterError
from hirevion_core.integrations.net import check_reachable_publicly, check_shape
from hirevion_core.models import WebhookDelivery, WebhookEndpoint
from hirevion_core.webhooks.events import EVENTS, TEST_EVENT
from hirevion_core.webhooks.signing import new_secret

MAX_ENDPOINTS = 20
MAX_URL = 2000
MAX_OVERLAP_HOURS = 168
UNSET: Any = object()


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""


def describe(row: WebhookEndpoint, *, now: datetime | None = None) -> dict[str, Any]:
    until = row.previous_secret_until
    return {
        "id": row.id,
        "name": row.name,
        "url": row.url,
        "events": [event for event in EVENTS if event in row.events],
        "enabled": row.enabled,
        "stopped_at": row.stopped_at,
        "stopped_because": row.stopped_because,
        "failing_since": row.failing_since,
        "last_success_at": row.last_success_at,
        "previous_secret_until": until if until and until > (now or datetime.now(UTC)) else None,
        "created_at": row.created_at,
    }


def _name(name: str) -> str:
    clean = name.strip()
    if not 1 <= len(clean) <= 80:
        raise Invalid("name", "Give a name of 1 to 80 characters", field="name")
    return clean


def _events(events: list[str]) -> list[str]:
    unknown = sorted(set(events) - set(EVENTS))
    if unknown:
        raise Invalid("webhook-event", f"There is no event {unknown[0]}", field="events")
    if not events:
        raise Invalid("webhook-events", "Choose at least one event", field="events")
    return [event for event in EVENTS if event in events]


async def _address(settings: IntegrationSettings, url: str) -> str:
    clean = url.strip()
    allow_private = settings.integrations_allow_private
    try:
        if len(clean) > MAX_URL:
            raise AdapterError("The address is too long", "address")
        check_shape(clean, allow_private=allow_private, query=True)
    except AdapterError as error:
        raise Invalid(
            "webhook-address",
            "Give a whole https:// address, without a user name or password in it",
            field="url",
        ) from error
    try:
        await check_reachable_publicly(clean, allow_private=allow_private)
    except AdapterError as error:
        raise Invalid(
            "webhook-host", "This address can't be found on the public internet", field="url"
        ) from error
    return clean


async def list_endpoints(session: AsyncSession) -> list[WebhookEndpoint]:
    return list(
        (
            await session.scalars(
                select(WebhookEndpoint).order_by(WebhookEndpoint.created_at, WebhookEndpoint.id)
            )
        ).all()
    )


async def get_endpoint(
    session: AsyncSession, endpoint_id: UUID, *, lock: bool = False
) -> WebhookEndpoint:
    row = await session.get(WebhookEndpoint, endpoint_id, with_for_update=lock)
    if row is None:
        raise NotFound("webhook-not-found", "No such webhook")
    return row


async def create_endpoint(
    session: AsyncSession,
    actor: Actor,
    settings: IntegrationSettings,
    *,
    name: str,
    url: str,
    events: list[str],
) -> tuple[WebhookEndpoint, str]:
    """The new address and its signing secret, which is shown this once."""
    fields = {"name": _name(name), "events": _events(events), "url": await _address(settings, url)}
    if (
        await session.scalar(select(func.count()).select_from(WebhookEndpoint)) or 0
    ) >= MAX_ENDPOINTS:
        raise Conflict("too-many-webhooks", f"There can be at most {MAX_ENDPOINTS} webhooks")
    row = WebhookEndpoint(
        organization_id=actor.organization_id, created_by=actor.user_id, enabled=True, **fields
    )
    session.add(row)
    await session.flush()
    secret = new_secret()
    row.sealed_secrets = seal(settings, row.id, {"secret": secret})
    await session.flush()
    await session.refresh(row)
    await record(
        session,
        actor,
        "webhook.created",
        "webhook",
        row.id,
        details={"name": row.name, "host": host_of(row.url), "events": row.events},
    )
    return row, secret


async def update_endpoint(
    session: AsyncSession,
    actor: Actor,
    settings: IntegrationSettings,
    endpoint_id: UUID,
    *,
    name: Any = UNSET,
    url: Any = UNSET,
    events: Any = UNSET,
    enabled: Any = UNSET,
) -> WebhookEndpoint:
    values: dict[str, Any] = {}
    if name is not UNSET:
        values["name"] = _name(name)
    if events is not UNSET:
        values["events"] = _events(events)
    if url is not UNSET:
        values["url"] = await _address(settings, url)
    if enabled is not UNSET:
        values["enabled"] = bool(enabled)
    row = await get_endpoint(session, endpoint_id, lock=True)
    changed = [key for key, value in values.items() if getattr(row, key) != value]
    for key in changed:
        setattr(row, key, values[key])
    if "enabled" in changed:
        # A person's word: what made us stop, and how long it had been failing, starts over.
        row.stopped_at = row.stopped_because = row.failing_since = None
    if changed:
        await session.flush()
        await record(
            session,
            actor,
            "webhook.changed",
            "webhook",
            row.id,
            details={
                "changed": changed,
                "enabled": row.enabled,
                "host": host_of(row.url),
                "events": row.events,
            },
        )
    return row


async def delete_endpoint(session: AsyncSession, actor: Actor, endpoint_id: UUID) -> None:
    """Its deliveries go with it (ON DELETE CASCADE)."""
    row = await get_endpoint(session, endpoint_id, lock=True)
    details = {"name": row.name, "host": host_of(row.url)}
    await session.delete(row)
    await session.flush()
    await record(session, actor, "webhook.removed", "webhook", endpoint_id, details=details)


async def change_secret(
    session: AsyncSession,
    actor: Actor,
    settings: IntegrationSettings,
    endpoint_id: UUID,
    *,
    overlap_hours: int,
    now: datetime | None = None,
) -> tuple[WebhookEndpoint, str]:
    """A new secret, shown this once. The one before it signs too for `overlap_hours`; none, when
    it has leaked."""
    if not 0 <= overlap_hours <= MAX_OVERLAP_HOURS:
        raise Invalid(
            "webhook-overlap",
            f"Keep the old secret for at most {MAX_OVERLAP_HOURS} hours",
            field="overlap_hours",
        )
    moment = now or datetime.now(UTC)
    row = await get_endpoint(session, endpoint_id, lock=True)
    secret = new_secret()
    kept = {"secret": secret}
    row.previous_secret_until = None
    if overlap_hours:
        try:
            old = open_sealed(settings, row.id, row.sealed_secrets).get("secret")
        except Unavailable as error:
            if error.code != "integration-credentials-unreadable":
                raise
            old = None  # sealed under an earlier key: nothing can sign with it any more
        if old:
            kept["previous"] = str(old)
            row.previous_secret_until = moment + timedelta(hours=overlap_hours)
    row.sealed_secrets = seal(settings, row.id, kept)
    await session.flush()
    await record(
        session,
        actor,
        "webhook.secret_changed",
        "webhook",
        row.id,
        details={"name": row.name, "overlap_hours": overlap_hours},
    )
    return row, secret


def signing_secrets(
    settings: IntegrationSettings, row: WebhookEndpoint, *, now: datetime
) -> list[str]:
    """What signs a request now: the secret and, while both are good, the one before it."""
    kept = open_sealed(settings, row.id, row.sealed_secrets)
    found = [str(kept["secret"])] if kept.get("secret") else []
    if kept.get("previous") and row.previous_secret_until and now < row.previous_secret_until:
        found.append(str(kept["previous"]))
    return found


async def send_again(
    session: AsyncSession,
    actor: Actor,
    endpoint_id: UUID,
    delivery_id: UUID,
    *,
    now: datetime | None = None,
) -> WebhookDelivery:
    """Sends an event once more, under its own id: a receiver that already has it can tell. One
    that still waits for its next try is tried now."""
    moment = now or datetime.now(UTC)
    endpoint = await get_endpoint(session, endpoint_id)
    row = await session.get(WebhookDelivery, delivery_id, with_for_update=True)
    if row is None or row.endpoint_id != endpoint.id:
        raise NotFound("delivery-not-found", "No such delivery")
    if row.event == TEST_EVENT:
        raise Invalid("webhook-test-event", "Send a new test event instead")
    if not endpoint.enabled:
        raise Conflict("webhook-off", "Turn this webhook on first")
    if row.status == "waiting":
        row.next_attempt_at = moment
        again = row
    else:
        again = WebhookDelivery(
            organization_id=row.organization_id,
            endpoint_id=row.endpoint_id,
            event_id=row.event_id,
            event=row.event,
            payload=row.payload,
            next_attempt_at=moment,
            sent_again_by=actor.user_id,
        )
        session.add(again)
    await session.flush()
    await session.refresh(again)
    await record(
        session,
        actor,
        "webhook.sent_again",
        "webhook",
        endpoint.id,
        details={"event": row.event, "event_id": str(row.event_id)},
    )
    return again
