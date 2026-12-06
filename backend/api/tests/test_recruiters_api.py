"""The admin's Recruiters page over HTTP (C8-28): every recruiter with their figures.

The world: three recruiters (active, invited, disabled), a hiring manager and the admin, each with
the jobs, resumes, rankings, interviews and results below. Another organisation's recruiter must
never show up.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ids import uuid7

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
FIGURES = (
    "jobs",
    "open_jobs",
    "resumes",
    "ranked",
    "interviews",
    "completed",
    "selected",
    "rejected",
)
SEEN = datetime(2026, 12, 6, 9, 30, tzinfo=UTC)


@dataclass
class World:
    org: UUID
    asha: UUID
    asha_email: str
    bina: UUID
    chitra: UUID
    manager: UUID
    admin: UUID
    stranger: UUID
    """A recruiter of another organisation."""


async def run(engine: AsyncEngine, sql: str, **values: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(sql), values)


async def resume(engine: AsyncEngine, org: UUID, job: UUID, kind: str = "resume") -> None:
    await run(
        engine,
        "INSERT INTO documents (id, organization_id, kind, job_id) VALUES (:id, :org, :kind, :job)",
        id=uuid7(),
        org=org,
        kind=kind,
        job=job,
    )


async def rank(engine: AsyncEngine, hiring: Any) -> None:
    result = uuid7()
    await run(
        engine,
        "INSERT INTO screening_results (id, organization_id, application_id, job_id, "
        "candidate_id, cache_key, score) VALUES (:id, :org, :app, :job, :candidate, :key, 80)",
        id=result,
        org=hiring.organization_id,
        app=hiring.application_id,
        job=hiring.job_id,
        candidate=hiring.candidate_id,
        key=f"seed-{result}",
    )
    await run(
        engine,
        "UPDATE applications SET screening_result_id = :result WHERE id = :app",
        result=result,
        app=hiring.application_id,
    )


async def interview(engine: AsyncEngine, hiring: Any, status: str) -> None:
    async with engine.begin() as conn:
        number = await conn.scalar(
            text("SELECT coalesce(max(number), 0) + 1 FROM interviews WHERE organization_id = :o"),
            {"o": hiring.organization_id},
        )
        await conn.execute(
            text(
                "INSERT INTO interviews (id, organization_id, number, application_id, "
                "candidate_id, job_id, template_id, template_version, status, starts_at, "
                "expires_at, duration_minutes, policy) VALUES (:id, :org, :number, :app, "
                ":candidate, :job, :template, 1, :status, now(), now() + interval '1 day', 45, "
                "'{}'::jsonb)"
            ),
            {
                "id": uuid7(),
                "org": hiring.organization_id,
                "number": number,
                "app": hiring.application_id,
                "candidate": hiring.candidate_id,
                "job": hiring.job_id,
                "template": hiring.template_id,
                "status": status,
            },
        )


async def decide(engine: AsyncEngine, hiring: Any, status: str) -> None:
    await run(
        engine,
        "UPDATE applications SET hiring_status = :status WHERE id = :app",
        status=status,
        app=hiring.application_id,
    )


async def seen(engine: AsyncEngine, org: UUID, user: UUID, at: datetime) -> None:
    await run(
        engine,
        "INSERT INTO web_sessions (id, organization_id, user_id, token_hash, csrf_hash, "
        "last_seen_at, expires_at) VALUES (:id, :org, :user, :token, :csrf, :at, :expires)",
        id=uuid7(),
        org=org,
        user=user,
        token=uuid7().bytes,
        csrf=uuid7().bytes,
        at=at,
        expires=at + timedelta(hours=12),
    )


@pytest.fixture
async def world(
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user,
    make_hiring,
) -> World:
    org = await make_organization("Acme")
    asha_email = f"asha-{uuid7().hex[-10:]}@acme.example.test"
    asha = await make_user(org, name="Asha Rao", email=asha_email, roles=["recruiter"])
    bina = await make_user(org, name="Bina Iyer", status="invited", roles=["recruiter"])
    chitra = await make_user(org, name="Chitra Das", status="disabled", roles=["recruiter"])
    manager = await make_user(org, name="Hari Menon", roles=["hiring_manager"])
    admin = await make_user(org, name="Olivia Admin", roles=["org_admin"])

    # Asha: an open job with two resumes (and a ZIP, which isn't one), ranked, interviewed and
    # selected; a paused job ranked and rejected, with an interview to come and a cancelled one.
    first = await make_hiring(org, recruiter_id=asha)
    await resume(admin_engine, org, first.job_id)
    await resume(admin_engine, org, first.job_id)
    await resume(admin_engine, org, first.job_id, kind="archive")
    await rank(admin_engine, first)
    await interview(admin_engine, first, "evaluated")
    await decide(admin_engine, first, "selected")
    second = await make_hiring(org, recruiter_id=asha, job_status="paused")
    await rank(admin_engine, second)
    await interview(admin_engine, second, "scheduled")
    await interview(admin_engine, second, "cancelled")
    await decide(admin_engine, second, "rejected")
    await seen(admin_engine, org, asha, SEEN - timedelta(days=2))
    await seen(admin_engine, org, asha, SEEN)

    # Chitra: a closed job whose candidate was rejected unranked.
    third = await make_hiring(org, recruiter_id=chitra, job_status="closed")
    await decide(admin_engine, third, "rejected")

    # The admin's own job: not a recruiter's, so in no figure.
    own = await make_hiring(org, recruiter_id=admin)
    await rank(admin_engine, own)

    other = await make_organization("Globex")
    stranger = await make_user(other, name="Aarav Elsewhere", roles=["recruiter"])
    await make_hiring(other, recruiter_id=stranger)
    return World(org, asha, asha_email, bina, chitra, manager, admin, stranger)


@pytest.fixture
async def admin(signed_in, world: World) -> AsyncClient:
    return await signed_in(world.org, world.admin)


def figures(row: dict[str, Any]) -> tuple[int, ...]:
    return tuple(row[name] for name in FIGURES)


async def test_every_recruiter_with_their_figures(admin: AsyncClient, world: World) -> None:
    response = await admin.get("/api/v1/recruiters")
    assert response.status_code == 200
    body = response.json()
    rows = body["items"]
    assert [row["name"] for row in rows] == ["Asha Rao", "Bina Iyer", "Chitra Das"]
    asha, bina, chitra = rows
    assert (asha["id"], asha["email"], asha["status"]) == (
        str(world.asha),
        world.asha_email,
        "active",
    )
    assert figures(asha) == (2, 1, 2, 2, 2, 1, 1, 1)
    assert datetime.fromisoformat(asha["last_active_at"]) == SEEN
    assert (bina["status"], figures(bina), bina["last_active_at"]) == ("invited", (0,) * 8, None)
    assert (chitra["status"], figures(chitra)) == ("disabled", (1, 0, 0, 0, 0, 0, 0, 1))
    assert body["next_cursor"] is None
    assert body["totals"] == {
        "recruiters": 3,
        "active": 1,
        "invited": 1,
        "disabled": 1,
        "jobs": 3,
        "open_jobs": 1,
        "resumes": 2,
        "ranked": 2,
        "interviews": 2,
        "completed": 1,
        "selected": 1,
        "rejected": 2,
    }


async def test_the_list_filters_and_pages(admin: AsyncClient, world: World) -> None:
    async def names(**params: Any) -> list[str]:
        body = (await admin.get("/api/v1/recruiters", params=params)).json()
        # The figures at the top are the organisation's, whatever the list shows.
        assert body["totals"]["recruiters"] == 3
        return [row["name"] for row in body["items"]]

    assert await names(status="invited") == ["Bina Iyer"]
    assert await names(q="chit") == ["Chitra Das"]
    assert await names(q=world.asha_email[:12]) == ["Asha Rao"]
    first = (await admin.get("/api/v1/recruiters", params={"limit": 2})).json()
    assert [row["name"] for row in first["items"]] == ["Asha Rao", "Bina Iyer"]
    rest = (
        await admin.get("/api/v1/recruiters", params={"limit": 2, "cursor": first["next_cursor"]})
    ).json()
    assert [row["name"] for row in rest["items"]] == ["Chitra Das"]


async def test_one_recruiter(admin: AsyncClient, world: World) -> None:
    listed = (await admin.get("/api/v1/recruiters")).json()["items"][0]
    one = await admin.get(f"/api/v1/recruiters/{world.asha}")
    assert one.status_code == 200
    assert one.json() == listed
    for not_a_recruiter in (world.manager, world.admin, world.stranger, uuid7()):
        missing = await admin.get(f"/api/v1/recruiters/{not_a_recruiter}")
        assert missing.status_code == 404
        assert missing.json()["code"] == "recruiter-not-found"


async def test_only_the_admin_reads_them(signed_in, world: World) -> None:
    recruiter = await signed_in(world.org, world.asha)
    assert (await recruiter.get("/api/v1/recruiters")).status_code == 403
    assert (await recruiter.get(f"/api/v1/recruiters/{world.asha}")).status_code == 403
