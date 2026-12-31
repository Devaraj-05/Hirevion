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
    "awaiting_decision",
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
    assert figures(asha) == (2, 1, 2, 2, 2, 1, 0, 1, 1)
    assert datetime.fromisoformat(asha["last_active_at"]) == SEEN
    assert (bina["status"], figures(bina), bina["last_active_at"]) == ("invited", (0,) * 9, None)
    assert (chitra["status"], figures(chitra)) == ("disabled", (1, 0, 0, 0, 0, 0, 0, 0, 1))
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
        "awaiting_decision": 0,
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
    refused = await recruiter.post(
        f"/api/v1/recruiters/{world.chitra}/reassign-jobs", json={"recruiter_id": str(world.asha)}
    )
    assert refused.status_code == 403


# Awaiting a decision, and the order of the list


async def waiting(engine: AsyncEngine, make_hiring, org: UUID, recruiter: UUID) -> Any:
    """A candidate of `recruiter`'s whose interview is done and whom no one has decided."""
    hiring = await make_hiring(org, recruiter_id=recruiter)
    await interview(engine, hiring, "evaluated")
    await decide(engine, hiring, "interview_completed")
    return hiring


async def test_decisions_waiting_are_the_interviews_held_and_undecided(
    admin: AsyncClient, admin_engine: AsyncEngine, make_hiring, world: World
) -> None:
    first = await waiting(admin_engine, make_hiring, world.org, world.chitra)
    second = await waiting(admin_engine, make_hiring, world.org, world.chitra)
    await decide(admin_engine, second, "additional_review")
    # Not waiting: a second interview still to come, and a candidate rejected after theirs.
    await interview(admin_engine, first, "scheduled")
    decided = await waiting(admin_engine, make_hiring, world.org, world.chitra)
    await decide(admin_engine, decided, "rejected")

    body = (await admin.get("/api/v1/recruiters", params={"q": "Chitra"})).json()
    assert [row["awaiting_decision"] for row in body["items"]] == [2]
    assert body["totals"]["awaiting_decision"] == 2
    # The same ones the interviews page lists as awaiting a decision.
    listed = await admin.get("/api/v1/interviews", params={"status_group": "awaiting"})
    assert len(listed.json()["items"]) == 2


async def test_the_list_sorts_a_page_at_a_time(
    admin: AsyncClient, admin_engine: AsyncEngine, make_hiring, make_user, world: World
) -> None:
    dev = await make_user(world.org, name="Dev Patel", roles=["recruiter"])
    esha = await make_user(world.org, name="Esha Nair", roles=["recruiter"])
    for recruiter, count in ((dev, 1), (esha, 1), (world.chitra, 2)):
        for _ in range(count):
            await waiting(admin_engine, make_hiring, world.org, recruiter)
    await seen(admin_engine, world.org, dev, SEEN + timedelta(days=1))

    async def names(sort: str | None) -> list[str]:
        """Every name in the order of `sort`, read two at a time."""
        found: list[str] = []
        cursor: str | None = None
        while True:
            params = {
                "limit": 2,
                **({"sort": sort} if sort else {}),
                **({"cursor": cursor} if cursor else {}),
            }
            answer = await admin.get("/api/v1/recruiters", params=params)
            assert answer.status_code == 200, answer.text
            body = answer.json()
            found += [row["name"].split()[0] for row in body["items"]]
            cursor = body["next_cursor"]
            if cursor is None:
                return found

    by_name = ["Asha", "Bina", "Chitra", "Dev", "Esha"]
    assert await names(None) == by_name
    assert await names("name") == by_name
    # Who needs the admin first: active recruiters, most decisions waiting first; then the rest,
    # so the work a deactivated recruiter left comes before an invitation not yet taken up.
    assert await names("attention") == ["Dev", "Esha", "Asha", "Chitra", "Bina"]
    assert await names("awaiting_decision") == ["Chitra", "Dev", "Esha", "Asha", "Bina"]
    # Whoever never signed in comes last.
    assert await names("last_active") == ["Dev", "Asha", "Bina", "Chitra", "Esha"]


async def test_a_cursor_belongs_to_its_order(admin: AsyncClient, world: World) -> None:
    first = (await admin.get("/api/v1/recruiters", params={"limit": 1, "sort": "attention"})).json()
    other = await admin.get(
        "/api/v1/recruiters", params={"limit": 1, "sort": "name", "cursor": first["next_cursor"]}
    )
    assert (other.status_code, other.json()["code"]) == (400, "invalid-cursor")
    assert (await admin.get("/api/v1/recruiters", params={"sort": "email"})).status_code == 422


