"""A recruiter sees only their own jobs (the owner, 2026-12-05; C8-23, ADR-0080).

Recruiters and hiring managers are limited to their own work (`users.access_scope = 'own'`):
the jobs they are the recruiter or the hiring manager of, and everything under them (resumes,
the ranking, interviews, evaluations, recordings, proctoring). The admin sees everyone's. Like
any scope miss, another recruiter's work doesn't exist for them: 404, never 200.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.authz import api_routes

pytestmark = pytest.mark.db


async def limit_to_own(engine: AsyncEngine, *users: UUID) -> None:
    async with engine.begin() as conn:
        for user in users:
            await conn.execute(
                text("UPDATE users SET access_scope = 'own' WHERE id = :id"), {"id": user}
            )


class Scene:
    def __init__(self, ids: dict[str, UUID], clients: dict[str, AsyncClient]) -> None:
        self.ids = ids
        self.owner = clients["owner"]
        self.other = clients["other"]
        self.manager = clients["manager"]
        self.admin = clients["admin"]


@pytest.fixture
async def scene(
    make_organization, make_reviewed_interview, make_user, admin_engine: AsyncEngine, signed_in
) -> Scene:
    """An evaluated, reviewed interview on a job of the owner's, whose hiring manager is also
    limited to their own work; another recruiter limited the same way; and the admin."""
    acme = await make_organization("Acme")
    reviewed, _, _ = await make_reviewed_interview(acme)
    hiring = reviewed.hiring
    other = await make_user(acme, roles=["recruiter"])
    manager = await make_user(acme, roles=["hiring_manager"])
    admin = await make_user(acme, roles=["org_admin"])
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET hiring_manager_id = :manager WHERE id = :job"),
            {"manager": manager, "job": hiring.job_id},
        )
    await limit_to_own(admin_engine, hiring.recruiter_id, other, manager)
    ids = {
        "job_id": hiring.job_id,
        "interview_id": reviewed.interview_id,
        "application_id": hiring.application_id,
        "candidate_id": hiring.candidate_id,
    }
    clients = {
        "owner": await signed_in(acme, hiring.recruiter_id),
        "other": await signed_in(acme, other),
        "manager": await signed_in(acme, manager),
        "admin": await signed_in(acme, admin),
    }
    return Scene(ids, clients)


def readable_routes(api: FastAPI, ids: dict[str, UUID]) -> list[str]:
    """Every GET route whose path names only the scene's own ids, with them filled in."""
    paths: list[str] = []
    for route in api_routes(api):
        params = set(route.path.split("{")[1:])
        names = {part.split("}")[0] for part in params}
        if route.method != "GET" or not names or not names <= ids.keys():
            continue
        path = route.path
        for name in names:
            path = path.replace(f"{{{name}}}", str(ids[name]))
        paths.append(path)
    return paths


async def test_whatever_the_owner_reads_another_recruiter_cannot(
    api: FastAPI, scene: Scene
) -> None:
    leaked: list[str] = []
    readable = 0
    for path in readable_routes(api, scene.ids):
        if (await scene.owner.get(path)).status_code != 200:
            continue
        readable += 1
        answer = await scene.other.get(path)
        if answer.status_code not in (403, 404):
            leaked.append(f"{path}: {answer.status_code}")
        admin = (await scene.admin.get(path)).status_code
        if admin != 200:
            leaked.append(f"{path}: the admin got {admin}")
    assert leaked == []
    # The sweep is only worth something if the owner could read a good part of it.
    assert readable >= 15


async def test_the_lists_leave_out_another_recruiters_work(scene: Scene) -> None:
    def ids_in(page: dict[str, Any]) -> list[str]:
        return [item["id"] for item in page["items"]]

    job = str(scene.ids["job_id"])
    interview = str(scene.ids["interview_id"])
    assert job in ids_in((await scene.owner.get("/api/v1/jobs")).json())
    assert job in ids_in((await scene.admin.get("/api/v1/jobs")).json())
    assert ids_in((await scene.other.get("/api/v1/jobs")).json()) == []
    assert interview in ids_in((await scene.owner.get("/api/v1/interviews")).json())
    assert ids_in((await scene.other.get("/api/v1/interviews")).json()) == []
    assert ids_in((await scene.other.get("/api/v1/candidates")).json()) == []


