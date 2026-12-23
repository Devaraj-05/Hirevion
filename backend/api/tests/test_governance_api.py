"""Retention, legal holds and data-subject requests over HTTP (D5-1 SP-22; ADR-0056): the
organisation admin sets the policy, places and releases holds, exports a candidate's data and
erases it with a confirmed password; a hold blocks the erasure."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.db


class Blobs:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    async def delete(self, path: Any) -> None:
        self.deleted.append(str(path))

    async def delete_prefix(self, organization_id: UUID, prefix: str) -> int:
        return 0


@pytest.fixture
async def scene(make_organization, make_completed_interview, add_telemetry) -> Any:
    found = await make_completed_interview(await make_organization("Govern"))
    await add_telemetry(found)
    return found


@pytest.fixture
async def admin(signed_in, scene: Any, make_user) -> AsyncClient:
    org = scene.organization_id
    return await signed_in(org, await make_user(org, roles=["org_admin"]))


async def test_the_policy_reads_with_defaults_and_saves(admin: AsyncClient) -> None:
    got = await admin.get("/api/v1/organization/retention")
    assert got.status_code == 200 and got.json()["audit_logs"] == 365
    policy = {**got.json(), "screen_recordings": 30}
    saved = await admin.put("/api/v1/organization/retention", json=policy)
    assert saved.status_code == 200 and saved.json()["screen_recordings"] == 30
    assert (await admin.get("/api/v1/organization/retention")).json()["screen_recordings"] == 30
    short = await admin.put("/api/v1/organization/retention", json={**policy, "audit_logs": 30})
    assert short.status_code == 422


async def test_a_hold_blocks_erasure_until_released(
    admin: AsyncClient, scene: Any, api: Any
) -> None:
    api.state.storage = Blobs()
    candidate = str(scene.hiring.candidate_id)
    placed = await admin.post(
        "/api/v1/legal-holds",
        json={"subject_type": "candidate", "subject_id": candidate, "reason": "Claim 2026-41"},
    )
    assert placed.status_code == 201, placed.text
    listed = (await admin.get("/api/v1/legal-holds")).json()
    assert [h["subject_id"] for h in listed] == [candidate]
    # The list says whom each hold is about, so nobody has to know an id by heart.
    assert listed[0]["candidate_name"] and listed[0]["interview_reference"] is None
    assert placed.json()["candidate_name"] == listed[0]["candidate_name"]
    meeting = await admin.post(
        "/api/v1/legal-holds",
        json={
            "subject_type": "interview",
            "subject_id": str(scene.interview_id),
            "reason": "Dispute",
        },
    )
    assert meeting.status_code == 201, meeting.text
    assert meeting.json()["candidate_name"] == listed[0]["candidate_name"]
    assert meeting.json()["interview_reference"].startswith("IV-")
    await admin.post(f"/api/v1/legal-holds/{meeting.json()['id']}/release", json={"reason": "Done"})
    refused = await admin.post(f"/api/v1/candidates/{candidate}/erase")
    assert refused.status_code == 409 and refused.json()["code"] == "legal-hold"
    released = await admin.post(
        f"/api/v1/legal-holds/{placed.json()['id']}/release", json={"reason": "Settled"}
    )
    assert released.status_code == 200 and released.json()["released_at"]
    assert (await admin.get("/api/v1/legal-holds")).json() == []
    everything = {"released": "true"}
    assert len((await admin.get("/api/v1/legal-holds", params=everything)).json()) == 2
    erased = await admin.post(f"/api/v1/candidates/{candidate}/erase")
    assert erased.status_code == 200, erased.text
    assert erased.json()["interviews"] == 1
    gone = await admin.get(f"/api/v1/candidates/{candidate}/data-export")
    assert gone.status_code == 404
    # Released holds stay on record after an erasure, without a name.
    after = (await admin.get("/api/v1/legal-holds", params=everything)).json()
    assert [h["candidate_name"] for h in after] == [None, None]


async def test_erasure_needs_a_confirmed_password(
    signed_in, make_user, scene: Any, api: Any
) -> None:
    api.state.storage = Blobs()
    org = scene.organization_id
    stale = await signed_in(org, await make_user(org, roles=["org_admin"]), stepped_up=False)
    response = await stale.post(f"/api/v1/candidates/{scene.hiring.candidate_id}/erase")
    assert response.status_code == 403 and response.json()["code"] == "step-up-required"


async def test_a_candidates_data_downloads_as_one_json_file(admin: AsyncClient, scene: Any) -> None:
    response = await admin.get(f"/api/v1/candidates/{scene.hiring.candidate_id}/data-export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert "attachment" in response.headers["content-disposition"]
    assert response.headers["cache-control"] == "no-store"
    bundle = response.json()
    assert bundle["candidate_id"] == str(scene.hiring.candidate_id)
    assert bundle["tables"]["interviews"] and bundle["files"]
