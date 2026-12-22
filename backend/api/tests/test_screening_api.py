"""Screening configuration, results, actions and export over HTTP (SP-05 Task 5)."""

import csv
from collections.abc import Awaitable, Callable
from io import BytesIO, StringIO
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from openpyxl import load_workbook
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.candidates import profiles
from hirevion_core.db.session import Database
from hirevion_core.documents.resume import ResumeResult
from hirevion_core.models import Application, Document, OutboxEvent
from hirevion_core.screening.runner import SCREENING_TOPIC, handle_screening_event

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
PEOPLE = (("=Asha Rao", ["Python"], 90), ("Ravi Kumar", [], 20))


@pytest.fixture
async def acme(make_organization: MakeOrganization) -> UUID:
    return await make_organization("Acme")


@pytest.fixture
async def recruiter(signed_in, acme: UUID, make_user) -> AsyncClient:
    return await signed_in(acme, await make_user(acme, roles=["recruiter"]))


async def job_with_candidates(
    client: AsyncClient, app_db: Database, acme: UUID, *, gate: bool = False
) -> str:
    skill = {"name": "Python", "mandatory": True} if gate else {"name": "Python"}
    job = (
        await client.post("/api/v1/jobs", json={"title": "Backend Engineer", "skills": [skill]})
    ).json()
    async with app_db.tenant(acme) as session:
        for index, (name, skills, _) in enumerate(PEOPLE):
            document = Document(
                organization_id=acme,
                kind="resume",
                job_id=UUID(job["id"]),
                sha256=f"{index:064d}",
                text=f"Candidate file {index}\nSkills\n{', '.join(skills)}",
                status="parsed",
            )
            session.add(document)
            await session.flush()
            profile = {
                "name": {"value": name, "quote": name},
                "email": {"value": f"person{index}@x.test", "quote": "x"},
                "skills": [{"name": skill, "quote": skill} for skill in skills],
            }
            await profiles.build(
                session, document, ResumeResult(profile, 0, "fake"), flags={}, embedding=None
            )
    return str(job["id"])


async def screen(client: AsyncClient, app_db: Database, acme: UUID, job_id: str) -> None:
    answer = await client.post(f"/api/v1/jobs/{job_id}/screen", json={})
    assert (answer.status_code, answer.json()["queued"]) == (202, 2)
    ai = build_ai(AiSettings(profile="mock"), app_db)
    async with app_db.tenant(acme) as session:
        ids = (await session.scalars(select(Application.id))).all()
    for application_id in ids:
        await handle_screening_event(
            app_db, ai, acme, {"action": "screen", "application_id": str(application_id)}
        )


