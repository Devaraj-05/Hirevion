"""AI configuration, usage and quotas over HTTP (D5-3 SP-22; ADR-0058): the organisation sees
what its AI calls run on and used, sets its budget warning (audited), and reads its usage
against the limits the platform sets."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.ids import uuid7

pytestmark = pytest.mark.db


@pytest.fixture
async def org(make_organization) -> UUID:
    return await make_organization("Usage")


@pytest.fixture
async def admin(signed_in, make_user, org: UUID) -> AsyncClient:
    return await signed_in(org, await make_user(org, roles=["org_admin"]))


@pytest.fixture
async def platform(signed_in, make_user) -> AsyncClient:
    user = await make_user(PLATFORM_ORGANIZATION_ID, name="Sam Platform", roles=["super_admin"])
    return await signed_in(PLATFORM_ORGANIZATION_ID, user)


async def seed(admin_engine: AsyncEngine, org: UUID) -> None:
    async with admin_engine.begin() as conn:
        for purpose, latency, cost, status in (
            ("screening.assess", 800, "0.0100", "ok"),
            ("screening.assess", 1200, "0.0200", "ok"),
            ("interview.analyze", 900, "0.0050", "error"),
        ):
            await conn.execute(
                text(
                    "INSERT INTO ai_invocations (id, occurred_at, organization_id, service, "
                    "purpose, provider, model, prompt_version, input_refs, input_tokens, "
                    "output_tokens, audio_seconds, characters, latency_ms, cost_usd, status) "
                    "VALUES (:id, now(), :org, 'llm', :purpose, 'openrouter', 'model-a', "
                    "'screening-v2', '{}'::jsonb, 100, 20, 0, 0, :latency, :cost, :status)"
                ),
                {
                    "id": uuid7(),
                    "org": org,
                    "purpose": purpose,
                    "latency": latency,
                    "cost": cost,
                    "status": status,
                },
            )
        await conn.execute(
            text(
                "INSERT INTO usage_events (id, occurred_at, organization_id, meter, quantity, "
                "unit, source, attributes) VALUES (:id, now(), :org, 'storage.bytes', 5000, "
                "'bytes', 'test', '{}'::jsonb)"
            ),
            {"id": uuid7(), "org": org},
        )


async def test_the_ai_page_shows_what_runs_and_what_was_used(
    admin: AsyncClient, admin_engine: AsyncEngine, org: UUID
) -> None:
    await seed(admin_engine, org)
    response = await admin.get("/api/v1/organization/ai")
    assert response.status_code == 200, response.text
    page = response.json()
    assert set(page["configuration"]["routes"]) == {"screening", "interview"}
    assert "key" not in str(page["configuration"]).lower()  # names only, never a key
    by_purpose = {p["purpose"]: p for p in page["purposes"]}
    assert by_purpose["screening.assess"]["calls"] == 2
    assert by_purpose["screening.assess"]["prompt_versions"] == ["screening-v2"]
    assert by_purpose["interview.analyze"]["failures"] == 1
    assert page["budget"]["spent_usd"] == pytest.approx(0.035)
    assert page["budget"]["set_by_platform"] is False


async def test_the_budget_warning_is_saved_and_audited(
    admin: AsyncClient, admin_engine: AsyncEngine, org: UUID
) -> None:
    saved = await admin.put("/api/v1/organization/ai", json={"budget_alert_percent": 50})
    assert saved.status_code == 200 and saved.json() == {"budget_alert_percent": 50}
    assert (await admin.get("/api/v1/organization/ai")).json()["budget"]["alert_percent"] == 50
    assert (
        await admin.put("/api/v1/organization/ai", json={"budget_alert_percent": 0})
    ).status_code == 422
    async with admin_engine.connect() as conn:
        audited = await conn.scalar(
            text(
                "SELECT count(*) FROM audit_logs WHERE organization_id = :org "
                "AND action = 'ai.configuration_changed'"
            ),
            {"org": org},
        )
    assert audited == 1


async def test_the_platform_sets_quotas_and_the_organisation_reads_its_usage_against_them(
    admin: AsyncClient, platform: AsyncClient, admin_engine: AsyncEngine, org: UUID
) -> None:
    await seed(admin_engine, org)
    set_ = await platform.put(
        f"/api/v1/platform/organizations/{org}/quotas",
        json={"limits": {"ai.cost.usd": "10", "storage.bytes": "10000"}},
    )
    assert set_.status_code == 200, set_.text
    assert set_.json()["limits"] == {"ai.cost.usd": 10.0, "storage.bytes": 10000.0}
    usage = (await admin.get("/api/v1/organization/usage")).json()
    meters: dict[str, Any] = {m["meter"]: m for m in usage["meters"]}
    assert meters["storage.bytes"]["this_month"] == 5000.0
    assert meters["storage.bytes"]["used_percent"] == 50.0
    assert meters["ai.cost.usd"]["limit"] == 10.0
    page = (await admin.get("/api/v1/organization/ai")).json()
    assert page["budget"] == {
        "budget_usd": 10.0,
        "set_by_platform": True,
        "spent_usd": pytest.approx(0.035),
        "alert_percent": 80,
        "alert": False,
        "spent_up": False,
        "estimated_usd": 0.0,
        "unpriced_calls": 0,
        "assumed_usd": 0.0,
        "without_price": [],
    }
    removed = await platform.put(
        f"/api/v1/platform/organizations/{org}/quotas", json={"limits": {"storage.bytes": None}}
    )
    assert removed.json()["limits"] == {"ai.cost.usd": 10.0}
    async with admin_engine.connect() as conn:
        audited = await conn.scalar(
            text(
                "SELECT count(*) FROM audit_logs WHERE action = 'platform.quotas_changed' "
                "AND organization_id IN (:org, :platform)"
            ),
            {"org": org, "platform": PLATFORM_ORGANIZATION_ID},
        )
    assert audited == 4  # each change in the organisation's chain and the platform's


async def test_an_unknown_meter_is_refused(platform: AsyncClient, org: UUID) -> None:
    response = await platform.put(
        f"/api/v1/platform/organizations/{org}/quotas", json={"limits": {"made.up": "1"}}
    )
    assert response.status_code == 422


async def test_quotas_need_a_real_organisation_other_than_the_platform(
    platform: AsyncClient,
) -> None:
    body = {"limits": {"ai.cost.usd": "10"}}
    missing = f"/api/v1/platform/organizations/{uuid7()}/quotas"
    assert (await platform.put(missing, json=body)).status_code == 404
    assert (await platform.get(missing)).status_code == 404
    own = f"/api/v1/platform/organizations/{PLATFORM_ORGANIZATION_ID}/quotas"
    assert (await platform.put(own, json=body)).status_code == 409


async def test_a_zero_limit_is_all_used_and_last_months_spend_is_counted_per_call(
    platform: AsyncClient, admin: AsyncClient, admin_engine: AsyncEngine, org: UUID
) -> None:
    await seed(admin_engine, org)
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO ai_invocations (id, occurred_at, organization_id, service, "
                "purpose, provider, model, prompt_version, input_refs, input_tokens, "
                "output_tokens, audio_seconds, characters, latency_ms, cost_usd, status) "
                "VALUES (:id, date_trunc('month', now()) - interval '1 day', :org, 'llm', "
                "'screening.assess', 'openrouter', 'model-a', 'screening-v2', '{}'::jsonb, "
                "1, 1, 0, 0, 10, 0.5, 'ok')"
            ),
            {"id": uuid7(), "org": org},
        )
    await platform.put(
        f"/api/v1/platform/organizations/{org}/quotas", json={"limits": {"storage.bytes": "0"}}
    )
    meters = {
        m["meter"]: m for m in (await admin.get("/api/v1/organization/usage")).json()["meters"]
    }
    assert meters["storage.bytes"]["used_percent"] == 100.0
    assert meters["ai.cost.usd"]["unit"] == "usd"
    assert meters["ai.cost.usd"]["this_month"] == pytest.approx(0.035)
    assert meters["ai.cost.usd"]["last_month"] == pytest.approx(0.5)


async def test_the_platform_sees_what_every_organisations_calls_run_on(
    platform: AsyncClient,
) -> None:
    response = await platform.get("/api/v1/platform/ai")
    assert response.status_code == 200 and response.json()["profile"]
