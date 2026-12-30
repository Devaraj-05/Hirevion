"""The notification centre over HTTP (Q115; ADR-0152): what somebody is told is theirs alone, and
how they are told is theirs to say."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, get_args
from uuid import UUID

import pytest

from hirevion_api.notifications import NotificationEmail, NotificationKind
from hirevion_core.db.session import Database
from hirevion_core.notifications.kinds import EMAILS, KINDS
from hirevion_core.notifications.service import About, notify

ROOT = "/api/v1/notifications"
BY_ITSELF = {"X-Hirevion-Background": "1"}


def test_the_contract_names_every_kind() -> None:
    assert get_args(NotificationKind) == tuple(KINDS)
    assert get_args(NotificationEmail) == EMAILS


async def tell(
    db: Database, org: UUID, user: UUID, kind: str, about: About, group: str, **more: Any
) -> None:
    async with db.tenant(org) as session:
        await notify(session, org, kind, [user], about, group=group, **more)


@pytest.mark.db
async def test_the_bell_the_list_and_reading(
    signed_in, app_db: Database, make_organization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    org, recruiter = hiring.organization_id, hiring.recruiter_id
    client = await signed_in(org, recruiter)
    about = About(job_id=hiring.job_id)
    for _ in range(3):
        await tell(app_db, org, recruiter, "resumes_screened", about, "job")
    sign_in = About(data={"browser": "Edge", "system": "Windows", "session_id": "hidden"})
    await tell(app_db, org, recruiter, "new_sign_in", sign_in, "s")

    count = await client.get(f"{ROOT}/unread-count", headers=BY_ITSELF)
    assert count.json() == {"count": 2}
    listed = (await client.get(ROOT)).json()
    first, second = listed["items"]
    assert (first["kind"], first["link"], first["details"]) == (
        "new_sign_in",
        "/account",
        {"browser": "Edge", "system": "Windows"},
    )
    assert (second["kind"], second["count"], second["read"]) == ("resumes_screened", 3, False)
    assert second["job_title"] and second["link"] == f"/jobs/{hiring.job_id}?tab=ranking"
    page = (await client.get(ROOT, params={"limit": 1})).json()
    rest = await client.get(ROOT, params={"limit": 1, "cursor": page["next_cursor"]})
    assert [one["id"] for one in rest.json()["items"]] == [second["id"]]

    read = await client.patch(f"{ROOT}/{first['id']}", json={"read": True})
    assert read.status_code == 200 and read.json()["read"] is True
    unread = (await client.get(ROOT, params={"unread": True})).json()["items"]
    assert [one["id"] for one in unread] == [second["id"]]
    only = (await client.get(ROOT, params={"kind": "new_sign_in"})).json()["items"]
    assert [one["id"] for one in only] == [first["id"]]
    # What came after the list was read stays unread.
    before = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    assert (await client.post(f"{ROOT}/read-all", json={"until": before})).json() == {"count": 0}
    now = datetime.now(UTC).isoformat()
    assert (await client.post(f"{ROOT}/read-all", json={"until": now})).json() == {"count": 1}
    assert (await client.get(f"{ROOT}/unread-count")).json() == {"count": 0}
    assert (await client.delete(f"{ROOT}/{first['id']}")).status_code == 204
    assert len((await client.get(ROOT)).json()["items"]) == 1


@pytest.mark.db
async def test_somebody_elses_is_not_there(
    signed_in, app_db: Database, make_organization, make_user
) -> None:
    org, other_org = await make_organization("Acme"), await make_organization("Globex")
    owner = await make_user(org, roles=["recruiter"])
    await tell(app_db, org, owner, "new_sign_in", About(), "s")
    [mine] = (await (await signed_in(org, owner)).get(ROOT)).json()["items"]
    for where, roles in ((org, ["org_admin"]), (other_org, ["org_admin"])):
        stranger = await signed_in(where, await make_user(where, roles=roles))
        assert (await stranger.get(ROOT)).json()["items"] == []
        address = f"{ROOT}/{mine['id']}"
        assert (await stranger.patch(address, json={"read": True})).status_code == 404
        assert (await stranger.delete(address)).status_code == 404
        now = datetime.now(UTC).isoformat()
        assert (await stranger.post(f"{ROOT}/read-all", json={"until": now})).json()["count"] == 0
    assert (await (await signed_in(org, owner)).get(f"{ROOT}/unread-count")).json()["count"] == 1


@pytest.mark.db
async def test_the_settings_list_what_somebody_can_be_told_and_keep_what_they_chose(
    signed_in, make_organization, make_user, audit_count: Any
) -> None:
    org = await make_organization("Acme")
    recruiter = await signed_in(org, await make_user(org, roles=["recruiter"]))
    found = (await recruiter.get(f"{ROOT}/settings")).json()
    kinds = {one["kind"]: one for one in found["choices"]}
    assert kinds["help_requested"] == {"kind": "help_requested", "in_app": True, "email": "now"}
    assert kinds["resumes_screened"]["email"] == "off"
    # What a recruiter is never told of isn't offered.
    assert "budget_warning" not in kinds and "budget_warning" not in found["urgent"]
    assert found["quiet_hours"] == {"start": 1260, "end": 480}
    assert found["timezone"] is None and found["used_timezone"]

    wanted = {
        "choices": [{"kind": "resumes_screened", "in_app": False, "email": "daily"}],
        "timezone": "Europe/Berlin",
        "quiet_hours": None,
        "daily_at": 510,
    }
    saved = await recruiter.put(f"{ROOT}/settings", json=wanted)
    assert saved.status_code == 200, saved.text
    again = (await recruiter.get(f"{ROOT}/settings")).json()
    assert again == saved.json()
    kinds = {one["kind"]: one for one in again["choices"]}
    assert kinds["resumes_screened"] == {
        "kind": "resumes_screened",
        "in_app": False,
        "email": "daily",
    }
    assert kinds["help_requested"]["email"] == "now"
    assert (again["used_timezone"], again["quiet_hours"], again["daily_at"]) == (
        "Europe/Berlin",
        None,
        510,
    )
    assert await audit_count(org, "notifications.settings_changed") == 1

    for wrong in (
        {"timezone": "Mars/Olympus"},
        {"quiet_hours": {"start": 60, "end": 60}},
        {"daily_at": 1440},
    ):
        answer = await recruiter.put(f"{ROOT}/settings", json={**wanted, **wrong})
        assert answer.status_code == 422, wrong