async def test_a_hiring_manager_reaches_the_jobs_they_manage_and_their_interviews(
    scene: Scene,
) -> None:
    """An interview belongs to its job: whoever reaches the job reaches its interviews, even
    when someone else scheduled them."""
    job = (await scene.manager.get(f"/api/v1/jobs/{scene.ids['job_id']}")).status_code
    interview = (
        await scene.manager.get(f"/api/v1/interviews/{scene.ids['interview_id']}")
    ).status_code
    assert (job, interview) == (200, 200)


async def test_another_recruiter_cannot_change_anything_of_the_owners(scene: Scene) -> None:
    job = scene.ids["job_id"]
    now = datetime.now(UTC)
    window = {
        "starts_at": (now + timedelta(days=1)).isoformat(),
        "expires_at": (now + timedelta(days=3)).isoformat(),
    }
    refused = {
        "edit": await scene.other.patch(f"/api/v1/jobs/{job}", json={"title": "Mine now"}),
        "status": await scene.other.post(f"/api/v1/jobs/{job}/status", json={"status": "closed"}),
        "description": await scene.other.post(f"/api/v1/jobs/{job}/jd", data={"text": "A job"}),
        "resumes": await scene.other.post(
            f"/api/v1/jobs/{job}/resumes", files={"file": ("cv.txt", b"Asha Rao, engineer")}
        ),
        "screen": await scene.other.post(f"/api/v1/jobs/{job}/screen", json={}),
        "decision": await scene.other.post(
            f"/api/v1/applications/{scene.ids['application_id']}/hiring-status",
            json={"status": "rejected", "reason": "Not mine to decide"},
        ),
    }
    assert {name: answer.status_code for name, answer in refused.items()} == dict.fromkeys(
        refused, 404
    )
    scheduled = await scene.other.post(
        "/api/v1/interviews/bulk",
        json={**window, "application_ids": [str(scene.ids["application_id"])]},
    )
    assert scheduled.status_code == 200
    assert scheduled.json()["created"] == []
    assert [s["code"] for s in scheduled.json()["skipped"]] == ["application-not-found"]
    assert (await scene.owner.get(f"/api/v1/jobs/{job}")).json()["title"] == "Backend Engineer"


async def test_whoever_is_asked_to_score_an_interview_can_open_it_and_nothing_else(
    scene: Scene, admin_engine: AsyncEngine
) -> None:
    """Colleagues are asked for a second opinion across jobs. The one interview opens for them,
    to read and to score; the job, its other work and every change to it stay the owner's."""
    interview = f"/api/v1/interviews/{scene.ids['interview_id']}"
    me = (await scene.other.get("/api/v1/auth/session")).json()["user"]["id"]
    asked = await scene.owner.post(f"{interview}/score-sheets", json={"reviewer_id": me})
    assert asked.status_code == 201
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO notifications"
                " (id, organization_id, user_id, kind, group_key, interview_id)"
                " SELECT gen_random_uuid(), organization_id, id, 'evaluation_ready', '1',"
                " :interview FROM users WHERE id = :user"
            ),
            {"interview": scene.ids["interview_id"], "user": UUID(me)},
        )

    opened = {
        "the interview": await scene.other.get(interview),
        "their sheet": await scene.other.get(f"{interview}/score-sheets/mine"),
        "the conversation": await scene.other.get(f"{interview}/transcript"),
        "what was agreed to": await scene.other.get(f"{interview}/consent"),
    }
    assert {name: answer.status_code for name, answer in opened.items()} == dict.fromkeys(
        opened, 200
    )
    told = (await scene.other.get("/api/v1/notifications")).json()["items"]
    assert [item["kind"] for item in told] == ["evaluation_ready"]

    kept = {
        "the job": await scene.other.get(f"/api/v1/jobs/{scene.ids['job_id']}"),
        "the candidate": await scene.other.get(f"/api/v1/candidates/{scene.ids['candidate_id']}"),
        "the reviewers": await scene.other.put(
            f"{interview}/reviewers", json={"reviewer_ids": [me]}
        ),
        "the decision": await scene.other.post(
            f"/api/v1/applications/{scene.ids['application_id']}/hiring-status",
            json={"status": "rejected", "reason": "Not mine to decide"},
        ),
    }
    assert {name: answer.status_code for name, answer in kept.items()} == dict.fromkeys(kept, 404)


