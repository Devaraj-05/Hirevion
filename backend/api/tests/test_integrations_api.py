"""ATS integrations over HTTP (D6-2 SP-20; ADR-0064): credentials sealed and never shown; a sync
pulls jobs and candidates once (a second run creates nothing), pushes results once per
evaluation, and records failures instead of raising them."""

from __future__ import annotations

import base64
import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ids import uuid7
from hirevion_core.integrations.crypto import IntegrationSettings

pytestmark = pytest.mark.db

CONFIG: dict[str, Any] = {
    "base_url": "https://ats.example.test/api",
    "auth": {"scheme": "bearer"},
    "jobs": {
        "path": "/jobs",
        "items": "/jobs",
        "fields": {"external_id": "/id", "title": "/title"},
    },
    "candidates": {
        "path": "/jobs/{job_id}/apps",
        "items": "/apps",
        "fields": {
            "application_external_id": "/id",
            "external_id": "/person/id",
            "name": "/person/name",
            "email": "/person/email",
        },
    },
    "results": {"path": "/apps/{application_id}/result", "fields": {"score": "overall_score"}},
}


class MockAts:
    def __init__(self) -> None:
        self.pushed: list[dict[str, Any]] = []
        self.fail = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.fail:
            return httpx.Response(503)
        if request.headers.get("authorization") != "Bearer tok":
            return httpx.Response(401)
        if request.url.path == "/api/jobs":
            return httpx.Response(200, json={"jobs": [{"id": "J1", "title": "Data Engineer"}]})
        if request.url.path == "/api/jobs/J1/apps":
            person = {"id": "P1", "name": "Ravi Kumar", "email": "ravi@example.test"}
            return httpx.Response(200, json={"apps": [{"id": "A1", "person": person}]})
        if request.method == "POST" and request.url.path == "/api/apps/A1/result":
            self.pushed.append(json.loads(request.content))
            return httpx.Response(201)
        return httpx.Response(404)


@pytest.fixture
def ats(api: FastAPI) -> MockAts:
    mock = MockAts()
    key = base64.b64encode(os.urandom(32)).decode()
    api.state.integrations = IntegrationSettings(integrations_key=key)  # type: ignore[call-arg]
    api.state.integration_transport = httpx.MockTransport(mock)
    return mock


@pytest.fixture
async def org(make_organization) -> UUID:  # type: ignore[no-untyped-def]
    return await make_organization("Acme")


@pytest.fixture
async def admin(signed_in, make_user, org: UUID) -> AsyncClient:  # type: ignore[no-untyped-def]
    return await signed_in(org, await make_user(org, roles=["org_admin"]))  # type: ignore[no-any-return]


async def connect(admin: AsyncClient) -> dict[str, Any]:
    created = await admin.post(
        "/api/v1/organization/integrations",
        json={
            "provider": "custom_rest",
            "name": "Our ATS",
            "config": CONFIG,
            "secrets": {"token": "tok"},
        },
    )
    assert created.status_code == 201, created.text
    body: dict[str, Any] = created.json()
    return body


async def count(engine: AsyncEngine, sql: str, **params: object) -> int:
    async with engine.connect() as conn:
        return int(await conn.scalar(text(sql), params) or 0)


async def test_credentials_are_sealed_never_shown_and_creation_is_audited(
    admin: AsyncClient, ats: MockAts, admin_engine: AsyncEngine, org: UUID
) -> None:
    created = await connect(admin)
    assert created["has_secrets"] is True and "tok" not in json.dumps(created)
    async with admin_engine.connect() as conn:
        sealed = await conn.scalar(
            text("SELECT sealed_secrets FROM integrations WHERE id = :id"), {"id": created["id"]}
        )
    assert b"tok" not in bytes(sealed)
    assert (
        await count(
            admin_engine,
            "SELECT count(*) FROM audit_logs WHERE organization_id = :org "
            "AND action = 'integration.created'",
            org=org,
        )
        == 1
    )
    listed = (await admin.get("/api/v1/organization/integrations")).json()
    assert "tok" not in json.dumps(listed)