# Handing a recruiter's jobs to someone else


async def one(engine: AsyncEngine, sql: str, **values: Any) -> Any:
    async with engine.connect() as conn:
        return await conn.scalar(text(sql), values)


async def test_all_their_jobs_go_to_another_recruiter(
    admin: AsyncClient, admin_engine: AsyncEngine, audit_count, make_hiring, make_user, world: World
) -> None:
    dev = await make_user(world.org, name="Dev Patel", roles=["recruiter"])
    hiring = await waiting(admin_engine, make_hiring, world.org, world.chitra)
    await run(
        admin_engine,
        "UPDATE interviews SET recruiter_id = :who WHERE job_id = :job",
        who=world.chitra,
        job=hiring.job_id,
    )
    await run(
        admin_engine,
        "UPDATE applications SET recruiter_id = :who WHERE id = :app",
        who=world.chitra,
        app=hiring.application_id,
    )
    version = await one(admin_engine, "SELECT version FROM jobs WHERE id = :j", j=hiring.job_id)

    moved = await admin.post(
        f"/api/v1/recruiters/{world.chitra}/reassign-jobs", json={"recruiter_id": str(dev)}
    )
    assert moved.status_code == 200, moved.text
    # The closed job too: its candidates and records still need somebody to look after them.
    assert moved.json() == {"jobs": 2}

    rows = {row["name"]: row for row in (await admin.get("/api/v1/recruiters")).json()["items"]}
    assert (rows["Chitra Das"]["jobs"], rows["Chitra Das"]["awaiting_decision"]) == (0, 0)
    assert (rows["Dev Patel"]["jobs"], rows["Dev Patel"]["awaiting_decision"]) == (2, 1)
    # Whoever takes the jobs is told about their interviews and named for their candidates.
    owner = "SELECT recruiter_id FROM {} WHERE id = :id"
    assert (
        await one(
            admin_engine,
            "SELECT recruiter_id FROM interviews WHERE job_id = :id",
            id=hiring.job_id,
        )
        == dev
    )
    assert await one(admin_engine, owner.format("applications"), id=hiring.application_id) == dev
    # Each job keeps its history: a version and an audit entry of its own.
    assert (
        await one(admin_engine, "SELECT version FROM jobs WHERE id = :j", j=hiring.job_id)
        == version + 1
    )
    assert await audit_count(world.org, "job.updated") == 2
    assert await audit_count(world.org, "recruiter.jobs_reassigned") == 1


async def test_nobody_elses_work_moves(
    admin: AsyncClient, admin_engine: AsyncEngine, make_hiring, world: World
) -> None:
    hiring = await waiting(admin_engine, make_hiring, world.org, world.chitra)
    # Named for the hiring manager: that stays, whoever owns the job.
    await run(
        admin_engine,
        "UPDATE applications SET recruiter_id = :who WHERE id = :app",
        who=world.manager,
        app=hiring.application_id,
    )
    moved = await admin.post(
        f"/api/v1/recruiters/{world.chitra}/reassign-jobs", json={"recruiter_id": str(world.admin)}
    )
    assert moved.json() == {"jobs": 2}
    named = await one(
        admin_engine,
        "SELECT recruiter_id FROM applications WHERE id = :id",
        id=hiring.application_id,
    )
    assert named == world.manager
    asha = await admin.get(f"/api/v1/recruiters/{world.asha}")
    assert asha.json()["jobs"] == 2
    # Nothing left to move: no change, and no audit entry claiming one.
    again = await admin.post(
        f"/api/v1/recruiters/{world.chitra}/reassign-jobs", json={"recruiter_id": str(world.asha)}
    )
    assert (again.status_code, again.json()) == (200, {"jobs": 0})


