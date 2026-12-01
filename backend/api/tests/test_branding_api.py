"""Branding over HTTP (D5-4b SP-22; ADR-0060): the organisation sets the name candidates see,
an accent that carries white text and a logo; the logo is public by its hash while it is the
current one; the session and queued emails carry the brand."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.session import Database
from hirevion_core.mail.sender import queue_mail

pytestmark = pytest.mark.db

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
OTHER_PNG = b"\x89PNG\r\n\x1a\n" + b"\x01" * 32


@pytest.fixture
async def org(make_organization) -> UUID:  # type: ignore[no-untyped-def]
    return await make_organization("Acme")


@pytest.fixture
async def admin(signed_in, make_user, org: UUID) -> AsyncClient:  # type: ignore[no-untyped-def]
    return await signed_in(org, await make_user(org, roles=["org_admin"]))  # type: ignore[no-any-return]


@pytest.fixture
def client(client_for, api: FastAPI) -> AsyncClient:  # type: ignore[no-untyped-def]
    """Nobody signed in: how an email client or a candidate's browser asks for the logo."""
    return client_for(api)  # type: ignore[no-any-return]


async def upload(admin: AsyncClient, data: bytes, name: str = "logo.png") -> object:
    return await admin.put(
        "/api/v1/organization/branding/logo", files={"file": (name, data, "image/png")}
    )


async def test_the_name_and_accent_are_saved_checked_and_audited(
    admin: AsyncClient, admin_engine: AsyncEngine, org: UUID
) -> None:
    start = (await admin.get("/api/v1/organization/branding")).json()
    assert start["display_name"] is None and start["organization_name"] == "Acme"
    saved = await admin.put(
        "/api/v1/organization/branding",
        json={"display_name": "Acme Careers", "accent_color": "#0B6E4F"},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["accent_color"] == "#0b6e4f"
    light = await admin.put("/api/v1/organization/branding", json={"accent_color": "#ffcc00"})
    assert light.status_code == 422 and light.json()["code"] == "accent-contrast"
    bad = await admin.put("/api/v1/organization/branding", json={"accent_color": "green"})
    assert bad.status_code == 422
    session = (await admin.get("/api/v1/auth/session")).json()["organization"]
    assert session["display_name"] == "Acme Careers" and session["accent_color"] == "#0b6e4f"
    async with admin_engine.connect() as conn:
        audited = await conn.scalar(
            text(
                "SELECT count(*) FROM audit_logs WHERE organization_id = :org "
                "AND action = 'branding.changed'"
            ),
            {"org": org},
        )
    assert audited == 1


async def test_a_change_keeps_what_it_leaves_out_and_null_clears(admin: AsyncClient) -> None:
    await admin.put(
        "/api/v1/organization/branding",
        json={"display_name": "Acme Careers", "accent_color": "#0b6e4f"},
    )
    accent_only = await admin.put("/api/v1/organization/branding", json={"accent_color": "#1f6feb"})
    assert accent_only.json()["display_name"] == "Acme Careers"
    assert accent_only.json()["accent_color"] == "#1f6feb"
    cleared = await admin.put(
        "/api/v1/organization/branding", json={"display_name": "  ", "accent_color": None}
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["display_name"] is None and cleared.json()["accent_color"] is None


async def test_the_logo_is_public_by_its_hash_only_while_it_is_current(
    admin: AsyncClient, client: AsyncClient
) -> None:
    first = await upload(admin, PNG)
    assert first.status_code == 200, first.text  # type: ignore[attr-defined]
    sha = hashlib.sha256(PNG).hexdigest()
    assert first.json()["logo_url"] == f"/api/v1/branding/logos/{sha}"  # type: ignore[attr-defined]
    served = await client.get(f"/api/v1/branding/logos/{sha}")
    assert served.status_code == 200 and served.content == PNG
    assert served.headers["content-type"] == "image/png"
    assert served.headers["x-content-type-options"] == "nosniff"
    assert served.headers["content-security-policy"] == "default-src 'none'"
    assert "immutable" in served.headers["cache-control"]
    await upload(admin, OTHER_PNG)
    assert (await client.get(f"/api/v1/branding/logos/{sha}")).status_code == 404
    other = hashlib.sha256(OTHER_PNG).hexdigest()
    assert (await client.get(f"/api/v1/branding/logos/{other}")).status_code == 200
    removed = await admin.delete("/api/v1/organization/branding/logo")
    assert removed.json()["logo_url"] is None
    assert (await client.get(f"/api/v1/branding/logos/{other}")).status_code == 404
    assert (await client.get("/api/v1/branding/logos/not-a-hash")).status_code == 404


async def test_only_png_jpeg_or_webp_up_to_256_kb(admin: AsyncClient) -> None:
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    refused = await upload(admin, svg, "logo.png")
    assert refused.status_code == 422  # type: ignore[attr-defined]
    assert refused.json()["code"] == "logo-type"  # type: ignore[attr-defined]
    huge = await upload(admin, PNG + b"\x00" * 262_144)
    assert huge.json()["code"] == "logo-too-large"  # type: ignore[attr-defined]


async def test_a_suspended_organisations_logo_is_not_served(
    admin: AsyncClient, client: AsyncClient, admin_engine: AsyncEngine, org: UUID
) -> None:
    await upload(admin, PNG)
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organizations SET status = 'suspended' WHERE id = :org"), {"org": org}
        )
    sha = hashlib.sha256(PNG).hexdigest()
    assert (await client.get(f"/api/v1/branding/logos/{sha}")).status_code == 404


async def test_queued_email_carries_the_brand(
    admin: AsyncClient, admin_engine: AsyncEngine, app_db: Database, org: UUID
) -> None:
    await admin.put(
        "/api/v1/organization/branding",
        json={"display_name": "Acme Careers", "accent_color": "#0b6e4f"},
    )
    await upload(admin, PNG)
    async with app_db.tenant(org) as session:
        await queue_mail(
            session,
            organization_id=org,
            template="candidate_code",
            to="asha@example.test",
            locale="en-IN",
            context={"code": "123456"},
        )
    async with admin_engine.connect() as conn:
        payload = await conn.scalar(
            text(
                "SELECT payload FROM outbox_events WHERE organization_id = :org "
                "AND topic = 'mail' ORDER BY id DESC LIMIT 1"
            ),
            {"org": org},
        )
    body = payload if isinstance(payload, dict) else json.loads(payload)
    assert body["brand"] == {
        "name": "Acme Careers",
        "accent": "#0b6e4f",
        "logo_path": f"/api/v1/branding/logos/{hashlib.sha256(PNG).hexdigest()}",
    }