async def test_configuration_inherits_and_validates(
    recruiter: AsyncClient, signed_in, acme: UUID, make_user
) -> None:
    job_id = (await recruiter.post("/api/v1/jobs", json={"title": "Engineer"})).json()["id"]
    inherited = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-config")).json()
    assert (inherited["inherited"], inherited["weights"]["must_have"]) == (True, 35)
    assert (inherited["credits"]["professional"], inherited["thresholds"]["strong"]) == (
        1.0,
        90,
    )

    bad = await recruiter.put(
        f"/api/v1/jobs/{job_id}/screening-config",
        json={"weights": {**inherited["weights"], "experience": 50}},
    )
    assert (bad.status_code, bad.json()["code"]) == (422, "weights-total")
    # Blind screening is on by default and only an organisation administrator turns it off.
    locked = await recruiter.put(f"/api/v1/jobs/{job_id}/screening-config", json={"blind": False})
    assert (locked.status_code, locked.json()["code"]) == (403, "blind-screening-locked")
    kept = await recruiter.put(
        f"/api/v1/jobs/{job_id}/screening-config", json={"thresholds": {"strong": 85}}
    )
    assert (kept.json()["inherited"], kept.json()["blind"]) == (False, True)
    admin = await signed_in(acme, await make_user(acme, roles=["org_admin"]))
    own = await admin.put(f"/api/v1/jobs/{job_id}/screening-config", json={"blind": False})
    assert (own.json()["inherited"], own.json()["blind"]) == (False, False)
    reset = await recruiter.delete(f"/api/v1/jobs/{job_id}/screening-config")
    assert reset.json()["inherited"] is True

    default = await admin.put("/api/v1/screening-config", json={"blind": False})
    assert (default.status_code, default.json()["source"]) == (200, "organization")
    assert (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-config")).json()["blind"] is False


async def test_a_recruiter_can_save_weights_while_blind_is_already_off(
    recruiter: AsyncClient, signed_in, acme: UUID, make_user
) -> None:
    """The lock is on turning blind screening off, not on resending that it is off."""
    job_id = (await recruiter.post("/api/v1/jobs", json={"title": "Engineer"})).json()["id"]
    admin = await signed_in(acme, await make_user(acme, roles=["org_admin"]))
    assert (await admin.put("/api/v1/screening-config", json={"blind": False})).status_code == 200
    current = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-config")).json()
    assert current["blind"] is False
    weights = {**current["weights"], "must_have": 30, "experience": 30}
    saved = await recruiter.put(
        f"/api/v1/jobs/{job_id}/screening-config", json={"weights": weights, "blind": False}
    )
    assert saved.status_code == 200, saved.text
    assert (saved.json()["blind"], saved.json()["weights"]["must_have"]) == (False, 30)


async def test_results_are_ranked_and_explained(
    recruiter: AsyncClient, app_db: Database, acme: UUID, audit_count
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme)
    await screen(recruiter, app_db, acme, job_id)
    assert await audit_count(acme, "screening.requested") >= 1  # PRD §97

    summary = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-summary")).json()
    assert (summary["applications"], summary["screened"], summary["waiting"]) == (2, 2, 0)

    results = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-results")).json()
    assert [(r["rank"], r["candidate"]["name"], r["stage"]) for r in results["items"]] == [
        (1, "=Asha Rao", "ranked"),
        (2, "Ravi Kumar", "ranked"),
    ]
    top = results["items"][0]
    assert top["skill_match"]["matched_required"] == ["Python"]
    detail = (await recruiter.get(f"/api/v1/applications/{top['application_id']}/screening")).json()
    result = detail["result"]
    # Explained by each category's share of the score and each skill's own evidence.
    assert result["scoring_version"] == 2 and result["categories"]["must_have"]["applicable"]
    [python] = result["criteria"]["skills"]
    assert [o["quote"] for o in python["evidence"]] == ["Python"]
    assert (top["bucket"], top["top_skills"]) == ("eligible", ["Python"])
    assert [h["to_stage"] for h in detail["history"]] == ["screened", "ranked"]


async def test_actions_single_bulk_and_the_prd_endpoints(
    recruiter: AsyncClient, app_db: Database, acme: UUID
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme)
    await screen(recruiter, app_db, acme, job_id)
    items = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-results")).json()["items"]
    top, last = items[0], items[1]

    shortlisted = await recruiter.post(
        f"/api/v1/candidates/{top['candidate']['id']}/shortlist", json={"job_id": job_id}
    )
    assert (shortlisted.status_code, shortlisted.json()["stage"]) == (200, "shortlisted")
    refused = await recruiter.post(
        f"/api/v1/candidates/{last['candidate']['id']}/reject", json={"job_id": job_id}
    )
    assert (refused.status_code, refused.json()["code"]) == (422, "reason-required")

    bulk = await recruiter.post(
        f"/api/v1/jobs/{job_id}/applications/actions",
        json={
            "application_ids": [top["application_id"], last["application_id"]],
            "action": "hold",
        },
    )
    assert [a["stage"] for a in bulk.json()["applications"]] == ["on_hold", "on_hold"]

    by_stage = (
        await recruiter.get("/api/v1/candidates", params={"stage_group": "screening"})
    ).json()
    assert len(by_stage["items"]) == 2


async def test_export_needs_a_recent_password_and_neutralises_formulas(
    signed_in, acme: UUID, make_user, app_db: Database
) -> None:
    user = await make_user(acme, roles=["recruiter"])
    fresh = await signed_in(acme, user)
    job_id = await job_with_candidates(fresh, app_db, acme)
    await screen(fresh, app_db, acme, job_id)

    stale = await signed_in(acme, user, stepped_up=False)
    refused = await stale.get(f"/api/v1/jobs/{job_id}/screening-results/export")
    assert (refused.status_code, refused.json()["code"]) == (403, "step-up-required")

    as_csv = await fresh.get(f"/api/v1/jobs/{job_id}/screening-results/export")
    assert as_csv.headers["content-type"].startswith("text/csv")
    assert as_csv.content.startswith(b"\xef\xbb\xbf")  # a BOM, so Excel reads UTF-8
    rows = list(csv.reader(StringIO(as_csv.text.lstrip("\ufeff"))))
    assert rows[0][:3] == ["Rank", "Candidate", "Match score"]
    assert rows[1][1] == "'=Asha Rao"  # a leading = would run as a formula in a spreadsheet
    column = rows[0].index("Eligibility")
    assert rows[1][column] == "Eligible"  # no gates: eligible
    assert rows[0][3] == "Category" and rows[1][3] in ("strong", "good", "partial", "limited")

    as_xlsx = await fresh.get(
        f"/api/v1/jobs/{job_id}/screening-results/export", params={"format": "xlsx"}
    )
    sheet = load_workbook(BytesIO(as_xlsx.content)).active
    assert sheet is not None
    # Text typed as text (no apostrophe to see, no formula to run); numbers stay numbers.
    assert (sheet["B2"].value, sheet["B2"].data_type) == ("=Asha Rao", "s")
    assert isinstance(sheet["A2"].value, int) and isinstance(sheet["C2"].value, int)


async def test_a_job_or_application_out_of_reach_does_not_exist(
    recruiter: AsyncClient,
    signed_in,
    acme: UUID,
    make_user,
    app_db: Database,
    admin_engine: AsyncEngine,
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme)
    await screen(recruiter, app_db, acme, job_id)
    application = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-results")).json()["items"][
        0
    ]["application_id"]
    outsider_id = await make_user(acme, roles=["recruiter"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'teams' WHERE id = :id"), {"id": outsider_id}
        )
    outsider = await signed_in(acme, outsider_id)
    unknown = await outsider.get(f"/api/v1/applications/{UUID(int=3)}/screening")
    hidden = await outsider.get(f"/api/v1/applications/{application}/screening")
    assert (hidden.status_code, hidden.json()["code"]) == (404, "application-not-found")
    assert hidden.json()["code"] == unknown.json()["code"]  # the same answer as for no such id


# Eligibility (C8-37, ADR-0095)


async def test_eligibility_is_shown_and_a_recruiter_verifies_it(
    recruiter: AsyncClient, app_db: Database, acme: UUID, audit_count
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme, gate=True)
    await screen(recruiter, app_db, acme, job_id)
    items = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-results")).json()["items"]
    assert [(r["candidate"]["name"], r["eligibility"], r["knockouts"]) for r in items] == [
        ("=Asha Rao", "pass", []),
        ("Ravi Kumar", "fail", ["Python: Not on the resume"]),
    ]
    ravi = items[1]["application_id"]
    detail = (await recruiter.get(f"/api/v1/applications/{ravi}/screening")).json()
    [python] = detail["result"]["eligibility"]["items"]
    assert (python["kind"], python["label"], python["status"], python["code"]) == (
        "skill",
        "Python",
        "fail",
        "missing",
    )
    assert (python["mandatory"], python["on_fail"], python["verification"]) == (
        True,
        "not_eligible",
        None,
    )

    url = f"/api/v1/applications/{ravi}/screening/requirements/{python['key']}"
    verified = await recruiter.post(url, json={"status": "pass", "reason": "Confirmed on a call"})
    assert verified.status_code == 200, verified.text
    assert verified.json()["status"] == "pass"
    [item] = verified.json()["items"]
    assert (item["status"], item["assessed"]) == ("pass", "fail")
    assert item["verification"]["reason"] == "Confirmed on a call"
    items = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-results")).json()["items"]
    assert (items[1]["eligibility"], items[1]["knockouts"]) == ("pass", [])
    assert await audit_count(acme, "screening.requirement_verified") == 1

    cleared = await recruiter.delete(url)
    assert (cleared.status_code, cleared.json()["status"]) == (200, "fail")
    assert await audit_count(acme, "screening.requirement_cleared") == 1


async def test_a_verification_is_checked_and_scoped(
    recruiter: AsyncClient,
    signed_in,
    acme: UUID,
    make_user,
    app_db: Database,
    admin_engine: AsyncEngine,
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme, gate=True)
    await screen(recruiter, app_db, acme, job_id)
    ravi = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-results")).json()["items"][1]
    key = (await recruiter.get(f"/api/v1/applications/{ravi['application_id']}/screening")).json()[
        "result"
    ]["eligibility"]["items"][0]["key"]
    base = f"/api/v1/applications/{ravi['application_id']}/screening/requirements"

    for body in ({"status": "maybe", "reason": "x"}, {"status": "pass", "reason": ""}):
        assert (await recruiter.post(f"{base}/{key}", json=body)).status_code == 422
    blank = await recruiter.post(f"{base}/{key}", json={"status": "pass", "reason": "   "})
    assert (blank.status_code, blank.json()["code"]) == (422, "reason-required")
    badly_formed = await recruiter.post(f"{base}/nope", json={"status": "pass", "reason": "x"})
    assert badly_formed.status_code == 422
    unknown = await recruiter.post(
        f"{base}/s-0123456789abcdef", json={"status": "pass", "reason": "x"}
    )
    assert (unknown.status_code, unknown.json()["code"]) == (404, "requirement-not-found")

    outsider_id = await make_user(acme, roles=["recruiter"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET access_scope = 'teams' WHERE id = :id"), {"id": outsider_id}
        )
    outsider = await signed_in(acme, outsider_id)
    hidden = await outsider.post(f"{base}/{key}", json={"status": "pass", "reason": "x"})
    assert (hidden.status_code, hidden.json()["code"]) == (404, "application-not-found")


# Ranking a number of resumes (C8-23): the oldest that aren't ranked yet.


async def queued_for_screening(app_db: Database, acme: UUID) -> list[str]:
    async with app_db.tenant(acme) as session:
        events = await session.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.topic == SCREENING_TOPIC)
            .order_by(OutboxEvent.created_at, OutboxEvent.id)
        )
        return [event.payload["application_id"] for event in events]