async def test_one_jobs_interviews_follow_its_new_recruiter(
    admin: AsyncClient, admin_engine: AsyncEngine, make_hiring, make_user, world: World
) -> None:
    dev = await make_user(world.org, name="Dev Patel", roles=["recruiter"])
    hiring = await waiting(admin_engine, make_hiring, world.org, world.chitra)
    await interview(admin_engine, hiring, "scheduled")
    await interview(admin_engine, hiring, "cancelled")
    other = await waiting(admin_engine, make_hiring, world.org, world.chitra)
    for job in (hiring.job_id, other.job_id):
        await run(
            admin_engine,
            "UPDATE interviews SET recruiter_id = CASE status WHEN 'cancelled' "
            "THEN CAST(:manager AS uuid) ELSE CAST(:who AS uuid) END WHERE job_id = :job",
            manager=world.manager,
            who=world.chitra,
            job=job,
        )
    await run(
        admin_engine,
        "UPDATE applications SET recruiter_id = :who WHERE id = :app",
        who=world.chitra,
        app=hiring.application_id,
    )

    async def owners(job: UUID) -> dict[str, UUID]:
        async with admin_engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT status, recruiter_id FROM interviews WHERE job_id = :job"),
                {"job": job},
            )
            return {status: who for status, who in rows}

    path = f"/api/v1/jobs/{hiring.job_id}"
    changed = await admin.patch(path, json={"recruiter_id": str(dev)})
    assert changed.status_code == 200, changed.text
    # The one to come and the one held; the one somebody else was given stays with them.
    moved = {"scheduled": dev, "evaluated": dev, "cancelled": world.manager}
    assert await owners(hiring.job_id) == moved
    assert await owners(other.job_id) == {"evaluated": world.chitra}
    # A candidate given to a recruiter by name stays theirs: that is a choice of its own.
    named = "SELECT recruiter_id FROM applications WHERE id = :id"
    assert await one(admin_engine, named, id=hiring.application_id) == world.chitra
    entry = "SELECT details ->> 'reassigned_from' FROM audit_logs WHERE resource_id = :id"
    assert await one(admin_engine, entry, id=str(hiring.job_id)) == str(world.chitra)

    # Another change, or no recruiter at all, moves nothing.
    for body in ({"location": "Pune"}, {"recruiter_id": None}):
        assert (await admin.patch(path, json=body)).status_code == 200
        assert await owners(hiring.job_id) == moved


async def test_only_an_admin_gives_a_job_to_another_recruiter(
    signed_in, admin: AsyncClient, admin_engine: AsyncEngine, make_user, world: World
) -> None:
    dev = await make_user(world.org, name="Dev Patel", roles=["recruiter"])
    client = await signed_in(world.org, dev)
    mine = await client.post("/api/v1/jobs", json={"title": "Engineer", "recruiter_id": str(dev)})
    assert mine.status_code == 201, mine.text  # naming yourself changes nothing
    path = f"/api/v1/jobs/{mine.json()['id']}"

    # Not to somebody else, not to nobody, and not along with a change they may make.
    for body in (
        {"recruiter_id": str(world.asha)},
        {"recruiter_id": None},
        {"recruiter_id": str(world.asha), "location": "Pune"},
        {"recruiter_id": str(uuid7())},
    ):
        refused = await client.patch(path, json=body)
        assert (refused.status_code, refused.json()["code"]) == (403, "recruiter-admin-only")
    other = await client.post(
        "/api/v1/jobs", json={"title": "Analyst", "recruiter_id": str(world.asha)}
    )
    assert (other.status_code, other.json()["code"]) == (403, "recruiter-admin-only")
    count = "SELECT count(*) FROM jobs WHERE organization_id = :o AND title = 'Analyst'"
    assert await one(admin_engine, count, o=world.org) == 0
    after = (await client.get(path)).json()
    assert (after["recruiter_id"], after["location"], after["version"]) == (str(dev), None, 1)

    # The rest of the job stays theirs to edit, with the recruiter sent back as it was.
    saved = await client.patch(path, json={"recruiter_id": str(dev), "location": "Pune"})
    assert (saved.status_code, saved.json()["location"]) == (200, "Pune")
    given = await admin.patch(path, json={"recruiter_id": str(world.asha)})
    assert (given.status_code, given.json()["recruiter_id"]) == (200, str(world.asha))


async def test_jobs_go_only_to_someone_who_can_run_them(
    admin: AsyncClient, make_user, world: World
) -> None:
    disabled = await make_user(world.org, name="Farah Old", status="disabled", roles=["recruiter"])

    async def move(source: UUID, to: UUID) -> tuple[int, str]:
        answer = await admin.post(
            f"/api/v1/recruiters/{source}/reassign-jobs", json={"recruiter_id": str(to)}
        )
        return answer.status_code, answer.json().get("code", "")

    # Deactivated, not signed up yet, without the permission, of another organisation, nobody.
    for to in (disabled, world.bina, world.manager, world.stranger, uuid7()):
        assert await move(world.asha, to) == (422, "invalid-recruiter")
    assert await move(world.asha, world.asha) == (422, "invalid-recruiter")
    for source in (world.manager, world.stranger, uuid7()):
        assert await move(source, world.asha) == (404, "recruiter-not-found")
    assert (await admin.get(f"/api/v1/recruiters/{world.asha}")).json()["jobs"] == 2
