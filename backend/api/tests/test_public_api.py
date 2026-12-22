"""The public API and its keys (D6-1 SP-20; ADR-0063): keys are shown once and kept hashed;
each route needs its scope; a key sees its own organisation only; dead keys and other tenants
are refused alike; calls are rate-limited per key."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ids import uuid7

pytestmark = pytest.mark.db


@pytest.fixture
async def org(make_organization) -> UUID:  # type: ignore[no-untyped-def]
    return await make_organization("Acme")


@pytest.fixture
async def admin(signed_in, make_user, org: UUID) -> AsyncClient:  # type: ignore[no-untyped-def]
    return await signed_in(org, await make_user(org, roles=["org_admin"]))  # type: ignore[no-any-return]


@pytest.fixture
def anonymous(client_for, api: FastAPI) -> AsyncClient:  # type: ignore[no-untyped-def]
    return client_for(api)  # type: ignore[no-any-return]


async def new_key(
    admin: AsyncClient, *scopes: str, **extra: object
) -> tuple[str, dict[str, object]]:
    created = await admin.post(
        "/api/v1/organization/api-keys", json={"name": "ATS sync", "scopes": list(scopes), **extra}
    )
    assert created.status_code == 201, created.text
    body = created.json()
    return body["key"], body["api_key"]


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


async def seed_interview(admin_engine: AsyncEngine, hiring, *, evaluated: bool) -> UUID:  # type: ignore[no-untyped-def]
    interview = uuid7()
    now = datetime.now(UTC)
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO interviews (id, organization_id, number, application_id, "
                "candidate_id, job_id, template_id, template_version, status, starts_at, "
                "expires_at, duration_minutes, invited_at, completed_at) VALUES (:id, :org, 1, "
                ":app, :candidate, :job, :template, 1, 'completed', :starts, :expires, 30, "
                ":starts, :done)"
            ),
            {
                "id": interview,
                "org": hiring.organization_id,
                "app": hiring.application_id,
                "candidate": hiring.candidate_id,
                "job": hiring.job_id,
                "template": hiring.template_id,
                "starts": now - timedelta(hours=2),
                "expires": now + timedelta(days=1),
                "done": now - timedelta(hours=1),
            },
        )
        if evaluated:
            await conn.execute(
                text(
                    "INSERT INTO evaluations (id, organization_id, interview_id, sequence, "
                    "prompt_version, rubric_version, evaluation_version, status, overall_score, "
                    "skills, completed_at) VALUES (:id, :org, :iv, 1, 'p', 'r', 'e', 'ready', "
                    "7.5, CAST(:skills AS jsonb), now())"
                ),
                {
                    "id": uuid7(),
                    "org": hiring.organization_id,
                    "iv": interview,
                    "skills": json.dumps([{"skill": "Python", "score": 8.0}]),
                },
            )
    return interview


async def test_a_key_is_shown_once_kept_hashed_and_audited(
    admin: AsyncClient, admin_engine: AsyncEngine, org: UUID
) -> None:
    key, view = await new_key(admin, "jobs:read")
    assert key.startswith(str(view["prefix"])) and len(key) == len("hv_") + 12 + 1 + 43
    listed = (await admin.get("/api/v1/organization/api-keys")).json()
    assert [k["id"] for k in listed] == [view["id"]] and "key" not in listed[0]
    async with admin_engine.connect() as conn:
        stored = await conn.scalar(
            text("SELECT secret_hash FROM api_keys WHERE id = :id"), {"id": view["id"]}
        )
        audited = await conn.scalar(
            text(
                "SELECT count(*) FROM audit_logs WHERE organization_id = :org "
                "AND action = 'api_key.created'"
            ),
            {"org": org},
        )
    assert bytes(stored) == hashlib.sha256(key.encode()).digest() and audited == 1
    unknown = await admin.post(
        "/api/v1/organization/api-keys", json={"name": "x", "scopes": ["jobs:write"]}
    )
    assert unknown.status_code == 422


async def test_each_route_needs_its_scope(
    admin: AsyncClient,
    anonymous: AsyncClient,
    admin_engine: AsyncEngine,
    make_hiring,
    org: UUID,  # type: ignore[no-untyped-def]
) -> None:
    hiring = await make_hiring(org)
    interview = await seed_interview(admin_engine, hiring, evaluated=True)
    jobs_only, _ = await new_key(admin, "jobs:read")
    everything, _ = await new_key(
        admin, "jobs:read", "candidates:read", "interviews:read", "results:read"
    )
    routes = {
        "jobs:read": "/api/v1/public/jobs",
        "candidates:read": f"/api/v1/public/jobs/{hiring.job_id}/applications",
        "interviews:read": "/api/v1/public/interviews",
        "results:read": f"/api/v1/public/interviews/{interview}/result",
    }
    for scope, path in routes.items():
        allowed = await anonymous.get(path, headers=bearer(everything))
        assert allowed.status_code == 200, (scope, allowed.text)
        limited = await anonymous.get(path, headers=bearer(jobs_only))
        expected = 200 if scope == "jobs:read" else 403
        assert limited.status_code == expected, scope
        if expected == 403:
            assert limited.json()["code"] == "insufficient-scope"
    jobs = (await anonymous.get(routes["jobs:read"], headers=bearer(everything))).json()
    assert [job["id"] for job in jobs["items"]] == [str(hiring.job_id)]
    apps = (await anonymous.get(routes["candidates:read"], headers=bearer(everything))).json()
    assert apps["items"][0]["candidate"]["name"] == "Asha Rao"
    result = (await anonymous.get(routes["results:read"], headers=bearer(everything))).json()
    assert result["overall_score"] == 7.5 and result["skills"] == [
        {"skill": "Python", "score": 8.0}
    ]


async def test_no_key_a_wrong_key_and_a_revoked_key_are_refused_alike(
    admin: AsyncClient, anonymous: AsyncClient
) -> None:
    key, view = await new_key(admin, "jobs:read")
    assert (await anonymous.get("/api/v1/public/jobs")).status_code == 401
    forged = key[:-4] + ("aaaa" if not key.endswith("aaaa") else "bbbb")
    wrong = await anonymous.get("/api/v1/public/jobs", headers=bearer(forged))
    assert wrong.status_code == 401 and wrong.headers["www-authenticate"].startswith("Bearer")
    assert (await anonymous.get("/api/v1/public/jobs", headers=bearer(key))).status_code == 200
    revoked = await admin.delete(f"/api/v1/organization/api-keys/{view['id']}")
    assert revoked.status_code == 200 and revoked.json()["revoked_at"]
    assert (await anonymous.get("/api/v1/public/jobs", headers=bearer(key))).status_code == 401


async def test_an_expired_key_and_a_suspended_organisation_are_refused(
    admin: AsyncClient, anonymous: AsyncClient, admin_engine: AsyncEngine, org: UUID
) -> None:
    key, view = await new_key(admin, "jobs:read")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE api_keys SET expires_at = now() - interval '1 minute' WHERE id = :id"),
            {"id": view["id"]},
        )
    assert (await anonymous.get("/api/v1/public/jobs", headers=bearer(key))).status_code == 401
    other, _ = await new_key(admin, "jobs:read")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organizations SET status = 'suspended' WHERE id = :org"), {"org": org}
        )
    assert (await anonymous.get("/api/v1/public/jobs", headers=bearer(other))).status_code == 401


async def test_a_key_sees_only_its_own_organisation(
    admin: AsyncClient,
    anonymous: AsyncClient,
    make_hiring,  # type: ignore[no-untyped-def]
    make_organization,  # type: ignore[no-untyped-def]
) -> None:
    elsewhere = await make_organization("Elsewhere")
    theirs = await make_hiring(elsewhere)
    key, _ = await new_key(admin, "jobs:read", "candidates:read")
    jobs = (await anonymous.get("/api/v1/public/jobs", headers=bearer(key))).json()
    assert str(theirs.job_id) not in {job["id"] for job in jobs["items"]}
    other = await anonymous.get(
        f"/api/v1/public/jobs/{theirs.job_id}/applications", headers=bearer(key)
    )
    assert other.status_code == 404


async def test_a_result_is_not_ready_until_evaluated(
    admin: AsyncClient,
    anonymous: AsyncClient,
    admin_engine: AsyncEngine,
    make_hiring,
    org: UUID,  # type: ignore[no-untyped-def]
) -> None:
    hiring = await make_hiring(org)
    interview = await seed_interview(admin_engine, hiring, evaluated=False)
    key, _ = await new_key(admin, "results:read")
    pending = await anonymous.get(
        f"/api/v1/public/interviews/{interview}/result", headers=bearer(key)
    )
    assert pending.status_code == 404 and pending.json()["code"] == "result-not-ready"


async def test_a_result_without_an_overall_score_says_why(
    admin: AsyncClient,
    anonymous: AsyncClient,
    admin_engine: AsyncEngine,
    make_hiring,
    org: UUID,  # type: ignore[no-untyped-def]
) -> None:
    """Too little was assessed (ADR-0107): null with a reason, never 0 or the provisional figure."""
    hiring = await make_hiring(org)
    interview = await seed_interview(admin_engine, hiring, evaluated=True)
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE evaluations SET overall_score = NULL, withheld_reason = 'low_coverage', "
                "summary = CAST(:summary AS jsonb) WHERE interview_id = :iv"
            ),
            {"iv": interview, "summary": json.dumps({"overall": {"provisional": 8.25}})},
        )
    key, _ = await new_key(admin, "results:read")
    response = await anonymous.get(
        f"/api/v1/public/interviews/{interview}/result", headers=bearer(key)
    )
    result = response.json()
    assert result["overall_score"] is None and result["withheld_reason"] == "low_coverage"
    assert "8.25" not in response.text


async def test_calls_are_rate_limited_per_key(
    admin: AsyncClient, anonymous: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hirevion_api import public_api
    from hirevion_core.ratelimit import RateRule

    monkeypatch.setattr(
        public_api, "PUBLIC_RATE", RateRule("apikeytest", limit=2, period_seconds=60)
    )
    key, _ = await new_key(admin, "jobs:read")
    first = await anonymous.get("/api/v1/public/jobs", headers=bearer(key))
    assert "ratelimit" in {h.lower() for h in first.headers}
    await anonymous.get("/api/v1/public/jobs", headers=bearer(key))
    third = await anonymous.get("/api/v1/public/jobs", headers=bearer(key))
    assert third.status_code == 429 and third.headers["retry-after"]


async def test_the_result_is_the_interviews_own_evaluation_with_human_changes(
    admin: AsyncClient,
    anonymous: AsyncClient,
    admin_engine: AsyncEngine,
    make_hiring,  # type: ignore[no-untyped-def]
    org: UUID,
) -> None:
    hiring = await make_hiring(org)
    interview = await seed_interview(admin_engine, hiring, evaluated=True)
    async with admin_engine.begin() as conn:
        # A calibration re-run with other scores must not replace the interview's own.
        await conn.execute(
            text(
                "INSERT INTO evaluations (id, organization_id, interview_id, sequence, kind, "
                "prompt_version, rubric_version, evaluation_version, status, overall_score, "
                "skills, completed_at) VALUES (:id, :org, :iv, 2, 'rerun', 'p', 'r', 'e', "
                "'ready', 2.0, CAST(:skills AS jsonb), now())"
            ),
            {
                "id": uuid7(),
                "org": org,
                "iv": interview,
                "skills": json.dumps([{"skill": "Python", "score": 1.0}]),
            },
        )
    key, _ = await new_key(admin, "results:read")
    result = (
        await anonymous.get(f"/api/v1/public/interviews/{interview}/result", headers=bearer(key))
    ).json()
    assert result["overall_score"] == 7.5
    assert result["skills"] == [{"skill": "Python", "score": 8.0}]


async def test_errors_keep_the_rate_headers(admin: AsyncClient, anonymous: AsyncClient) -> None:
    key, _ = await new_key(admin, "jobs:read")
    refused = await anonymous.get("/api/v1/public/interviews", headers=bearer(key))
    assert refused.status_code == 403
    assert "ratelimit" in {h.lower() for h in refused.headers}


async def test_expired_keys_do_not_count_toward_the_limit(
    admin: AsyncClient, admin_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from hirevion_core import api_keys

    monkeypatch.setattr(api_keys, "MAX_KEYS", 2)
    _, first = await new_key(admin, "jobs:read")
    await new_key(admin, "jobs:read")
    full = await admin.post(
        "/api/v1/organization/api-keys", json={"name": "third", "scopes": ["jobs:read"]}
    )
    assert full.status_code == 422
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE api_keys SET expires_at = now() - interval '1 minute' WHERE id = :id"),
            {"id": first["id"]},
        )
    await new_key(admin, "jobs:read")