async def test_a_number_of_resumes_is_ranked_oldest_first(
    recruiter: AsyncClient, app_db: Database, acme: UUID
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme)
    async with app_db.tenant(acme) as session:
        oldest, newest = (
            await session.scalars(
                select(Application.id).order_by(Application.created_at, Application.id)
            )
        ).all()

    before = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-summary")).json()
    assert before["unranked"] == 2
    first = await recruiter.post(f"/api/v1/jobs/{job_id}/screen", json={"count": 1})
    assert (first.status_code, first.json()["queued"]) == (202, 1)
    assert await queued_for_screening(app_db, acme) == [str(oldest)]
    ai = build_ai(AiSettings(profile="mock"), app_db)
    await handle_screening_event(
        app_db, ai, acme, {"action": "screen", "application_id": str(oldest)}
    )
    summary = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-summary")).json()
    assert (summary["applications"], summary["screened"], summary["waiting"]) == (2, 1, 1)
    assert summary["unranked"] == 1

    # Asking for more than are left ranks what's left; the ranked one isn't screened again.
    rest = await recruiter.post(f"/api/v1/jobs/{job_id}/screen", json={"count": 50})
    assert rest.json()["queued"] == 1
    assert (await queued_for_screening(app_db, acme))[-1] == str(newest)


