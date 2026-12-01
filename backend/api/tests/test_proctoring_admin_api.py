"""The proctoring policy editor and the app catalogue over HTTP (D5-2 SP-22; ADR-0057)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from hirevion_core.identity import PLATFORM_ORGANIZATION_ID

pytestmark = pytest.mark.db


@pytest.fixture
async def admin(signed_in, make_user, make_organization) -> AsyncClient:
    org = await make_organization("Policy")
    return await signed_in(org, await make_user(org, roles=["org_admin"]))


@pytest.fixture
async def platform(signed_in, make_user) -> AsyncClient:
    user = await make_user(PLATFORM_ORGANIZATION_ID, name="Sam Platform", roles=["super_admin"])
    return await signed_in(PLATFORM_ORGANIZATION_ID, user)


async def test_the_policy_shows_the_defaults_and_saves_overrides(admin: AsyncClient) -> None:
    got = (await admin.get("/api/v1/organization/proctoring-policy")).json()
    assert got["overrides"] == {}
    assert "strict" in got["defaults"]["presets"]
    assert any(c["key"] == "ai_assistant" for c in got["categories"])
    assert got["defaults"]["tiers"]["FACE_ABSENT"] == {
        "warn_after_ms": 5000,
        "critical_after_ms": 30000,
    }
    assert got["accommodations_offered"] == got["defaults"]["accommodations"]
    body = {
        "overrides": {
            "tiers": {"FACE_ABSENT": {"warn_after_ms": 8000, "critical_after_ms": 40000}}
        },
        "accommodations_offered": ["extended_time"],
    }
    saved = await admin.put("/api/v1/organization/proctoring-policy", json=body)
    assert saved.status_code == 200, saved.text
    assert saved.json()["accommodations_offered"] == ["extended_time"]
    bad = await admin.put(
        "/api/v1/organization/proctoring-policy",
        json={"overrides": {"fixed": {"PHONE_DETECTED": "SEVERE"}}, "accommodations_offered": []},
    )
    assert bad.status_code == 422 and bad.json()["code"] == "severity"


async def test_an_organisation_adds_switches_off_and_removes_its_own_rule(
    admin: AsyncClient,
) -> None:
    alone = await admin.post(
        "/api/v1/organization/app-rules",
        json={"action": "block", "match": "name", "value": "x.exe", "category": "ai_assistant"},
    )
    assert alone.status_code == 422 and alone.json()["code"] == "name-alone"
    made = await admin.post(
        "/api/v1/organization/app-rules",
        json={
            "action": "block",
            "match": "name",
            "value": "overlay.exe",
            "category": "ai_assistant",
            "conditions": [{"match": "publisher", "value": "Overlay Labs Ltd"}],
            "label": "Overlay",
        },
    )
    assert made.status_code == 201, made.text
    rule = made.json()
    assert rule["platform"] is False
    off = await admin.patch(f"/api/v1/organization/app-rules/{rule['id']}", json={"enabled": False})
    assert off.json()["enabled"] is False
    listed = (await admin.get("/api/v1/organization/app-rules")).json()
    assert any(r["platform"] for r in listed) and any(r["id"] == rule["id"] for r in listed)
    platform_rule = next(r for r in listed if r["platform"])
    refused = await admin.delete(f"/api/v1/organization/app-rules/{platform_rule['id']}")
    assert refused.status_code == 403
    gone = await admin.delete(f"/api/v1/organization/app-rules/{rule['id']}")
    assert gone.status_code == 204


async def test_the_platform_writes_the_catalogue(platform: AsyncClient, admin: AsyncClient) -> None:
    saved = await platform.put(
        "/api/v1/platform/app-categories",
        json={"key": "note_takers", "name": "Note takers", "severity": "WARNING"},
    )
    assert saved.status_code == 200, saved.text
    made = await platform.post(
        "/api/v1/platform/app-rules",
        json={
            "action": "block",
            "match": "publisher",
            "value": "Notes Inc",
            "category": "note_takers",
        },
    )
    assert made.status_code == 201, made.text
    keys = [c["key"] for c in (await platform.get("/api/v1/platform/app-categories")).json()]
    assert "note_takers" in keys
    # Every organisation inherits it.
    listed = (await admin.get("/api/v1/organization/app-rules")).json()
    assert any(r["id"] == made.json()["id"] and r["platform"] for r in listed)
