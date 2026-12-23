"""Webhooks over HTTP (Q164; ADR-0127): secrets are shown once, each organisation sees its own,
a test sends one event now, and the log tells what became of each."""

from __future__ import annotations

import base64
import json
import os
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.session import Database
from hirevion_core.ids import uuid7
from hirevion_core.integrations.crypto import IntegrationSettings
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.webhooks import signing
from hirevion_core.webhooks.delivery import WebhookWorker
from hirevion_core.webhooks.events import EVENTS, announce

pytestmark = pytest.mark.db

ROOT = "/api/v1/organization/webhooks"
URL = "https://hooks.acme.example/in?token=abc"


class Receiver:
    def __init__(self) -> None:
        self.got: list[httpx.Request] = []
        self.status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.got.append(request)
        return httpx.Response(self.status, text="thank you")


@pytest.fixture
def receiver(api: FastAPI) -> Receiver:
    found = Receiver()
    api.state.integrations = IntegrationSettings.model_validate(
        {
            "integrations_key": base64.b64encode(os.urandom(32)).decode(),
            # The address isn't looked up; what may be reached is tested in test_webhooks.py.
            "integrations_allow_private": True,
        }
    )
    api.state.integration_transport = httpx.MockTransport(found)
    return found


@pytest.fixture
async def org(make_organization) -> UUID:  # type: ignore[no-untyped-def]
    return await make_organization("Acme")


@pytest.fixture
async def admin(signed_in, make_user, org: UUID) -> AsyncClient:  # type: ignore[no-untyped-def]
    return await signed_in(org, await make_user(org, roles=["org_admin"]))  # type: ignore[no-any-return]