@pytest.mark.parametrize(
    "body",
    [
        {"count": 0},
        {"count": 50_001},
        {"count": 1, "application_ids": ["0190f0e0-0000-7000-8000-000000000000"]},
    ],
)
async def test_a_count_is_from_1_to_50000_and_not_with_a_list(
    recruiter: AsyncClient, app_db: Database, acme: UUID, body: dict[str, Any]
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme)
    answer = await recruiter.post(f"/api/v1/jobs/{job_id}/screen", json=body)
    assert answer.status_code == 422, answer.text
    assert await queued_for_screening(app_db, acme) == []


# Where each job stands (C8-23): the job list counts resumes, ranked ones and interviews.


async def add_interview(
    admin_engine: AsyncEngine, acme: UUID, application_id: UUID, template_id: UUID, status: str
) -> None:
    async with admin_engine.begin() as conn:
        row = (
            await conn.execute(
                text("SELECT candidate_id, job_id FROM applications WHERE id = :id"),
                {"id": application_id},
            )
        ).one()
        number = await conn.scalar(
            text("SELECT coalesce(max(number), 0) + 1 FROM interviews WHERE organization_id = :o"),
            {"o": acme},
        )
        await conn.execute(
            text(
                "INSERT INTO interviews (id, organization_id, number, application_id, "
                "candidate_id, job_id, template_id, template_version, status, starts_at, "
                "expires_at, duration_minutes, policy) VALUES (gen_random_uuid(), :org, :number, "
                ":application, :candidate, :job, :template, 1, :status, now(), "
                "now() + interval '1 day', 45, '{}'::jsonb)"
            ),
            {
                "org": acme,
                "number": number,
                "application": application_id,
                "candidate": row.candidate_id,
                "job": row.job_id,
                "template": template_id,
                "status": status,
            },
        )


