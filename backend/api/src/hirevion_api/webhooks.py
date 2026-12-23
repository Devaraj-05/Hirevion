"""Settings → Webhooks (Q164; ADR-0127): `admin.webhooks.manage`.

Adding an address, changing or removing it and changing its secret need a confirmed password
(step-up), since they decide where the organisation's events go. A signing secret is shown once.
A test sends one event now and answers with what the receiver said; no transaction is held while
it answers. The guide for the receiving side is docs/api/webhooks.md."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.pagination import Page, PageParams, page_params, paginate
from hirevion_api.routing import api_router
from hirevion_core.access.errors import NotFound
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.models import WebhookDelivery, WebhookEndpoint
from hirevion_core.webhooks import delivery, service
from hirevion_core.webhooks.events import EVENTS

router = api_router(tags=["webhooks"])

Manages = Annotated[Principal, requires("admin.webhooks.manage")]
Pages = Annotated[PageParams, Depends(page_params)]
ManagesStepped = Annotated[Principal, requires("admin.webhooks.manage", step_up=True)]


class WebhookView(BaseModel):
    id: UUID
    name: str
    url: str
    events: list[str]
    enabled: bool
    stopped_at: datetime | None = Field(
        description="When we turned it off ourselves; null when it is on or a person did."
    )
    stopped_because: Literal["gone", "failing"] | None
    failing_since: datetime | None = Field(
        description="The first attempt that failed since one last arrived."
    )
    last_success_at: datetime | None
    previous_secret_until: datetime | None = Field(
        description="Until when the secret before the last change signs too."
    )
    created_at: datetime


class WebhookList(BaseModel):
    items: list[WebhookView]
    events: list[str] = Field(description="Every event there is, in the order they happen.")


class NewWebhook(BaseModel):
    name: str = Field(max_length=200)
    url: str = Field(max_length=4000)
    events: list[str] = Field(max_length=50)


class WebhookChanges(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    url: str | None = Field(default=None, max_length=4000)
    events: list[str] | None = Field(default=None, max_length=50)
    enabled: bool | None = None


class WebhookSecret(BaseModel):
    webhook: WebhookView
    secret: str = Field(description="What signs the requests. Shown only now.")


class NewWebhookSecret(BaseModel):
    overlap_hours: int = Field(
        default=24,
        ge=0,
        le=service.MAX_OVERLAP_HOURS,
        description="How long the old secret signs too; 0 when it has leaked.",
    )


class WebhookDeliveryView(BaseModel):
    id: UUID
    event_id: UUID = Field(description="What the receiver sees as `webhook-id`.")
    event: str
    status: Literal["waiting", "delivered", "failed"]
    attempts: int
    response_status: int | None
    problem: delivery.Problem | None = Field(
        description="What went wrong with the last attempt; null when it arrived or wasn't tried."
    )
    took_ms: int | None
    created_at: datetime
    last_attempt_at: datetime | None
    next_attempt_at: datetime | None = Field(description="Null once it is settled.")
    sent_again: bool = Field(description="A person sent it once more.")
    payload: dict[str, Any] = Field(description="The body, as it is sent.")


def _settings(request: Request) -> IntegrationSettings:
    settings: IntegrationSettings = request.app.state.integrations
    return settings


def _view(row: WebhookEndpoint) -> WebhookView:
    return WebhookView(**service.describe(row))


def _delivery(row: WebhookDelivery) -> WebhookDeliveryView:
    return WebhookDeliveryView(
        id=row.id,
        event_id=row.event_id,
        event=row.event,
        status=row.status,  # type: ignore[arg-type]
        attempts=row.attempts,
        response_status=row.response_status,
        problem=row.problem,  # type: ignore[arg-type]
        took_ms=row.took_ms,
        created_at=row.created_at,
        last_attempt_at=row.last_attempt_at,
        next_attempt_at=row.next_attempt_at if row.status == "waiting" else None,
        sent_again=row.sent_again_by is not None,
        payload=row.payload,
    )


@router.get("/organization/webhooks")
async def list_webhooks(request: Request, principal: Manages) -> WebhookList:
    async with own_tenant(request, principal) as session:
        rows = await service.list_endpoints(session)
    return WebhookList(items=[_view(row) for row in rows], events=list(EVENTS))


@router.post("/organization/webhooks", status_code=201)
async def create_webhook(
    body: NewWebhook, request: Request, principal: ManagesStepped
) -> WebhookSecret:
    async with own_tenant(request, principal) as session:
        row, secret = await service.create_endpoint(
            session,
            principal.actor(request),
            _settings(request),
            name=body.name,
            url=body.url,
            events=body.events,
        )
        return WebhookSecret(webhook=_view(row), secret=secret)


@router.patch("/organization/webhooks/{webhook_id}")
async def update_webhook(
    webhook_id: UUID, body: WebhookChanges, request: Request, principal: ManagesStepped
) -> WebhookView:
    # A field left out, or sent as null, is kept as it is.
    given = {
        name: getattr(body, name)
        for name in body.model_fields_set
        if getattr(body, name) is not None
    }
    async with own_tenant(request, principal) as session:
        row = await service.update_endpoint(
            session, principal.actor(request), _settings(request), webhook_id, **given
        )
        return _view(row)


@router.delete("/organization/webhooks/{webhook_id}", status_code=204)
async def delete_webhook(webhook_id: UUID, request: Request, principal: ManagesStepped) -> None:
    async with own_tenant(request, principal) as session:
        await service.delete_endpoint(session, principal.actor(request), webhook_id)


@router.post("/organization/webhooks/{webhook_id}/secret")
async def change_webhook_secret(
    webhook_id: UUID, body: NewWebhookSecret, request: Request, principal: ManagesStepped
) -> WebhookSecret:
    async with own_tenant(request, principal) as session:
        row, secret = await service.change_secret(
            session,
            principal.actor(request),
            _settings(request),
            webhook_id,
            overlap_hours=body.overlap_hours,
        )
        return WebhookSecret(webhook=_view(row), secret=secret)


@router.post("/organization/webhooks/{webhook_id}/test")
async def test_webhook(
    webhook_id: UUID, request: Request, principal: Manages
) -> WebhookDeliveryView:
    """Sends a `webhook.test` event now, once. It works for a webhook that is off too: it's how
    to see whether to turn it on."""
    settings = _settings(request)
    async with own_tenant(request, principal) as session:
        claimed = await delivery.start_test(
            session, principal.actor(request), settings, webhook_id, now=datetime.now(UTC)
        )
    transport = request.app.state.integration_transport
    async with delivery.new_client(settings, transport) as client:
        answer = await delivery.send(client, claimed, now=datetime.now(UTC))
    async with own_tenant(request, principal) as session:
        row = await delivery.settle(
            session, claimed.delivery_id, answer, load_mail_settings(), now=datetime.now(UTC)
        )
        if row is None:
            raise NotFound("webhook-not-found", "No such webhook")
        return _delivery(row)


@router.get("/organization/webhooks/{webhook_id}/deliveries")
async def list_webhook_deliveries(
    webhook_id: UUID,
    request: Request,
    principal: Manages,
    page: Pages,
    status: Literal["waiting", "delivered", "failed"] | None = None,
) -> Page[WebhookDeliveryView]:
    """What was sent, the latest first: 30 days of it."""
    async with own_tenant(request, principal) as session:
        await service.get_endpoint(session, webhook_id)
        chosen = select(WebhookDelivery).where(WebhookDelivery.endpoint_id == webhook_id)
        if status is not None:
            chosen = chosen.where(WebhookDelivery.status == status)
        rows, next_cursor = await paginate(
            session,
            chosen,
            order_by=(WebhookDelivery.created_at, WebhookDelivery.id),
            descending=True,
            params=page,
        )
        return Page(items=[_delivery(row) for row in rows], next_cursor=next_cursor)


@router.post("/organization/webhooks/{webhook_id}/deliveries/{delivery_id}/again")
async def send_webhook_again(
    webhook_id: UUID, delivery_id: UUID, request: Request, principal: Manages
) -> WebhookDeliveryView:
    """Sends the event once more, with its own id; one still waiting is tried now. It goes out
    within seconds: see the list for the answer."""
    async with own_tenant(request, principal) as session:
        row = await service.send_again(session, principal.actor(request), webhook_id, delivery_id)
        return _delivery(row)