async def added(admin: AsyncClient, **changes: Any) -> dict[str, Any]:
    response = await admin.post(
        ROOT, json={"name": "Payroll", "url": URL, "events": ["report.ready"], **changes}
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_the_secret_is_shown_once_and_sealed(
    admin: AsyncClient, receiver: Receiver, admin_engine: AsyncEngine, audit_count: Any, org: UUID
) -> None:
    created = await added(admin)
    secret, webhook = created["secret"], created["webhook"]
    assert secret.startswith("whsec_") and webhook["enabled"] is True
    listed = (await admin.get(ROOT)).json()
    assert listed["events"] == list(EVENTS)
    assert [one["id"] for one in listed["items"]] == [webhook["id"]]
    assert "secret" not in listed["items"][0] and secret not in json.dumps(listed)
    async with admin_engine.connect() as conn:
        sealed = await conn.scalar(
            text("SELECT sealed_secrets FROM webhook_endpoints WHERE id = :i"),
            {"i": webhook["id"]},
        )
        written = (
            await conn.execute(
                text("SELECT details FROM audit_logs WHERE organization_id = :o"), {"o": org}
            )
        ).all()
    assert secret.encode() not in bytes(sealed)
    assert "token=abc" not in str(written) and secret not in str(written)
    assert await audit_count(org, "webhook.created") == 1

    changed = await admin.post(f"{ROOT}/{webhook['id']}/secret", json={"overlap_hours": 24})
    assert changed.status_code == 200 and changed.json()["secret"] != secret
    assert changed.json()["webhook"]["previous_secret_until"] is not None
    leaked = await admin.post(f"{ROOT}/{webhook['id']}/secret", json={"overlap_hours": 0})
    assert leaked.json()["webhook"]["previous_secret_until"] is None


async def test_a_test_event_is_sent_now_and_says_what_came_back(
    admin: AsyncClient, receiver: Receiver
) -> None:
    created = await added(admin)
    where = f"{ROOT}/{created['webhook']['id']}"
    await admin.patch(where, json={"enabled": False})
    sent = (await admin.post(f"{where}/test")).json()
    assert (sent["event"], sent["status"], sent["response_status"]) == (
        "webhook.test",
        "delivered",
        200,
    )
    [request] = receiver.got
    assert str(request.url) == URL and request.headers["webhook-id"] == sent["event_id"]
    assert signing.verify(
        created["secret"], request.headers, request.content, now=datetime.now(UTC)
    )
    assert json.loads(request.content) == sent["payload"]
    assert "thank you" not in json.dumps(sent), "what a receiver writes isn't kept"

    receiver.status = 500
    failed = (await admin.post(f"{where}/test")).json()
    assert (failed["status"], failed["problem"], failed["next_attempt_at"]) == (
        "failed",
        "refused",
        None,
    )
    webhook = (await admin.get(ROOT)).json()["items"][0]
    assert webhook["failing_since"] is None, "a test says nothing about the real events"
    refused = await admin.post(f"{where}/deliveries/{failed['id']}/again")
    assert refused.status_code == 422 and refused.json()["code"] == "webhook-test-event"


async def test_the_log_shows_each_event_and_sends_one_again(
    admin: AsyncClient, receiver: Receiver, api: FastAPI, app_db: Database, org: UUID
) -> None:
    created = await added(admin)
    where = f"{ROOT}/{created['webhook']['id']}"
    for _ in range(3):
        async with app_db.tenant(org) as session:
            await announce(session, org, "report.ready", {"interview_id": "i"})
    first = (await admin.get(f"{where}/deliveries?limit=2")).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    rest = (await admin.get(f"{where}/deliveries?limit=2&cursor={first['next_cursor']}")).json()
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None
    assert {one["status"] for one in first["items"]} == {"waiting"}

    worker = WebhookWorker(
        app_db,
        load_mail_settings(),
        api.state.integrations,
        transport=api.state.integration_transport,
    )
    assert await worker.run_once() >= 3
    assert (await admin.get(f"{where}/deliveries?status=waiting")).json()["items"] == []
    done = (await admin.get(f"{where}/deliveries?status=delivered")).json()["items"]
    assert len(done) == 3 and all(one["next_attempt_at"] is None for one in done)
    again = await admin.post(f"{where}/deliveries/{done[0]['id']}/again")
    assert again.status_code == 200, again.text
    assert again.json()["sent_again"] is True
    assert again.json()["event_id"] == done[0]["event_id"]


async def test_changes_are_checked_and_other_organisations_see_nothing(
    admin: AsyncClient,
    receiver: Receiver,
    signed_in: Any,
    make_user: Any,
    make_organization: Any,
    org: UUID,
) -> None:
    created = await added(admin)
    where = f"{ROOT}/{created['webhook']['id']}"
    for body, field in (
        ({"name": "  "}, "name"),
        ({"events": []}, "events"),
        ({"events": ["report.lost"]}, "events"),
        ({"url": "https://user:pass@hooks.acme.example"}, "url"),
    ):
        refused = await admin.patch(where, json=body)
        assert refused.status_code == 422, body
        assert refused.json()["errors"][0]["pointer"].endswith(field)
    changed = await admin.patch(where, json={"events": ["report.ready", "candidate.created"]})
    assert changed.json()["events"] == ["candidate.created", "report.ready"]

    elsewhere = await make_organization("Other")
    stranger = await signed_in(elsewhere, await make_user(elsewhere, roles=["org_admin"]))
    assert (await stranger.get(ROOT)).json()["items"] == []
    for call in (
        stranger.patch(where, json={"enabled": False}),
        stranger.delete(where),
        stranger.post(f"{where}/test"),
        stranger.post(f"{where}/secret", json={}),
        stranger.get(f"{where}/deliveries"),
        stranger.post(f"{where}/deliveries/{uuid7()}/again"),
    ):
        assert (await call).status_code == 404
    assert receiver.got == []

    recruiter = await signed_in(org, await make_user(org, roles=["recruiter"]))
    assert (await recruiter.get(ROOT)).status_code == 403
    assert (await admin.delete(where)).status_code == 204
    assert (await admin.get(ROOT)).json()["items"] == []