async def test_the_job_list_says_where_each_job_stands(
    recruiter: AsyncClient,
    app_db: Database,
    acme: UUID,
    admin_engine: AsyncEngine,
    make_hiring,
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme)
    async with app_db.tenant(acme) as session:
        # A ZIP of resumes is not itself a resume.
        session.add(Document(organization_id=acme, kind="archive", job_id=UUID(job_id)))

    fields = ("resumes", "ranked", "interviews", "completed", "selected")

    async def counts() -> tuple[int, ...]:
        items = (await recruiter.get("/api/v1/jobs")).json()["items"]
        listed = next(item for item in items if item["id"] == job_id)
        opened = (await recruiter.get(f"/api/v1/jobs/{job_id}")).json()
        # The job's own page says the same as its row.
        assert [opened[name] for name in fields] == [listed[name] for name in fields]
        assert listed["description_status"] is opened["description_status"] is None
        return tuple(listed[name] for name in fields)

    assert await counts() == (2, 0, 0, 0, 0)
    await screen(recruiter, app_db, acme, job_id)
    assert await counts() == (2, 2, 0, 0, 0)

    template_id = (await make_hiring(acme)).template_id
    async with app_db.tenant(acme) as session:
        first, second = (
            await session.scalars(
                select(Application.id)
                .where(Application.job_id == UUID(job_id))
                .order_by(Application.created_at)
            )
        ).all()
    await add_interview(admin_engine, acme, first, template_id, "scheduled")
    await add_interview(admin_engine, acme, second, template_id, "cancelled")
    assert await counts() == (2, 2, 1, 0, 0)
    await add_interview(admin_engine, acme, second, template_id, "evaluated")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE applications SET hiring_status = 'selected' WHERE id = :id"),
            {"id": second},
        )
    assert await counts() == (2, 2, 2, 1, 1)


async def test_each_ranked_resume_says_where_its_interview_stands(
    recruiter: AsyncClient,
    app_db: Database,
    acme: UUID,
    admin_engine: AsyncEngine,
    make_hiring,
) -> None:
    """C8-25: the Ranking tab shows each candidate's latest interview, or none."""
    job_id = await job_with_candidates(recruiter, app_db, acme)
    await screen(recruiter, app_db, acme, job_id)
    template_id = (await make_hiring(acme)).template_id
    async with app_db.tenant(acme) as session:
        first, second = (
            await session.scalars(
                select(Application.id)
                .where(Application.job_id == UUID(job_id))
                .order_by(Application.created_at)
            )
        ).all()
    await add_interview(admin_engine, acme, first, template_id, "cancelled")
    await add_interview(admin_engine, acme, first, template_id, "invited")

    async def statuses() -> dict[str, str | None]:
        items = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-results")).json()["items"]
        return {item["application_id"]: item["interview_status"] for item in items}

    assert await statuses() == {str(first): "invited", str(second): None}


async def test_a_job_says_its_description_is_being_read(
    recruiter: AsyncClient, app_db: Database, acme: UUID
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme)
    await recruiter.post(f"/api/v1/jobs/{job_id}/jd", data={"text": "We need a Go developer."})
    items = (await recruiter.get("/api/v1/jobs")).json()["items"]
    assert next(item for item in items if item["id"] == job_id)["description_status"] == (
        "uploaded"
    )


