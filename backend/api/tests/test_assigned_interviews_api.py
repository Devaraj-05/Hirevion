"""Interviews over HTTP (SP-07a Task 6): assign, list, read, invite, reschedule, cancel,
reviewers, the dashboard's figures, the job's template field and the support email."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient

from hirevion_core.ids import uuid7

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
NOW = datetime.now(UTC).replace(microsecond=0)


def window(days: int = 2) -> dict[str, str]:
    return {
        "starts_at": (NOW + timedelta(days=days)).isoformat(),
        "expires_at": (NOW + timedelta(days=days + 1)).isoformat(),
    }


@pytest.fixture
async def acme(make_organization: MakeOrganization) -> UUID:
    return await make_organization("Acme")


@pytest.fixture
async def recruiter_id(acme: UUID, make_user) -> UUID:
    return UUID(str(await make_user(acme, roles=["recruiter"])))


@pytest.fixture
async def recruiter(signed_in, acme: UUID, recruiter_id: UUID) -> AsyncClient:
    return await signed_in(acme, recruiter_id)


async def create(client: AsyncClient, hiring: Any, **extra: Any) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/interviews",
        json={
            "application_id": str(hiring.application_id),
            "template_id": str(hiring.template_id),
            **window(),
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_assigning_one_candidate(
    recruiter: AsyncClient,
    acme: UUID,
    recruiter_id: UUID,
    make_hiring,
    audit_count,
) -> None:
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    body = await create(recruiter, hiring)
    # PRD §97 "Interview created" and "Invitation sent", through the interview's own events.
    assert await audit_count(acme, "interview.created") == 1
    assert await audit_count(acme, "interview.invited") == 1
    assert body["reference"] == "IV-0001"
    assert body["status"] == "invited"
    assert body["candidate"]["name"] == "Asha Rao"
    assert body["template_version"] == 1 and body["duration_minutes"] == 45
    assert body["policy"]["proctoring_level"] == "standard"
    assert [event["action"] for event in body["events"]] == ["created", "invited"]
    assert [item["kind"] for item in body["invitations"]] == ["invitation"]
    read = await recruiter.get(f"/api/v1/interviews/{body['id']}")
    assert read.status_code == 200 and read.json()["id"] == body["id"]
    # The same candidate can't get a second one while this is active.
    again = await recruiter.post(
        "/api/v1/interviews",
        json={
            "application_id": str(hiring.application_id),
            "template_id": str(hiring.template_id),
            **window(),
        },
    )
    assert again.status_code == 409 and again.json()["code"] == "already-assigned"


async def test_bulk_assignment_lists_the_skipped(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring
) -> None:
    ok = await make_hiring(acme, recruiter_id=recruiter_id)
    no_email = await make_hiring(
        acme, recruiter_id=recruiter_id, template_id=ok.template_id, candidate_email=None
    )
    response = await recruiter.post(
        "/api/v1/interviews/bulk",
        json={
            "application_ids": [str(ok.application_id), str(no_email.application_id)],
            "template_id": str(ok.template_id),
            **window(),
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["application_id"] for item in body["created"]] == [str(ok.application_id)]
    assert body["skipped"] == [
        {
            "application_id": str(no_email.application_id),
            "code": "no-email",
            "reason": "The candidate has no email address to invite",
        }
    ]


async def test_the_list_by_tab(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring
) -> None:
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    await create(recruiter, hiring)
    upcoming = (
        await recruiter.get("/api/v1/interviews", params={"status_group": "upcoming"})
    ).json()
    assert [item["reference"] for item in upcoming["items"]] == ["IV-0001"]
    live = (await recruiter.get("/api/v1/interviews", params={"status_group": "live"})).json()
    assert live["items"] == []
    found = (await recruiter.get("/api/v1/interviews", params={"q": "asha"})).json()
    assert len(found["items"]) == 1


async def test_reschedule_cancel_and_resend(
    recruiter: AsyncClient,
    acme: UUID,
    recruiter_id: UUID,
    make_hiring,
    audit_count,
) -> None:
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    body = await create(recruiter, hiring, invite=False)
    assert body["status"] == "scheduled"
    sent = await recruiter.post(f"/api/v1/interviews/{body['id']}/invitation")
    assert sent.status_code == 200 and sent.json()["status"] == "invited"
    assert await audit_count(acme, "interview.invited") == 1  # PRD §97
    moved = await recruiter.post(
        f"/api/v1/interviews/{body['id']}/reschedule", json={**window(6), "reason": "Exams"}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["reschedule_count"] == 1
    no_reason = await recruiter.post(f"/api/v1/interviews/{body['id']}/cancel", json={"reason": ""})
    assert no_reason.status_code == 422
    cancelled = await recruiter.post(
        f"/api/v1/interviews/{body['id']}/cancel", json={"reason": "Role filled"}
    )
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancel_reason"] == "Role filled"
    late = await recruiter.post(f"/api/v1/interviews/{body['id']}/invitation")
    assert late.status_code == 409 and late.json()["code"] == "not-invitable"


async def test_interviewers_see_only_what_they_review(
    signed_in, recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring, make_user
) -> None:
    reviewer = await make_user(acme, roles=["interviewer"])
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    mine = await create(recruiter, hiring, reviewer_ids=[str(reviewer)])
    other = await create(
        recruiter,
        await make_hiring(acme, recruiter_id=recruiter_id, template_id=hiring.template_id),
    )
    interviewer = await signed_in(acme, reviewer)
    listed = (await interviewer.get("/api/v1/interviews")).json()["items"]
    assert [item["id"] for item in listed] == [mine["id"]]
    hidden = await interviewer.get(f"/api/v1/interviews/{other['id']}")
    assert hidden.status_code == 404
    changed = await recruiter.put(
        f"/api/v1/interviews/{mine['id']}/reviewers", json={"reviewer_ids": []}
    )
    assert changed.status_code == 200 and changed.json()["reviewers"] == []
    assert (await interviewer.get("/api/v1/interviews")).json()["items"] == []


async def test_other_organisations_interviews_dont_exist(
    signed_in, acme: UUID, recruiter: AsyncClient, make_organization, make_user, make_hiring
) -> None:
    globex = await make_organization("Globex")
    theirs = await make_hiring(globex)
    their_recruiter = await signed_in(globex, theirs.recruiter_id)
    body = await create(their_recruiter, theirs)
    assert (await recruiter.get(f"/api/v1/interviews/{body['id']}")).status_code == 404
    response = await recruiter.post(
        "/api/v1/interviews",
        json={
            "application_id": str(theirs.application_id),
            "template_id": str(theirs.template_id),
            **window(),
        },
    )
    assert response.status_code in (404, 422)


async def test_the_dashboard_counts_interviews(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring
) -> None:
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    await create(recruiter, hiring)
    figures = (await recruiter.get("/api/v1/dashboard")).json()
    assert figures == {
        "open_jobs": 1,
        "active_candidates": 1,
        "screened": 0,
        "shortlisted": 0,
        "in_pipeline": 1,
        "interviews_scheduled": 1,
        "live_interviews": 0,
        "completed_interviews": 0,
        "pending_reviews": 0,
        "proctoring_alerts": 0,
        "selected": 0,
        "rejected": 0,
    }
    filtered = (await recruiter.get("/api/v1/dashboard", params={"job": str(uuid7())})).json()
    assert filtered["interviews_scheduled"] == 0


async def test_a_job_names_its_interview_template(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring
) -> None:
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    response = await recruiter.patch(
        f"/api/v1/jobs/{hiring.job_id}", json={"interview_template_id": str(hiring.template_id)}
    )
    assert response.status_code == 200, response.text
    assert response.json()["interview_template_id"] == str(hiring.template_id)
    assert response.json()["interview_template_name"]
    unknown = await recruiter.patch(
        f"/api/v1/jobs/{hiring.job_id}", json={"interview_template_id": str(uuid7())}
    )
    assert unknown.status_code == 422 and unknown.json()["code"] == "invalid-template"
    # With the job's template, the interview needs none named.
    created = await recruiter.post(
        "/api/v1/interviews", json={"application_id": str(hiring.application_id), **window()}
    )
    assert created.status_code == 201, created.text


async def test_the_support_email_is_part_of_the_profile(signed_in, acme: UUID, make_user) -> None:
    admin = await signed_in(acme, await make_user(acme, roles=["org_admin"]))
    response = await admin.patch(
        "/api/v1/organization", json={"support_email": "help@acme.example.test"}
    )
    assert (
        response.status_code == 200 and response.json()["support_email"] == "help@acme.example.test"
    )
    bad = await admin.patch("/api/v1/organization", json={"support_email": "not an email"})
    assert bad.status_code == 422
    cleared = await admin.patch("/api/v1/organization", json={"support_email": None})
    assert cleared.json()["support_email"] is None


async def test_a_bad_window_is_unprocessable_whichever_template_is_used(
    recruiter: AsyncClient, admin_engine, acme: UUID, recruiter_id: UUID, make_hiring
) -> None:
    from sqlalchemy import text

    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET interview_template_id = :t WHERE id = :j"),
            {"t": hiring.template_id, "j": hiring.job_id},
        )
    past = {
        "starts_at": (NOW - timedelta(days=2)).isoformat(),
        "expires_at": (NOW - timedelta(days=1)).isoformat(),
    }
    for extra in ({}, {"template_id": str(hiring.template_id)}):
        response = await recruiter.post(
            "/api/v1/interviews",
            json={"application_id": str(hiring.application_id), **past, **extra},
        )
        assert response.status_code == 422, response.text
        assert response.json()["code"] == "window-past"


async def test_a_job_keeps_a_default_template_that_was_archived_since(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring
) -> None:
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    job = f"/api/v1/jobs/{hiring.job_id}"
    template = str(hiring.template_id)
    assert (await recruiter.patch(job, json={"interview_template_id": template})).status_code == 200
    archived = await recruiter.post(f"/api/v1/interview-templates/{template}/archive")
    assert archived.status_code == 200
    edited = await recruiter.patch(
        job, json={"title": "Senior Backend Engineer", "interview_template_id": template}
    )
    assert edited.status_code == 200, edited.text


async def test_the_prepared_questions_are_read_only_for_the_hiring_team(
    recruiter: AsyncClient,
    acme: UUID,
    recruiter_id: UUID,
    make_hiring: Any,
    app_db: Any,
) -> None:
    """C8-10 (owner, 2026-11-22): recruiters see each interview's prepared questions, read-only,
    with where each comes from."""
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    body = await create(recruiter, hiring)
    preparing = await recruiter.get(f"/api/v1/interviews/{body['id']}/question-plan")
    assert preparing.status_code == 200
    assert preparing.json() == {"status": "pending", "version": 0, "questions": []}

    from hirevion_core.ai import build_ai
    from hirevion_core.ai.settings import AiSettings
    from hirevion_core.interviews.plan import write_plan
    from hirevion_core.models import Interview

    async with app_db.tenant(acme) as session:
        interview = await session.get(Interview, UUID(body["id"]))
        await write_plan(session, build_ai(AiSettings(profile="mock"), app_db), interview)
    ready = (await recruiter.get(f"/api/v1/interviews/{body['id']}/question-plan")).json()
    assert ready["status"] == "ready" and ready["version"] == 1 and ready["questions"]
    first = ready["questions"][0]
    assert set(first) == {"skill", "difficulty", "type", "text", "concept", "source", "quote"}
    assert {q["difficulty"] for q in ready["questions"]} == {"easy", "medium", "hard"}
    other = await recruiter.get(f"/api/v1/interviews/{uuid7()}/question-plan")
    assert other.status_code == 404


async def test_the_coding_question_is_set_when_scheduling(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring: Any
) -> None:
    """C8-11 (owner, 2026-11-22): the recruiter decides the coding question when scheduling."""
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    choice = {"enabled": True, "languages": ["python", "sql"], "minutes": 15, "difficulty": "hard"}
    body = await create(recruiter, hiring, coding=choice)
    assert body["policy"]["coding"] == {**choice, "source": "scheduling"}
    other = await make_hiring(acme, recruiter_id=recruiter_id)
    base = {"application_id": str(other.application_id), "template_id": str(other.template_id)}
    too_long = await recruiter.post(
        "/api/v1/interviews",
        json={**base, **window(), "coding": {**choice, "minutes": 40}},
    )
    assert too_long.status_code == 422 and too_long.json()["code"] == "coding-too-long"
    unknown = await recruiter.post(
        "/api/v1/interviews",
        json={**base, **window(), "coding": {**choice, "languages": ["cobol"]}},
    )
    assert unknown.status_code == 422
    listed = (
        await recruiter.get("/api/v1/interview-templates", params={"status": "active"})
    ).json()
    template = next(t for t in listed["items"] if t["id"] == str(other.template_id))
    assert template["coding_languages"] and template["coding_minutes"] >= 5


# The Schedule dialog (C8-25): the length is set when scheduling, and with no template chosen and
# none on the job, the organisation's standard template is used.


async def test_the_length_is_set_when_scheduling_with_the_standard_template(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring: Any
) -> None:
    first = await make_hiring(acme, recruiter_id=recruiter_id)
    second = await make_hiring(acme, recruiter_id=recruiter_id)
    response = await recruiter.post(
        "/api/v1/interviews/bulk",
        json={
            "application_ids": [str(first.application_id), str(second.application_id)],
            "duration_minutes": 20,
            **window(),
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["skipped"] == []
    assert [item["duration_minutes"] for item in body["created"]] == [20, 20]
    # One standard template, made on first use and shared.
    [template_id] = {item["template_id"] for item in body["created"]}
    assert template_id not in {str(first.template_id), str(second.template_id)}
    shown = (await recruiter.get(f"/api/v1/interviews/{body['created'][0]['id']}")).json()
    assert shown["template_name"] == "Standard interview"
    third = await make_hiring(acme, recruiter_id=recruiter_id)
    again = await create(recruiter, third, template_id=None, duration_minutes=30)
    assert (again["template_id"], again["duration_minutes"]) == (template_id, 30)


@pytest.mark.parametrize("minutes", [10, 95])
async def test_the_length_is_15_to_90_minutes(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring: Any, minutes: int
) -> None:
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    response = await recruiter.post(
        "/api/v1/interviews",
        json={
            "application_id": str(hiring.application_id),
            "duration_minutes": minutes,
            **window(),
        },
    )
    assert response.status_code == 422, response.text


async def test_the_chosen_length_bounds_the_window_and_the_coding_question(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring: Any
) -> None:
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    starts = NOW + timedelta(days=1)
    short = {
        "starts_at": starts.isoformat(),
        "expires_at": (starts + timedelta(minutes=25)).isoformat(),
    }
    base = {"application_id": str(hiring.application_id), **short}
    # 25 minutes is too short for the template's 45, but enough for 20.
    too_short = await recruiter.post("/api/v1/interviews", json=base)
    assert too_short.status_code == 422 and too_short.json()["code"] == "window-too-short"
    coding = {"enabled": True, "languages": ["python"], "minutes": 15, "difficulty": "easy"}
    too_long = await recruiter.post(
        "/api/v1/interviews", json={**base, "duration_minutes": 20, "coding": coding}
    )
    assert too_long.status_code == 422 and too_long.json()["code"] == "coding-too-long"
    made = await recruiter.post(
        "/api/v1/interviews",
        json={**base, "duration_minutes": 20, "coding": {**coding, "minutes": 10}},
    )
    assert made.status_code == 201, made.text
    assert made.json()["duration_minutes"] == 20


async def test_the_list_says_where_each_candidate_stands_before_the_interview(
    signed_in, recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring, make_user
) -> None:
    reviewer = await make_user(acme, roles=["interviewer"])
    hiring = await make_hiring(acme, recruiter_id=recruiter_id, candidate_email="asha@example.test")
    made = await create(recruiter, hiring, reviewer_ids=[str(reviewer)])
    params = {"job_id": str(hiring.job_id)}
    [row] = (await recruiter.get("/api/v1/interviews", params=params)).json()["items"]
    assert row["candidate_email"] == "asha@example.test"
    assert row["hiring_status"] == "interview_invited"
    # The result waits for the interview: the API refuses one while it's still to come.
    assert row["result_choices"] == []
    assert row["overall_score"] is None
    refused = await recruiter.post(
        f"/api/v1/applications/{hiring.application_id}/hiring-status",
        json={"status": "rejected", "reason": "Not a fit"},
    )
    assert refused.status_code == 409, refused.text
    # Once it's cancelled the candidate can be given a result, never Selected, with a reason.
    cancelled = await recruiter.post(
        f"/api/v1/interviews/{made['id']}/cancel", json={"reason": "Role on hold"}
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["result_choices"] == ["rejected", "on_hold", "additional_review"]
    [row] = (await recruiter.get("/api/v1/interviews", params=params)).json()["items"]
    assert row["result_choices"] == ["rejected", "on_hold", "additional_review"]
    # An interviewer reads the interview, not where the candidate stands.
    interviewer = await signed_in(acme, reviewer)
    [seen] = (await interviewer.get("/api/v1/interviews")).json()["items"]
    assert seen["hiring_status"] is None and seen["result_choices"] == []


async def test_after_the_interview_the_list_has_the_latest_score_and_every_result(
    signed_in, admin_engine, make_organization, make_completed_interview
) -> None:
    from decimal import Decimal

    from sqlalchemy import text

    org = await make_organization("Acme")
    scene = await make_completed_interview(org)
    first = uuid7()
    async with admin_engine.begin() as conn:
        for evaluation, sequence, kind, status, score in (
            (first, 1, "initial", "ready", Decimal("6.00")),
            (uuid7(), 2, "rerun", "ready", Decimal("7.40")),
            (uuid7(), 3, "rerun", "failed", None),
        ):
            await conn.execute(
                text(
                    "INSERT INTO evaluations (id, organization_id, interview_id, sequence, kind, "
                    "rerun_of, status, prompt_version, rubric_version, evaluation_version, "
                    "overall_score) VALUES (:id, :org, :interview, :sequence, :kind, :rerun_of, "
                    ":status, 'p1', 'r1', 'e1', :score)"
                ),
                {
                    "id": evaluation,
                    "org": org,
                    "interview": scene.interview_id,
                    "sequence": sequence,
                    "kind": kind,
                    "rerun_of": None if kind == "initial" else first,
                    "status": status,
                    "score": score,
                },
            )
    client = await signed_in(org, scene.hiring.recruiter_id)
    [row] = (await client.get("/api/v1/interviews")).json()["items"]
    # The latest evaluation that finished; a failed re-run doesn't count.
    assert row["overall_score"] == 7.4
    assert row["result_choices"] == ["selected", "rejected", "on_hold", "additional_review"]
    figures = (await client.get("/api/v1/dashboard")).json()
    assert (figures["selected"], figures["rejected"]) == (0, 0)
    # The Evaluation page lists only interviews that ended (C8-27).
    finished = await client.get("/api/v1/interviews", params={"status_group": "finished"})
    assert [item["id"] for item in finished.json()["items"]] == [row["id"]]
    # With when it took place, for the candidate picker and the job's Evaluation tab.
    assert row["started_at"] is not None and row["ended_at"] is not None
    upcoming = await client.get("/api/v1/interviews", params={"status_group": "upcoming"})
    assert upcoming.json()["items"] == []

    decided = await client.post(
        f"/api/v1/applications/{scene.hiring.application_id}/hiring-status",
        json={"status": "rejected", "reason": "Too little PostgreSQL depth."},
    )
    assert decided.status_code == 200, decided.text
    [row] = (await client.get("/api/v1/interviews")).json()["items"]
    assert row["hiring_status"] == "rejected"
    assert row["result_choices"] == ["selected", "on_hold", "additional_review"]
    figures = (await client.get("/api/v1/dashboard")).json()
    assert (figures["selected"], figures["rejected"]) == (0, 1)


async def test_the_awaiting_queue_is_what_the_reader_reaches_and_empties_as_they_decide(
    signed_in, admin_engine, make_organization, make_completed_interview, make_user
) -> None:
    from sqlalchemy import text

    org = await make_organization("Acme")
    first = await make_completed_interview(org)
    second = await make_completed_interview(org)
    async with admin_engine.begin() as conn:
        for scene, waited in ((first, timedelta(days=1)), (second, timedelta(days=3))):
            await conn.execute(
                text(
                    "UPDATE applications SET stage = 'interviewed', "
                    "hiring_status = 'interview_completed' WHERE id = :id"
                ),
                {"id": scene.hiring.application_id},
            )
            await conn.execute(
                text(
                    "UPDATE interviews SET updated_at = now() - CAST(:waited AS interval) "
                    "WHERE id = :id"
                ),
                {"waited": waited, "id": scene.interview_id},
            )
    params = {"status_group": "awaiting"}
    admin = await signed_in(org, await make_user(org, roles=["org_admin"]))

    async def queue(client, **more) -> list[str]:
        response = await client.get("/api/v1/interviews", params={**params, **more})
        assert response.status_code == 200, response.text
        return [item["id"] for item in response.json()["items"]]

    # The longest waiting comes first, a page at a time, for every job or one.
    assert await queue(admin) == [str(second.interview_id), str(first.interview_id)]
    page = (await admin.get("/api/v1/interviews", params={**params, "limit": 1})).json()
    assert await queue(admin, limit=1, cursor=page["next_cursor"]) == [str(first.interview_id)]
    assert await queue(admin, job_id=str(first.hiring.job_id)) == [str(first.interview_id)]

    # An interviewer who reviews none of them has nothing waiting; another organisation neither.
    interviewer = await signed_in(org, await make_user(org, roles=["interviewer"]))
    assert await queue(interviewer) == []
    other = await make_organization("Other")
    stranger = await signed_in(other, await make_user(other, roles=["org_admin"]))
    assert await queue(stranger) == []

    # A decision takes the interview off the queue.
    decided = await admin.post(
        f"/api/v1/applications/{second.hiring.application_id}/hiring-status",
        json={"status": "selected", "reason": "The strongest answers on PostgreSQL."},
    )
    assert decided.status_code == 200, decided.text
    assert await queue(admin) == [str(first.interview_id)]


async def test_the_awaiting_queue_needs_the_permission_to_read_evaluations(
    signed_in, admin_engine, make_organization, make_user
) -> None:
    from sqlalchemy import text

    org = await make_organization("Acme")
    user = await make_user(org)
    role = uuid7()
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO roles (id, organization_id, name) VALUES (:id, :org, 'Coordinator')"),
            {"id": role, "org": org},
        )
        await conn.execute(
            text(
                "INSERT INTO role_permissions (organization_id, role_id, permission) "
                "VALUES (:org, :id, 'interviews.view')"
            ),
            {"id": role, "org": org},
        )
        await conn.execute(
            text(
                "INSERT INTO user_roles (organization_id, user_id, role_id) "
                "VALUES (:org, :user, :role)"
            ),
            {"org": org, "user": user, "role": role},
        )
    client = await signed_in(org, user)
    assert (await client.get("/api/v1/interviews")).status_code == 200
    refused = await client.get("/api/v1/interviews", params={"status_group": "awaiting"})
    assert refused.status_code == 403
    assert refused.json()["code"] == "forbidden"