async def test_a_sync_imports_once_and_pushes_each_result_once(
    admin: AsyncClient,
    ats: MockAts,
    admin_engine: AsyncEngine,
    org: UUID,
    make_hiring,  # type: ignore[no-untyped-def]
) -> None:
    template = (await make_hiring(org)).template_id  # an interview template to interview from
    integration = await connect(admin)
    sync = f"/api/v1/organization/integrations/{integration['id']}/sync"
    first = (await admin.post(sync)).json()
    assert first["status"] == "succeeded", first
    assert first["counts"] == {
        "jobs_created": 1,
        "candidates_created": 1,
        "applications_created": 1,
    }
    second = (await admin.post(sync)).json()
    assert second["status"] == "succeeded" and second["counts"] == {}
    assert (
        await count(
            admin_engine,
            "SELECT count(*) FROM jobs WHERE organization_id = :o AND title = 'Data Engineer' "
            "AND status = 'draft'",
            o=org,
        )
        == 1
    )
    assert (
        await count(
            admin_engine,
            "SELECT count(*) FROM applications WHERE organization_id = :o AND source = 'ats' "
            "AND stage = 'uploaded'",
            o=org,
        )
        == 1
    )
    async with admin_engine.begin() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT a.id, a.candidate_id, a.job_id FROM applications a "
                    "WHERE a.organization_id = :o AND a.source = 'ats'"
                ),
                {"o": org},
            )
        ).one()
        interview = uuid7()
        now = datetime.now(UTC)
        await conn.execute(
            text(
                "INSERT INTO interviews (id, organization_id, number, application_id, "
                "candidate_id, job_id, template_id, template_version, status, starts_at, "
                "expires_at, "
                "duration_minutes, completed_at) VALUES (:id, :o, 1, :app, :cand, :job, :t, 1, "
                "'completed', :s, :e, 30, :s)"
            ),
            {
                "id": interview,
                "o": org,
                "app": row.id,
                "cand": row.candidate_id,
                "job": row.job_id,
                "t": template,
                "s": now - timedelta(hours=1),
                "e": now + timedelta(days=1),
            },
        )
        await conn.execute(
            text(
                "INSERT INTO evaluations (id, organization_id, interview_id, sequence, "
                "prompt_version, rubric_version, evaluation_version, status, overall_score, "
                "completed_at) VALUES (:id, :o, :iv, 1, 'p', 'r', 'e', 'ready', 6.5, now())"
            ),
            {"id": uuid7(), "o": org, "iv": interview},
        )
    third = (await admin.post(sync)).json()
    assert third["counts"] == {"results_pushed": 1}
    assert ats.pushed == [{"score": 6.5}]
    fourth = (await admin.post(sync)).json()
    assert fourth["counts"] == {} and len(ats.pushed) == 1


async def test_a_failing_ats_is_recorded_not_raised(
    admin: AsyncClient, ats: MockAts, org: UUID
) -> None:
    integration = await connect(admin)
    ats.fail = True
    run = (await admin.post(f"/api/v1/organization/integrations/{integration['id']}/sync")).json()
    assert run["status"] == "failed" and "503" in run["error"]
    listed = (await admin.get("/api/v1/organization/integrations")).json()
    assert "503" in listed[0]["last_error"]
    runs = (await admin.get(f"/api/v1/organization/integrations/{integration['id']}/runs")).json()
    assert [r["status"] for r in runs] == ["failed"]


async def test_bad_mappings_and_a_missing_key_are_refused(
    admin: AsyncClient, api: FastAPI, ats: MockAts
) -> None:
    bad = await admin.post(
        "/api/v1/organization/integrations",
        json={
            "provider": "custom_rest",
            "name": "x",
            "config": {"base_url": "https://a.test"},
            "secrets": {"token": "t"},
        },
    )
    assert bad.status_code == 422
    no_secret = await admin.post(
        "/api/v1/organization/integrations",
        json={"provider": "custom_rest", "name": "x", "config": CONFIG, "secrets": {}},
    )
    assert no_secret.status_code == 422
    api.state.integrations = IntegrationSettings(integrations_key="")  # type: ignore[call-arg]
    missing = await admin.post(
        "/api/v1/organization/integrations",
        json={"provider": "custom_rest", "name": "x", "config": CONFIG, "secrets": {"token": "t"}},
    )
    assert missing.status_code == 503 and missing.json()["code"] == "integrations-key-missing"