async def test_a_reviewer_from_another_job_changes_nothing_about_the_interview(
    scene: Scene, admin_engine: AsyncEngine
) -> None:
    """Being asked to score opens the interview for reading and for one's own scores. What
    settles something about the candidate, or lets in more people, stays with whoever reaches
    the job, though the reviewer's role has the permission for it on their own jobs."""
    interview = f"/api/v1/interviews/{scene.ids['interview_id']}"
    me = (await scene.other.get("/api/v1/auth/session")).json()["user"]["id"]
    manager = (await scene.manager.get("/api/v1/auth/session")).json()["user"]["id"]
    for reviewer in (me, manager):
        asked = await scene.owner.post(f"{interview}/score-sheets", json={"reviewer_id": reviewer})
        assert asked.status_code == 201, asked.text
    # Their own scoring is over, so nothing is refused for being blind.
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE human_score_sheets SET submitted_at = now() WHERE reviewer_id = :user"),
            {"user": UUID(me)},
        )
        event = await conn.scalar(
            text("SELECT id FROM proctor_events WHERE interview_id = :interview LIMIT 1"),
            {"interview": scene.ids["interview_id"]},
        )
    read = (await scene.other.get(interview)).json()
    assert (read["reviewing_only"], read["result_choices"]) == (True, [])
    assert (await scene.owner.get(interview)).json()["reviewing_only"] is False
    sheets = (await scene.other.get(f"{interview}/score-sheets")).json()
    theirs = next(sheet["id"] for sheet in sheets["items"] if sheet["reviewer_id"] == manager)

    changes = {
        "a score": await scene.other.post(
            f"{interview}/score-changes",
            json={"scope": "overall", "new_score": 9, "reason": "Not mine to change"},
        ),
        "the feedback's draft": await scene.other.put(
            f"{interview}/candidate-report", json={"items": {}}
        ),
        "releasing the feedback": await scene.other.post(f"{interview}/candidate-report/approve"),
        "withdrawing the feedback": await scene.other.post(
            f"{interview}/candidate-report/withdraw", json={"reason": "Not mine to withdraw"}
        ),
        "who the candidate is": await scene.other.post(
            f"{interview}/identity-check/decision",
            json={"outcome": "different_person", "method": "photos", "note": "Not mine"},
        ),
        "an event": await scene.other.post(
            f"/api/v1/proctoring/{scene.ids['interview_id']}/events/{event or scene.ids['job_id']}"
            "/review",
            json={"outcome": "confirmed", "reason": "Not mine to judge"},
        ),
        "asking someone else": await scene.other.post(
            f"{interview}/score-sheets", json={"reviewer_id": manager}
        ),
        "someone else's scoring": await scene.other.delete(f"{interview}/score-sheets/{theirs}"),
    }
    assert {name: answer.status_code for name, answer in changes.items()} == dict.fromkeys(
        changes, 404
    )
    assert all(
        answer.json()["code"] == "interview-not-found"
        for name, answer in changes.items()
        if name != "someone else's scoring"
    ), {name: answer.json()["code"] for name, answer in changes.items()}
    assert sheets["can_ask"] is False
    assert (await scene.owner.get(f"{interview}/score-sheets")).json()["can_ask"] is True
    # The owner still can.
    assert (await scene.owner.delete(f"{interview}/score-sheets/{theirs}")).status_code == 204
