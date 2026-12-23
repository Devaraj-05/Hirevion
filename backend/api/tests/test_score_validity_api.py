"""The resume scores beside what happened later, how a hire went, and whom a job's must-haves turn
away, through the API (audit Q32, ADR-0133)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ids import uuid7

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]


async def run(engine: AsyncEngine, sql: str, **values: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(sql), values)


async def ranked(
    engine: AsyncEngine,
    org: UUID,
    job: UUID,
    score: int,
    *,
    status: str = "under_review",
    items: list[dict[str, Any]] | None = None,
) -> UUID:
    """Somebody with a resume score, and what screening found for the must-haves."""
    person, application, result = uuid7(), uuid7(), uuid7()
    await run(
        engine,
        "INSERT INTO candidates (id, organization_id, name, email) "
        "VALUES (:id, :org, 'Seed Person', :email)",
        id=person,
        org=org,
        email=f"p-{person.hex[-10:]}@example.test",
    )
    await run(
        engine,
        "INSERT INTO applications (id, organization_id, candidate_id, job_id, stage, "
        "hiring_status) VALUES (:id, :org, :candidate, :job, 'screened', :status)",
        id=application,
        org=org,
        candidate=person,
        job=job,
        status=status,
    )
    category = "strong" if score >= 90 else "good" if score >= 70 else "partial"
    await run(
        engine,
        "INSERT INTO screening_results (id, organization_id, application_id, job_id, "
        "candidate_id, cache_key, score, match_category, eligibility) VALUES (:id, :org, :app, "
        ":job, :candidate, :key, :score, :category, CAST(:eligibility AS jsonb))",
        id=result,
        org=org,
        app=application,
        job=job,
        candidate=person,
        key=f"seed-{result}",
        score=score,
        category=category,
        eligibility=json.dumps({"version": 1, "status": "pass", "items": items or []}),
    )
    await run(
        engine,
        "UPDATE applications SET screening_result_id = :result WHERE id = :app",
        result=result,
        app=application,
    )
    return application


async def recommend(
    engine: AsyncEngine, org: UUID, application: UUID, author: UUID, word: str
) -> None:
    await run(
        engine,
        "INSERT INTO hiring_inputs (id, organization_id, application_id, author_id, "
        "recommendation, ratings, rationale) VALUES (:id, :org, :app, :author, :word, "
        "CAST('{}' AS jsonb), 'Seen')",
        id=uuid7(),
        org=org,
        app=application,
        author=author,
        word=word,
    )


@dataclass
class World:
    org: UUID
    recruiter: UUID
    job: UUID


@pytest.fixture
async def world(make_organization: MakeOrganization, make_user: Any, make_hiring: Any) -> World:
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    first = await make_hiring(org, recruiter_id=recruiter)
    return World(org, recruiter, first.job_id)


async def test_the_figures_come_from_what_was_recorded(
    world: World, admin_engine: AsyncEngine, signed_in: Any, make_user: Any
) -> None:
    manager = await make_user(world.org, roles=["hiring_manager"])
    for n in range(40):
        application = await ranked(admin_engine, world.org, world.job, 60 + n)
        if n < 36:
            # The first word is taken back: only the latest counts.
            await recommend(admin_engine, world.org, application, manager, "strong_no_hire")
            word = "hire" if n + (n % 3) * 4 > 20 else "no_hire"
            await recommend(admin_engine, world.org, application, manager, word)
    client = await signed_in(world.org, world.recruiter)
    response = await client.get("/api/v1/analytics/score-validity")
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["screened"], body["least_people"], body["least_each"]) == (40, 30, 10)
    by_kind = {one["kind"]: one for one in body["comparisons"]}
    people = by_kind["people"]
    assert (people["people"], people["verdict"]) == (36, "goes_along")
    assert people["correlation"]["low"] > 0
    assert people["correlation"]["jobs"] == 1
    assert [band["category"] for band in people["bands"]] == ["strong", "good", "partial"]
    assert [band["known"] for band in people["bands"]] == [6, 20, 10]
    assert people["cautions"] == ["saw_the_score"]
    assert "latest word" in people["definition"]
    for kind in ("interview", "decision", "work"):
        assert (by_kind[kind]["verdict"], by_kind[kind]["people"]) == ("too_few", 0)
        assert by_kind[kind]["correlation"] is None


async def test_a_decision_counts_only_after_an_interview(
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
    make_completed_interview: Any,
    signed_in: Any,
) -> None:
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["org_admin"])
    scene = await make_completed_interview(org, status="evaluated")
    job = scene.hiring.job_id
    await ranked(admin_engine, org, job, 40, status="rejected")
    # The one who was interviewed: score it, and give them the evaluation and the decision.
    application = scene.hiring.application_id
    result = uuid7()
    await run(
        admin_engine,
        "INSERT INTO screening_results (id, organization_id, application_id, job_id, "
        "candidate_id, cache_key, score, match_category) SELECT :id, organization_id, id, job_id, "
        "candidate_id, 'seen', 91, 'strong' FROM applications WHERE id = :app",
        id=result,
        app=application,
    )
    await run(
        admin_engine,
        "UPDATE applications SET screening_result_id = :result, hiring_status = 'selected' "
        "WHERE id = :app",
        result=result,
        app=application,
    )
    for sequence, kind, score in ((1, "initial", 7.2), (2, "rerun", 3.0)):
        await run(
            admin_engine,
            "INSERT INTO evaluations (id, organization_id, interview_id, sequence, kind, "
            "prompt_version, rubric_version, evaluation_version, status, overall_score) VALUES "
            "(:id, :org, :iv, :sequence, :kind, 'p', 'r', 'e', 'ready', :score)",
            id=uuid7(),
            org=org,
            iv=scene.interview_id,
            sequence=sequence,
            kind=kind,
            score=score,
        )
    client = await signed_in(org, recruiter)

    async def by_kind() -> dict[str, dict[str, Any]]:
        body = (await client.get(f"/api/v1/analytics/score-validity?job={job}")).json()
        return {one["kind"]: one for one in body["comparisons"]}

    found = await by_kind()
    assert (found["decision"]["people"], found["decision"]["left_out"]) == (1, 1)
    [strong] = [band for band in found["interview"]["bands"] if band["category"] == "strong"]
    assert strong["average"] == 7.2  # the first evaluation, not the repeated one

    # How the job went: only for somebody selected, changeable, and gone when taken back.
    path = f"/api/v1/applications/{application}/outcome"
    state = (await client.put(path, json={"outcome": "as_expected"})).json()
    assert state["outcome"] == "as_expected"
    assert (await by_kind())["work"]["people"] == 1
    assert (await client.put(path, json={"outcome": "left_early"})).json()[
        "outcome"
    ] == "left_early"
    [strong] = [band for band in (await by_kind())["work"]["bands"] if band["known"]]
    assert (strong["known"], strong["hits"]) == (1, 0)
    state = (await client.get(f"/api/v1/applications/{application}/hiring")).json()
    assert state["outcome"] == "left_early"
    assert (await client.put(path, json={"outcome": None})).json()["outcome"] is None
    assert (await by_kind())["work"]["people"] == 0
    assert (await client.put(path, json={"outcome": "superb"})).status_code == 422
    async with admin_engine.connect() as conn:
        audited = await conn.scalar(
            text(
                "SELECT count(*) FROM audit_logs WHERE organization_id = :org "
                "AND action = 'application.outcome_recorded'"
            ),
            {"org": org},
        )
    assert audited == 3


async def test_nobody_but_the_selected_has_an_outcome(
    world: World, admin_engine: AsyncEngine, signed_in: Any
) -> None:
    application = await ranked(admin_engine, world.org, world.job, 80)
    client = await signed_in(world.org, world.recruiter)
    path = f"/api/v1/applications/{application}/outcome"
    refused = await client.put(path, json={"outcome": "above"})
    assert (refused.status_code, refused.json()["code"]) == (409, "not-selected")


async def test_another_organisation_and_a_reviewer_see_nothing_of_it(
    world: World,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user: Any,
    signed_in: Any,
) -> None:
    application = await ranked(admin_engine, world.org, world.job, 80, status="selected")
    other = await make_organization("Other")
    stranger = await make_user(other, roles=["org_admin"])
    client = await signed_in(other, stranger)
    assert (await client.get("/api/v1/analytics/score-validity")).json()["screened"] == 0
    path = f"/api/v1/applications/{application}/outcome"
    assert (await client.put(path, json={"outcome": "above"})).status_code == 404
    assert (await client.get(f"/api/v1/jobs/{world.job}/must-haves")).status_code == 404


async def test_the_must_haves_say_whom_they_turn_away(
    world: World, admin_engine: AsyncEngine, signed_in: Any
) -> None:
    client = await signed_in(world.org, world.recruiter)
    names = ["Python", "Apache Kafka", "Rust", "Go", "Scala", "Erlang"]
    skill = {"importance": "required", "kind": "technical", "weight": 1, "alternatives": []}
    body = {
        "skills": [{**skill, "name": name, "mandatory": name != "Erlang"} for name in names],
        "requirements": [],
        "alternative_titles": [],
        "seniority": None,
        "industry": None,
    }
    path = f"/api/v1/jobs/{world.job}"
    assert (await client.put(f"{path}/criteria", json=body)).status_code == 200
    found = (await client.get(f"{path}/must-haves")).json()
    assert [item["label"] for item in found["items"]] == names[:5]
    assert (found["limit"], found["checked"], found["warnings"]) == (5, 0, [])

    keys = {item["label"]: item["key"] for item in found["items"]}
    first: UUID | None = None
    for n in range(10):
        items = [
            {
                "key": keys[name],
                "kind": "skill",
                "label": name,
                "mandatory": True,
                "on_fail": "not_eligible",
                "status": "fail" if name == "Apache Kafka" and n < 9 else "pass",
                "reason": "Not on the resume",
            }
            for name in keys
        ]
        application = await ranked(admin_engine, world.org, world.job, 80, items=items)
        first = first or application
    found = (await client.get(f"{path}/must-haves")).json()
    assert (found["checked"], found["turned_away"]) == (10, 9)
    assert found["warnings"] == ["turns_most_away"]
    kafka = next(item for item in found["items"] if item["label"] == "Apache Kafka")
    assert (kafka["failed"], kafka["alone"]) == (9, 9)

    # A recruiter's word counts as it does in the ranking.
    await run(
        admin_engine,
        "INSERT INTO requirement_verifications (id, organization_id, application_id, key, status, "
        "reason, verified_by) VALUES (:id, :org, :app, :key, 'pass', 'Told us', :by)",
        id=uuid7(),
        org=world.org,
        app=first,
        key=keys["Apache Kafka"],
        by=world.recruiter,
    )
    assert (await client.get(f"{path}/must-haves")).json()["turned_away"] == 8

    # One more must-have is too many, and nobody has been checked against it yet.
    body["skills"] = [{**skill, "name": name, "mandatory": True} for name in names]
    assert (await client.put(f"{path}/criteria", json=body)).status_code == 200
    found = (await client.get(f"{path}/must-haves")).json()
    assert (len(found["items"]), found["checked"]) == (6, 0)
    assert found["warnings"] == ["too_many"]