async def test_switching_off_stops_syncs_and_removing_keeps_imported_records(
    admin: AsyncClient, ats: MockAts, admin_engine: AsyncEngine, org: UUID
) -> None:
    integration = await connect(admin)
    path = f"/api/v1/organization/integrations/{integration['id']}"
    await admin.post(f"{path}/sync")
    off = await admin.patch(path, json={"enabled": False})
    assert off.status_code == 200 and off.json()["enabled"] is False
    assert (await admin.post(f"{path}/sync")).status_code == 422
    assert (await admin.delete(path)).status_code == 204
    assert (
        await count(admin_engine, "SELECT count(*) FROM jobs WHERE organization_id = :o", o=org)
        == 1
    )
    assert (
        await count(
            admin_engine, "SELECT count(*) FROM integration_links WHERE organization_id = :o", o=org
        )
        == 0
    )


async def test_the_token_never_follows_a_new_address(admin: AsyncClient, ats: MockAts) -> None:
    integration = await connect(admin)
    path = f"/api/v1/organization/integrations/{integration['id']}"
    moved = {**CONFIG, "base_url": "https://elsewhere.example.test/api"}
    refused = await admin.patch(path, json={"config": moved})
    assert refused.status_code == 422 and refused.json()["code"] == "secrets-required"
    accepted = await admin.patch(path, json={"config": moved, "secrets": {"token": "new"}})
    assert accepted.status_code == 200
    kept = await admin.patch(path, json={"name": None, "enabled": None})
    assert kept.status_code == 200 and kept.json()["name"] == "Our ATS" and kept.json()["enabled"]


async def test_unreadable_credentials_and_a_refused_host_are_recorded_runs(
    admin: AsyncClient, api: FastAPI, ats: MockAts
) -> None:
    integration = await connect(admin)
    sync = f"/api/v1/organization/integrations/{integration['id']}/sync"
    api.state.integrations = IntegrationSettings(  # type: ignore[call-arg]
        integrations_key=base64.b64encode(os.urandom(32)).decode()
    )
    unreadable = (await admin.post(sync)).json()
    assert unreadable["status"] == "failed" and "enter them again" in unreadable["error"]
    other = await connect(admin)
    api.state.integration_transport = None  # the real network path: the host is checked
    await admin.patch(
        f"/api/v1/organization/integrations/{other['id']}",
        json={
            "config": {**CONFIG, "base_url": "https://localhost/api"},
            "secrets": {"token": "tok"},
        },
    )
    refused = (await admin.post(f"/api/v1/organization/integrations/{other['id']}/sync")).json()
    assert refused["status"] == "failed" and "public address" in refused["error"]


async def test_closed_jobs_odd_records_and_missing_fields_are_handled(
    admin: AsyncClient, api: FastAPI, ats: MockAts, admin_engine: AsyncEngine, org: UUID
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/jobs":
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {"id": "J1", "title": "Data Engineer", "status": "open"},
                        {"id": "J2", "title": "Archived role", "status": "closed"},
                        {"id": "X" * 250, "title": "Id too long"},
                    ]
                },
            )
        person = {"id": "P1", "name": "Ravi Kumar", "email": "ravi@example.test"}
        return httpx.Response(200, json={"apps": [{"id": "A1", "person": person}]})

    api.state.integration_transport = httpx.MockTransport(answer)
    config = {
        **CONFIG,
        "jobs": {
            **CONFIG["jobs"],
            "fields": {**CONFIG["jobs"]["fields"], "state": "/status"},
            "closed_values": ["closed"],
        },
    }
    created = await admin.post(
        "/api/v1/organization/integrations",
        json={
            "provider": "custom_rest",
            "name": "Our ATS",
            "config": config,
            "secrets": {"token": "tok"},
        },
    )
    sync = f"/api/v1/organization/integrations/{created.json()['id']}/sync"
    run = (await admin.post(sync)).json()
    assert run["status"] == "succeeded"
    assert run["counts"]["jobs_created"] == 1 and run["counts"]["jobs_skipped"] == 1
    assert (
        await count(
            admin_engine,
            "SELECT count(*) FROM jobs WHERE organization_id = :o AND title = 'Archived role'",
            o=org,
        )
        == 0
    )
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE jobs SET location = 'Bengaluru' "
                "WHERE organization_id = :o AND title = 'Data Engineer'"
            ),
            {"o": org},
        )
    await admin.post(sync)
    assert (
        await count(
            admin_engine,
            "SELECT count(*) FROM jobs WHERE organization_id = :o AND location = 'Bengaluru'",
            o=org,
        )
        == 1
    )


