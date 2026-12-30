"""The candidate's own say over HTTP: being kept for future jobs (Q102, ADR-0144) and protected
details (Q95, ADR-0143), and that no other door leads to them."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.portal.cookies import PORTAL_CSRF_COOKIE
from hirevion_core.db.session import Database

from .test_portal_api import app, portal, signed_in_candidate  # noqa: F401  (fixtures)

pytestmark = pytest.mark.db

SETTINGS = {
    "enabled": True,
    "country": "IN",
    "questions": ["sex", "caste_category"],
    "least_group": 10,
    "keep_days": 365,
    "advice_taken": True,
    "advice_note": "Read by counsel.",
}


async def change(client: AsyncClient, method: str, path: str, body: Any = None) -> Response:
    headers = {"X-CSRF-Token": client.cookies.get(PORTAL_CSRF_COOKIE) or ""}
    return await client.request(method, f"/api/v1{path}", json=body, headers=headers)


async def resume_for(engine: AsyncEngine, org: UUID, hiring: Any) -> None:
    """A read resume, as the pipeline leaves it."""
    parse = {
        "name": {"value": "Asha Rao", "quote": "Asha Rao"},
        "skills": [{"name": "Python", "quote": "Python"}],
        "positions": [],
        "sections": [],
        "model": "fake",
        "dropped": 0,
    }
    async with engine.begin() as conn:
        document = await conn.scalar(
            text(
                "INSERT INTO documents (id, organization_id, kind, job_id, candidate_id, sha256, "
                "text, status, extraction) VALUES (gen_random_uuid(), :org, 'resume', :job, :who, "
                ":sha, E'Asha Rao\\nSkills\\nPython', 'parsed', cast(:parse AS jsonb)) RETURNING id"
            ),
            {
                "org": org,
                "job": hiring.job_id,
                "who": hiring.candidate_id,
                "sha": hiring.candidate_id.hex * 2,
                "parse": json.dumps(parse),
            },
        )
        await conn.execute(
            text("UPDATE candidates SET resume_document_id = :doc WHERE id = :who"),
            {"doc": document, "who": hiring.candidate_id},
        )


async def test_from_the_candidates_yes_to_their_application_for_a_new_job(
    portal: Any,  # noqa: F811
    app_db: Database,
    admin_engine: AsyncEngine,
    signed_in: Any,
    make_organization: Any,
    make_hiring: Any,
    audit_count: Any,
) -> None:
    org = await make_organization("Acme")
    candidate, hiring, _, _ = await signed_in_candidate(
        portal, app_db, admin_engine, make_hiring, org
    )
    await resume_for(admin_engine, org, hiring)
    new = await make_hiring(org, recruiter_id=hiring.recruiter_id, candidate_name="Ravi Kumar")
    recruiter = await signed_in(org, hiring.recruiter_id)
    search = f"/api/v1/jobs/{new.job_id}/past-candidates"

    before = (await candidate.get("/api/v1/portal/future-jobs")).json()
    assert before["kept"] is False
    assert "Acme" in before["wording"]
    assert (await recruiter.get(search)).json()["total"] == 0
    refused = await change(candidate, "PUT", "/portal/future-jobs", {"notice_version": "older"})
    assert (refused.status_code, refused.json()["code"]) == (409, "notice-changed")
    agreed = await change(
        candidate, "PUT", "/portal/future-jobs", {"notice_version": before["notice_version"]}
    )
    assert agreed.status_code == 200 and agreed.json()["kept"] is True

    found = (await recruiter.get(search)).json()
    [person] = found["items"]
    assert person["candidate_id"] == str(hiring.candidate_id) and found["total"] == 1
    assert person["can_invite"] is True and person["contact"] is None
    assert [e["job_title"] for e in person["earlier"]] == ["Backend Engineer"]

    letter = {"candidate_id": person["candidate_id"], **found["invite_letter"]}
    asked = await recruiter.post(f"{search}/invite", json=letter)
    assert asked.status_code == 200, asked.text
    assert asked.json() == {
        "candidate_id": person["candidate_id"],
        "application_id": None,
        "status": "waiting",
    }
    again = await recruiter.post(f"{search}/invite", json=letter)
    assert again.json()["code"] == "already-contacted"
    [invitation] = (await candidate.get("/api/v1/portal/future-jobs")).json()["invitations"]
    yes = await change(
        candidate,
        "POST",
        f"/portal/future-jobs/invitations/{invitation['id']}/reply",
        {"accept": True},
    )
    assert yes.status_code == 200 and yes.json()["invitations"] == []
    async with admin_engine.connect() as conn:
        source = await conn.scalar(
            text("SELECT source FROM applications WHERE job_id = :job AND candidate_id = :who"),
            {"job": new.job_id, "who": hiring.candidate_id},
        )
    assert source == "past_candidates"
    for action in (
        "consent.given",
        "candidate.invited_to_apply",
        "candidate.invitation_accepted",
    ):
        assert await audit_count(org, action) == 1, action

    back = await change(candidate, "DELETE", "/portal/future-jobs")
    assert back.status_code == 200 and back.json()["kept"] is False
    another = await make_hiring(org, recruiter_id=hiring.recruiter_id, candidate_name="Meera Iyer")
    gone = await recruiter.get(f"/api/v1/jobs/{another.job_id}/past-candidates")
    assert (gone.json()["items"], gone.json()["total"]) == ([], 0)


async def test_protected_details_are_for_the_person_alone(
    portal: Any,  # noqa: F811
    app_db: Database,
    admin_engine: AsyncEngine,
    signed_in: Any,
    make_organization: Any,
    make_hiring: Any,
    make_user: Any,
    audit_count: Any,
) -> None:
    org = await make_organization("Acme")
    candidate, hiring, _, _ = await signed_in_candidate(
        portal, app_db, admin_engine, make_hiring, org
    )
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))
    recruiter = await signed_in(org, hiring.recruiter_id)
    own = "/portal/protected-details"
    # Off until an admin switches it on.
    assert (await candidate.get(f"/api/v1{own}")).status_code == 404
    year = datetime.now(UTC).year
    figures = f"/api/v1/analytics/group-figures?year={year}"
    assert (await admin.get(figures)).json()["code"] == "not-switched-on"
    unread = await admin.put(
        "/api/v1/organization/protected-details", json={**SETTINGS, "advice_taken": False}
    )
    assert (unread.status_code, unread.json()["code"]) == (409, "legal-advice-required")
    turned_on = await admin.put("/api/v1/organization/protected-details", json=SETTINGS)
    assert turned_on.status_code == 200, turned_on.text
    assert turned_on.json()["advice_confirmed_by"] == "Test User"

    asked = await candidate.get(f"/api/v1{own}")
    assert asked.headers["cache-control"] == "no-store"
    form = asked.json()
    assert [q["question"] for q in form["questions"]] == ["sex", "caste_category"]
    assert form["answers"] == {} and form["declined"] == "prefer_not_to_say"
    saved = await change(
        candidate,
        "PUT",
        own,
        {
            "answers": {"sex": "female", "caste_category": "prefer_not_to_say"},
            "agreed": True,
            "notice_version": form["notice_version"],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["answers"] == {"sex": "female", "caste_category": "prefer_not_to_say"}

    # Nobody else gets there: not a recruiter, not by the person's own pages, not in an export.
    for client in (recruiter, admin):
        assert (await client.get(f"/api/v1{own}")).status_code == 401
        for page in (
            f"/api/v1/candidates/{hiring.candidate_id}",
            f"/api/v1/candidates/{hiring.candidate_id}/360",
            f"/api/v1/candidates/{hiring.candidate_id}/timeline",
        ):
            seen = (await client.get(page)).text
            assert "female" not in seen and "caste" not in seen and "protected_details" not in seen
    assert (await recruiter.get(figures)).status_code == 403
    assert (await recruiter.get("/api/v1/organization/protected-details")).status_code == 403
    # One person is far too few for any figure, so not even their number shows.
    shown = await admin.get(figures)
    assert shown.status_code == 200, shown.text
    assert shown.json()["as_of"] is None and shown.json()["questions"] == []
    assert await audit_count(org, "protected_details.figures_viewed") == 1
    sheet = await admin.get(f"/api/v1/analytics/group-figures/audit?year={year}")
    assert sheet.status_code == 200 and sheet.text.startswith("table,measure,category")

    assert (await change(candidate, "DELETE", own)).status_code == 204
    assert (await candidate.get(f"/api/v1{own}")).json()["answers"] == {}
    async with admin_engine.connect() as conn:
        left = text("SELECT count(*) FROM protected_details.answers WHERE organization_id = :org")
        assert await conn.scalar(left, {"org": org}) == 0
