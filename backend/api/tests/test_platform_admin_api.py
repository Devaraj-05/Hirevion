"""Platform health and security settings (D5-4c SP-22; ADR-0061)."""

from __future__ import annotations

from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.platform_admin import judge, worst
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.ids import uuid7


def figures(**changes: object) -> dict[str, object]:
    base: dict[str, object] = {
        "outbox_pending": 0,
        "outbox_oldest_seconds": 0.0,
        "outbox_retrying": 0,
        "ai_calls_hour": 0,
        "ai_failures_hour": 0,
    }
    return {**base, **changes}


def test_the_outbox_is_slow_after_a_minute_and_stalled_after_ten() -> None:
    state = {c.name: c.state for c in judge(figures(outbox_pending=3, outbox_oldest_seconds=5))}
    assert state["outbox"] == "ok"
    slow = judge(figures(outbox_pending=3, outbox_oldest_seconds=90))
    assert slow[0].state == "degraded"
    stalled = judge(figures(outbox_pending=3, outbox_oldest_seconds=900))
    assert stalled[0].state == "down"
    assert judge(figures(outbox_retrying=1))[0].state == "degraded"


def test_ai_failures_count_only_with_enough_calls() -> None:
    assert judge(figures(ai_calls_hour=4, ai_failures_hour=4))[1].state == "ok"
    assert judge(figures(ai_calls_hour=20, ai_failures_hour=5))[1].state == "degraded"
    assert judge(figures(ai_calls_hour=20, ai_failures_hour=3))[1].state == "ok"


def test_the_overall_state_is_the_worst() -> None:
    assert worst(["ok", "degraded"]) == "degraded"
    assert worst(["degraded", "down", "ok"]) == "down"
    assert worst([]) == "ok"


@pytest.fixture
async def platform(signed_in, make_user) -> AsyncClient:  # type: ignore[no-untyped-def]
    user = await make_user(PLATFORM_ORGANIZATION_ID, name="Sam Platform", roles=["super_admin"])
    return await signed_in(PLATFORM_ORGANIZATION_ID, user)  # type: ignore[no-any-return]


@pytest.mark.db
async def test_health_counts_across_tenants_and_names_what_is_wrong(
    platform: AsyncClient,
    admin_engine: AsyncEngine,
    valkey: Redis,
    make_organization,  # type: ignore[no-untyped-def]
) -> None:
    org: UUID = await make_organization("Health")
    event = uuid7()
    try:
        async with admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO outbox_events (id, organization_id, topic, payload, created_at) "
                    "VALUES (:id, :org, 'mail', '{}'::jsonb, now() - interval '20 minutes')"
                ),
                {"id": event, "org": org},
            )
        await valkey.xadd("hv:dead:mail", {"id": "x"})
        response = await platform.get("/api/v1/platform/health")
        assert response.status_code == 200, response.text
        body = response.json()
        checks = {check["name"]: check for check in body["checks"]}
        assert checks["database"]["state"] == "ok" and checks["valkey"]["state"] == "ok"
        assert checks["outbox"]["state"] == "down"
        assert checks["dead_letters"]["state"] == "degraded"
        assert body["state"] == "down"
        assert {"name": "hv:dead:mail", "length": 1} in body["dead_letters"]
        assert body["organizations"]["active"] >= 1
    finally:
        await valkey.delete("hv:dead:mail")
        async with admin_engine.begin() as conn:
            await conn.execute(text("DELETE FROM outbox_events WHERE id = :id"), {"id": event})


@pytest.mark.db
async def test_security_settings_show_what_the_deployment_enforces(platform: AsyncClient) -> None:
    response = await platform.get("/api/v1/platform/security")
    assert response.status_code == 200, response.text
    groups = {group["key"]: group["settings"] for group in response.json()}
    assert set(groups) == {"staff_sessions", "sign_in", "links", "candidates", "requests"}
    sessions = {s["key"]: s["value"] for s in groups["staff_sessions"]}
    assert sessions["idle_minutes"].isdigit() and sessions["step_up_minutes"].isdigit()
    assert "secret" not in response.text.lower() and "key" not in str(
        [s["key"] for g in groups.values() for s in g]
    )