async def test_a_connection_test_says_what_works_and_changes_nothing(
    admin: AsyncClient, api: FastAPI, ats: MockAts, admin_engine: AsyncEngine, org: UUID
) -> None:
    integration = await connect(admin)
    path = f"/api/v1/organization/integrations/{integration['id']}"
    await admin.patch(path, json={"enabled": False})  # it can be tested before it is used
    good = await admin.post(f"{path}/test")
    assert good.status_code == 200, good.text
    assert good.json() == {
        "works": True,
        "parts": [
            {"part": "jobs", "outcome": "ok", "detail": None},
            {"part": "applications", "outcome": "ok", "detail": None},
        ],
    }
    assert (
        await count(admin_engine, "SELECT count(*) FROM jobs WHERE organization_id = :o", o=org)
        == 0
    )
    assert ats.pushed == []

    api.state.integration_transport = httpx.MockTransport(lambda request: httpx.Response(401))
    refused = (await admin.post(f"{path}/test")).json()
    assert refused["works"] is False
    assert [(p["part"], p["outcome"]) for p in refused["parts"]] == [("jobs", "credentials")]
    assert "tok" not in refused["parts"][0]["detail"].split()
    assert (await admin.get(f"{path}/runs")).json() == []  # a test isn't a sync
    [row] = (await admin.get("/api/v1/organization/integrations")).json()
    assert row["last_error"] is None and row["last_sync_at"] is None
    async with admin_engine.connect() as conn:
        audited = await conn.scalars(
            text(
                "SELECT details->>'works' FROM audit_logs WHERE organization_id = :o "
                "AND action = 'integration.tested' ORDER BY id"
            ),
            {"o": org},
        )
        assert list(audited) == ["true", "false"]


async def test_a_connection_test_reaches_no_private_address_and_names_unreadable_credentials(
    admin: AsyncClient, api: FastAPI, ats: MockAts
) -> None:
    integration = await connect(admin)
    path = f"/api/v1/organization/integrations/{integration['id']}"
    api.state.integration_transport = None  # the real network path
    await admin.patch(
        path,
        json={
            "config": {**CONFIG, "base_url": "https://localhost/api"},
            "secrets": {"token": "tok"},
        },
    )
    [private] = (await admin.post(f"{path}/test")).json()["parts"]
    assert private["outcome"] == "address" and "public address" in private["detail"]
    api.state.integrations = IntegrationSettings(  # type: ignore[call-arg]
        integrations_key=base64.b64encode(os.urandom(32)).decode()
    )
    [unreadable] = (await admin.post(f"{path}/test")).json()["parts"]
    assert unreadable["outcome"] == "settings" and "enter them again" in unreadable["detail"]


async def test_only_those_who_manage_connections_of_the_same_organization_can_test_one(
    admin: AsyncClient,
    ats: MockAts,
    org: UUID,
    make_user,  # type: ignore[no-untyped-def]
    make_organization,  # type: ignore[no-untyped-def]
    signed_in,  # type: ignore[no-untyped-def]
) -> None:
    integration = await connect(admin)
    path = f"/api/v1/organization/integrations/{integration['id']}/test"
    recruiter = await signed_in(org, await make_user(org, roles=["recruiter"]))
    assert (await recruiter.post(path)).status_code == 403
    other = await make_organization("Other")
    stranger = await signed_in(other, await make_user(other, roles=["org_admin"]))
    assert (await stranger.post(path)).status_code == 404


async def test_a_new_sign_in_address_needs_the_credentials_again(
    admin: AsyncClient, ats: MockAts
) -> None:
    created = await admin.post(
        "/api/v1/organization/integrations",
        json={
            "provider": "greenhouse",
            "name": "Greenhouse",
            "config": {},
            "secrets": {"client_id": "id", "client_secret": "hidden"},
        },
    )
    assert created.status_code == 201, created.text
    moved = await admin.patch(
        f"/api/v1/organization/integrations/{created.json()['id']}",
        json={"config": {"token_url": "https://elsewhere.example.test/token"}},
    )
    assert moved.status_code == 422 and moved.json()["code"] == "secrets-required"