async def test_results_are_filtered_by_bucket_and_category_and_sorted(
    recruiter: AsyncClient, app_db: Database, acme: UUID
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme, gate=True)
    await screen(recruiter, app_db, acme, job_id)
    url = f"/api/v1/jobs/{job_id}/screening-results"

    def names(page: dict[str, Any]) -> list[str]:
        return [item["candidate"]["name"] for item in page["items"]]

    assert names((await recruiter.get(url, params={"bucket": "eligible"})).json()) == ["=Asha Rao"]
    not_eligible = (await recruiter.get(url, params={"bucket": "not_eligible"})).json()
    assert names(not_eligible) == ["Ravi Kumar"]
    assert not_eligible["items"][0]["gaps"] == ["Python"]
    first = (await recruiter.get(url, params={"sort": "must_have", "limit": 1})).json()
    assert names(first) == ["=Asha Rao"] and first["next_cursor"]
    second = (
        await recruiter.get(
            url, params={"sort": "must_have", "limit": 1, "cursor": first["next_cursor"]}
        )
    ).json()
    assert (names(second), second["next_cursor"]) == (["Ravi Kumar"], None)
    wrong = await recruiter.get(url, params={"sort": "score", "cursor": first["next_cursor"]})
    assert (wrong.status_code, wrong.json()["code"]) == (400, "invalid-cursor")
    every = (await recruiter.get(url)).json()["items"]
    assert {item["scoring_version"] for item in every} == {2}
    by_category = (await recruiter.get(url, params={"category": every[0]["match_category"]})).json()
    assert "=Asha Rao" in names(by_category)
    assert names((await recruiter.get(url, params={"suggested": True})).json()) == [
        item["candidate"]["name"] for item in every if item["suggested"]
    ]

    summary = (await recruiter.get(f"/api/v1/jobs/{job_id}/screening-summary")).json()
    assert summary["buckets"] == {"eligible": 1, "not_eligible": 1}
    assert sum(summary["categories"].values()) == 2
    assert summary["suggested"] == sum(1 for item in every if item["suggested"])


async def test_the_ranked_list_is_searched_and_each_keeps_their_rank(
    recruiter: AsyncClient, app_db: Database, acme: UUID
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme, gate=True)
    await screen(recruiter, app_db, acme, job_id)
    url = f"/api/v1/jobs/{job_id}/screening-results"

    async def found(**params: Any) -> list[tuple[int, str]]:
        answer = await recruiter.get(url, params=params)
        assert answer.status_code == 200, answer.text
        return [(item["rank"], item["candidate"]["name"]) for item in answer.json()["items"]]

    assert await found(q=" ravi ") == [(2, "Ravi Kumar")]
    assert await found(q="person0@") == [(1, "=Asha Rao")]
    assert await found(q="ravi", sort="score") == [(2, "Ravi Kumar")]
    assert await found(q="ravi", bucket="eligible") == []
    assert await found(q="%") == []  # a wildcard is only a character
    assert len(await found(q="  ")) == 2
    first = (await recruiter.get(url, params={"q": "a", "limit": 1})).json()
    assert await found(q="a", limit=1, cursor=first["next_cursor"]) == [(2, "Ravi Kumar")]


async def test_an_evaluation_names_the_resume_it_was_made_from(
    recruiter: AsyncClient, app_db: Database, acme: UUID
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme)
    [listed, _] = (await recruiter.get(f"/api/v1/jobs/{job_id}/applications")).json()["items"]
    detail = (await recruiter.get(f"/api/v1/applications/{listed['id']}/screening")).json()
    assert detail["document_id"] == listed["document_id"] is not None


async def test_a_verification_moves_a_candidate_between_buckets(
    recruiter: AsyncClient, app_db: Database, acme: UUID
) -> None:
    job_id = await job_with_candidates(recruiter, app_db, acme, gate=True)
    await screen(recruiter, app_db, acme, job_id)
    url = f"/api/v1/jobs/{job_id}/screening-results"
    ravi = (await recruiter.get(url, params={"bucket": "not_eligible"})).json()["items"][0]
    detail = (
        await recruiter.get(f"/api/v1/applications/{ravi['application_id']}/screening")
    ).json()
    key = detail["result"]["eligibility"]["items"][0]["key"]
    verified = await recruiter.post(
        f"/api/v1/applications/{ravi['application_id']}/screening/requirements/{key}",
        json={"status": "pass", "reason": "Confirmed on a call"},
    )
    assert verified.status_code == 200
    eligible = (await recruiter.get(url, params={"bucket": "eligible"})).json()["items"]
    assert sorted(item["candidate"]["name"] for item in eligible) == ["=Asha Rao", "Ravi Kumar"]
