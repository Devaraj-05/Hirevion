"""The audit-log viewer over HTTP (D5-4a SP-22; PRD §97; ADR-0059): an organisation reads,
filters, pages, checks and exports its own chain; the platform reads its own or any
organisation's, and what it opens or exports is recorded."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.ids import uuid7

pytestmark = pytest.mark.db


@pytest.fixture
async def org(make_organization) -> UUID:  # type: ignore[no-untyped-def]
    return await make_organization("Audited")


@pytest.fixture
async def admin(signed_in, make_user, org: UUID) -> AsyncClient:  # type: ignore[no-untyped-def]
    user = await make_user(org, name="Asha Admin", roles=["org_admin"])
    return await signed_in(org, user)  # type: ignore[no-any-return]


@pytest.fixture
async def platform(signed_in, make_user) -> AsyncClient:  # type: ignore[no-untyped-def]
    user = await make_user(PLATFORM_ORGANIZATION_ID, name="Sam Platform", roles=["super_admin"])
    return await signed_in(PLATFORM_ORGANIZATION_ID, user)  # type: ignore[no-any-return]


async def change_budget_warning(admin: AsyncClient, *percents: int) -> None:
    for percent in percents:
        saved = await admin.put("/api/v1/organization/ai", json={"budget_alert_percent": percent})
        assert saved.status_code == 200, saved.text


def window() -> dict[str, str]:
    now = datetime.now(UTC)
    return {
        "from": (now - timedelta(days=1)).isoformat(),
        "to": (now + timedelta(days=1)).isoformat(),
    }


async def test_the_organisation_reads_its_log_newest_first_by_name_and_pages(
    admin: AsyncClient,
) -> None:
    await change_budget_warning(admin, 50, 60, 70)
    first = await admin.get(
        "/api/v1/audit-logs", params={"action": "ai.configuration_changed", "limit": 2}
    )
    assert first.status_code == 200, first.text
    page = first.json()
    assert [e["details"]["after"]["budget_alert_percent"] for e in page["items"]] == [70, 60]
    assert page["items"][0]["actor_name"] == "Asha Admin"
    assert page["items"][0]["seq"] > page["items"][1]["seq"]
    rest = await admin.get(
        "/api/v1/audit-logs",
        params={"action": "ai.configuration_changed", "limit": 2, "cursor": page["next_cursor"]},
    )
    assert [e["details"]["after"]["budget_alert_percent"] for e in rest.json()["items"]] == [50]
    assert rest.json()["next_cursor"] is None
    prefix = await admin.get("/api/v1/audit-logs", params={"action": "ai."})
    assert {e["action"] for e in prefix.json()["items"]} == {"ai.configuration_changed"}
    later = await admin.get(
        "/api/v1/audit-logs", params={"from": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
    )
    assert later.json()["items"] == []


async def test_another_organisations_entries_never_show(
    admin: AsyncClient,
    signed_in,
    make_user,
    make_organization,  # type: ignore[no-untyped-def]
) -> None:
    other = await make_organization("Elsewhere")
    stranger = await signed_in(other, await make_user(other, roles=["org_admin"]))
    await change_budget_warning(stranger, 40)
    mine = await admin.get("/api/v1/audit-logs", params={"action": "ai.configuration_changed"})
    assert mine.json()["items"] == []


async def test_the_chain_check_finds_a_changed_entry(
    admin: AsyncClient, admin_engine: AsyncEngine, org: UUID
) -> None:
    await change_budget_warning(admin, 55, 65)
    clean = (await admin.get("/api/v1/audit-logs/verify")).json()
    assert clean["ok"] is True and clean["checked"] >= 2 and clean["first_bad_seq"] is None
    async with admin_engine.begin() as conn:
        # Only a superuser can switch the append-only trigger off like this.
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        seq = await conn.scalar(
            text(
                "SELECT min(seq) FROM audit_logs WHERE organization_id = :org "
                "AND action = 'ai.configuration_changed'"
            ),
            {"org": org},
        )
        await conn.execute(
            text(
                'UPDATE audit_logs SET details = \'{"after": {"budget_alert_percent": 1}}\' '
                "WHERE organization_id = :org AND seq = :seq"
            ),
            {"org": org, "seq": seq},
        )
    broken = (await admin.get("/api/v1/audit-logs/verify")).json()
    assert broken == {"ok": False, "checked": seq, "first_bad_seq": seq}


async def test_an_export_needs_a_window_defuses_formulas_and_is_audited(
    admin: AsyncClient,
) -> None:
    saved = await admin.put(
        "/api/v1/organization/ai",
        json={"budget_alert_percent": 75},
        headers={"User-Agent": "=HYPERLINK(1)"},
    )
    assert saved.status_code == 200, saved.text
    assert (await admin.get("/api/v1/audit-logs/export")).status_code == 422
    too_long = {
        "from": (datetime.now(UTC) - timedelta(days=400)).isoformat(),
        "to": datetime.now(UTC).isoformat(),
    }
    assert (await admin.get("/api/v1/audit-logs/export", params=too_long)).status_code == 422
    response = await admin.get(
        "/api/v1/audit-logs/export", params={**window(), "action": "ai.configuration_changed"}
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert [row["action"] for row in rows] == ["ai.configuration_changed"]
    assert rows[0]["actor_name"] == "Asha Admin"
    assert rows[0]["user_agent"] == "'=HYPERLINK(1)"
    exported = (await admin.get("/api/v1/audit-logs", params={"action": "audit.exported"})).json()
    assert exported["items"][0]["details"]["entries"] == 1


async def test_the_platform_reads_its_own_log_or_an_organisations_and_that_is_recorded(
    platform: AsyncClient, admin: AsyncClient, admin_engine: AsyncEngine, org: UUID
) -> None:
    await change_budget_warning(admin, 45)
    put = await platform.put(
        f"/api/v1/platform/organizations/{org}/quotas", json={"limits": {"ai.cost.usd": "5"}}
    )
    assert put.status_code == 200, put.text
    own = await platform.get("/api/v1/platform/audit-logs", params={"action": "platform."})
    assert own.status_code == 200, own.text
    assert own.json()["items"][0]["action"] == "platform.quotas_changed"
    assert own.json()["items"][0]["actor_name"] == "Sam Platform"
    theirs = await platform.get(
        "/api/v1/platform/audit-logs", params={"organization": str(org), "action": "ai."}
    )
    assert [e["actor_name"] for e in theirs.json()["items"]] == ["Asha Admin"]
    quota = await admin.get("/api/v1/audit-logs", params={"action": "platform.quotas_changed"})
    assert quota.json()["items"][0]["via_platform"] is True
    viewed = await platform.get(
        "/api/v1/platform/audit-logs", params={"action": "platform.audit_viewed"}
    )
    assert viewed.json()["items"][0]["resource_id"] == str(org)
    # A later page is a read too: it is recorded like the first.
    first = await platform.get(
        "/api/v1/platform/audit-logs", params={"organization": str(org), "limit": 1}
    )
    cursor = first.json()["next_cursor"]
    assert cursor
    paged = await platform.get(
        "/api/v1/platform/audit-logs",
        params={"organization": str(org), "limit": 1, "cursor": cursor},
    )
    assert paged.status_code == 200, paged.text
    pages = await platform.get(
        "/api/v1/platform/audit-logs", params={"action": "platform.audit_viewed"}
    )
    assert [e["details"]["page"] for e in pages.json()["items"]] == ["next", "first", "first"]
    check = await platform.get(
        "/api/v1/platform/audit-logs/verify", params={"organization": str(org)}
    )
    assert check.json()["ok"] is True
    verified = await platform.get(
        "/api/v1/platform/audit-logs", params={"action": "platform.audit_verified"}
    )
    assert verified.json()["items"][0]["resource_id"] == str(org)
    exported = await platform.get(
        "/api/v1/platform/audit-logs/export", params={**window(), "organization": str(org)}
    )
    assert exported.status_code == 200, exported.text
    async with admin_engine.connect() as conn:
        recorded = (
            await conn.execute(
                text(
                    "SELECT organization_id, action FROM audit_logs WHERE action IN "
                    "('audit.exported', 'platform.audit_exported') ORDER BY organization_id"
                )
            )
        ).all()
    assert {(row.organization_id, row.action) for row in recorded} >= {
        (org, "audit.exported"),
        (PLATFORM_ORGANIZATION_ID, "platform.audit_exported"),
    }


async def test_an_unknown_organisations_log_is_not_found(platform: AsyncClient) -> None:
    missing = await platform.get(
        "/api/v1/platform/audit-logs", params={"organization": str(uuid7())}
    )
    assert missing.status_code == 404


async def test_a_window_that_ends_before_it_starts_is_refused(admin: AsyncClient) -> None:
    now = datetime.now(UTC)
    response = await admin.get(
        "/api/v1/audit-logs",
        params={"from": now.isoformat(), "to": (now - timedelta(hours=1)).isoformat()},
    )
    assert response.status_code == 422
