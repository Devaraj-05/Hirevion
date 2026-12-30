"""Recruitment analytics and KPIs from real data (A6 SP-21; PRD §73, §74, §106): every figure on
the analytics page counted from a small seed whose right answers are worked out by hand below,
read back through the HTTP route the way the page reads it, plus the CSV export.

The seed: job J with 13 applications (12 screened: 5 in Pune, 4 of them shortlisted; 5 in
Chennai, 2 shortlisted; 2 in Delhi, none; one resume read), three recruiter actions on it (one
an override), and job K with one candidate whose interview finished, was evaluated and ended in
a selection, with a desktop run's telemetry.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.analytics.catalogue import ANALYTICS, FUNNEL, KPIS
from hirevion_core.ids import uuid7

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]


@dataclass
class World:
    org: UUID
    recruiter: UUID
    job_j: UUID
    job_k: UUID
    interview: UUID


async def run(engine: AsyncEngine, sql: str, **values: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text(sql), values)


async def candidate(
    engine: AsyncEngine,
    org: UUID,
    job: UUID,
    recruiter: UUID,
    *,
    location: str,
    screened: bool,
    shortlisted: bool,
) -> UUID:
    person, application = uuid7(), uuid7()
    await run(
        engine,
        "INSERT INTO candidates (id, organization_id, name, email, location) "
        "VALUES (:id, :org, 'Seed Person', :email, :location)",
        id=person,
        org=org,
        email=f"p-{person.hex[-10:]}@example.test",
        location=location,
    )
    await run(
        engine,
        "INSERT INTO applications (id, organization_id, candidate_id, job_id, stage, "
        "hiring_status) VALUES (:id, :org, :candidate, :job, 'screened', :status)",
        id=application,
        org=org,
        candidate=person,
        job=job,
        status="shortlisted" if shortlisted else "under_review",
    )
    if screened:
        result = uuid7()
        await run(
            engine,
            "INSERT INTO screening_results (id, organization_id, application_id, job_id, "
            "candidate_id, cache_key, score) VALUES (:id, :org, :app, :job, :candidate, :key, 70)",
            id=result,
            org=org,
            app=application,
            job=job,
            candidate=person,
            key=f"seed-{result}",
        )
        await run(
            engine,
            "UPDATE applications SET screening_result_id = :result WHERE id = :app",
            result=result,
            app=application,
        )
    if shortlisted:
        await run(
            engine,
            "INSERT INTO application_status_history (id, organization_id, application_id, "
            "from_status, to_status, source, actor_id) VALUES (:id, :org, :app, 'under_review', "
            "'shortlisted', 'user', :actor)",
            id=uuid7(),
            org=org,
            app=application,
            actor=recruiter,
        )
    return application


@pytest.fixture
async def world(
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_user,
    make_hiring,
    make_completed_interview,
    add_telemetry,
) -> World:
    org = await make_organization("Acme")
    recruiter = await make_user(org, roles=["recruiter"])
    first = await make_hiring(org, recruiter_id=recruiter)  # J's first application: unscreened
    job_j = first.job_id
    pune = [
        await candidate(
            admin_engine, org, job_j, recruiter, location="Pune", screened=True, shortlisted=i < 4
        )
        for i in range(5)
    ]
    for i in range(5):
        await candidate(
            admin_engine,
            org,
            job_j,
            recruiter,
            location="Chennai",
            screened=True,
            shortlisted=i < 2,
        )
    for _ in range(2):
        await candidate(
            admin_engine, org, job_j, recruiter, location="Delhi", screened=True, shortlisted=False
        )
    # One resume read.
    document = uuid7()
    await run(
        admin_engine,
        "INSERT INTO documents (id, organization_id, kind, size, status) "
        "VALUES (:id, :org, 'resume', 10, 'parsed')",
        id=document,
        org=org,
    )
    await run(
        admin_engine,
        "UPDATE applications SET document_id = :d WHERE id = :a",
        d=document,
        a=pune[0],
    )
    # Three recruiter actions on the AI's ranking; one went against it.
    for app, action, override in (
        (pune[0], "shortlist", False),
        (pune[1], "shortlist", False),
        (pune[4], "reject", True),
    ):
        await run(
            admin_engine,
            "INSERT INTO application_history (id, organization_id, application_id, action, "
            "override, actor_id) VALUES (:id, :org, :app, :action, :override, :actor)",
            id=uuid7(),
            org=org,
            app=app,
            action=action,
            override=override,
            actor=recruiter,
        )

    # K: a finished, evaluated interview that ended in a selection.
    scene = await make_completed_interview(org)
    telemetry = await add_telemetry(scene)
    interview = scene.interview_id
    job_k = scene.hiring.job_id
    await run(
        admin_engine,
        "UPDATE interviews SET invited_at = starts_at, created_by = :r WHERE id = :id",
        r=recruiter,
        id=interview,
    )
    await run(
        admin_engine,
        "UPDATE applications SET hiring_status = 'selected' WHERE id = :app",
        app=scene.hiring.application_id,
    )
    await run(
        admin_engine,
        "INSERT INTO evaluations (id, organization_id, interview_id, sequence, prompt_version, "
        "rubric_version, evaluation_version, status, overall_score, skills, summary, "
        "completed_at) SELECT :id, :org, :iv, 1, 'p', 'r', 'e', 'ready', 7.2, "
        "CAST(:skills AS jsonb), CAST(:summary AS jsonb), completed_at + interval '30 minutes' "
        "FROM interviews WHERE id = :iv",
        id=uuid7(),
        org=org,
        iv=interview,
        skills=json.dumps(
            [{"skill": "PostgreSQL", "score": 8.0}, {"skill": "Python", "score": 6.0}]
        ),
        summary=json.dumps({"coding": {"status": "reviewed", "score": 7.5}}),
    )
    for position, (name, importance) in enumerate(
        (("PostgreSQL", "required"), ("Kubernetes", "required"), ("Docker", "preferred"))
    ):
        await run(
            admin_engine,
            "INSERT INTO job_skills (organization_id, job_id, position, name, importance) "
            "VALUES (:org, :job, :position, :name, :importance)",
            org=org,
            job=job_k,
            position=position,
            name=name,
            importance=importance,
        )
    # Two events reviewed: one a false positive.
    reviewed = list(telemetry.events.values())[:2]
    await run(
        admin_engine,
        "UPDATE proctor_events SET review_status = 'false_positive' WHERE id = :id",
        id=reviewed[0],
    )
    await run(
        admin_engine,
        "UPDATE proctor_events SET review_status = 'confirmed' WHERE id = :id",
        id=reviewed[1],
    )
    # Three segments asked for, two acknowledged.
    for seq, acknowledged in ((1, True), (2, True), (3, False)):
        await run(
            admin_engine,
            "INSERT INTO recording_segments (id, organization_id, interview_id, track, seq, "
            "started_at, duration_ms, bytes, sha256, container, codec, blob_path, state, "
            "acknowledged_at) VALUES (:id, :org, :iv, 'screen-8', :seq, now(), 1000, 10, "
            ":sha, 'webm', 'vp8', :path, :state, :ack)",
            id=uuid7(),
            org=org,
            iv=interview,
            seq=seq,
            sha="a" * 64,
            path=f"{org}/interviews/{interview}/recordings/screen-8/{seq}.webm",
            state="acknowledged" if acknowledged else "requested",
            ack=datetime.now(UTC) if acknowledged else None,
        )
    return World(org=org, recruiter=recruiter, job_j=job_j, job_k=job_k, interview=interview)


@pytest.fixture
async def admin(signed_in, world: World, make_user) -> AsyncClient:
    return await signed_in(world.org, await make_user(world.org, roles=["org_admin"]))


async def read(client: AsyncClient, **params: str) -> dict[str, Any]:
    response = await client.get("/api/v1/analytics", params=params)
    assert response.status_code == 200, response.text
    return dict(response.json())


def kpi(data: dict[str, Any], key: str) -> dict[str, Any]:
    return next(item for item in data["kpis"] if item["key"] == key)


async def test_the_funnel_counts_each_stage_from_the_data(admin: AsyncClient) -> None:
    data = await read(admin)
    stages = {s["stage"]: s["count"] for s in data["funnel"]}
    assert stages == {
        "applications": 14,
        "parsed": 1,
        "screened": 12,
        "shortlisted": 7,  # 6 on J's shortlist, and K's candidate who was interviewed
        "interview_invited": 1,
        "interview_started": 1,
        "interview_completed": 1,
        "recruiter_review": 1,
        "decided": 1,
    }
    assert [s["stage"] for s in data["funnel"]] == [key for key, _ in FUNNEL]
    assert data["outcomes"] == {"selected": 1, "rejected": 0, "on_hold": 0}


async def test_the_rates_jobs_and_interview_figures(admin: AsyncClient, world: World) -> None:
    data = await read(admin)
    assert data["rates"]["screening_conversion"] == round(12 / 14, 4)
    # Of the 12 screened, 6 reached the shortlist (K's candidate went to interview unscreened).
    assert data["rates"]["shortlist_rate"] == 0.5
    assert data["rates"]["shortlist_conversion"] == 0.5
    assert data["rates"]["interview_completion"] == 1.0
    assert data["jobs"][0] == {
        "job_id": str(world.job_j),
        "number": data["jobs"][0]["number"],
        "title": "Backend Engineer",
        "applications": 13,
    }
    assert data["duration"]["interviews"] == 1
    assert data["duration"]["median_minutes"] == pytest.approx(40, abs=1)  # the desktop run's 40
    assert data["skills"] == [
        {"skill": "PostgreSQL", "average": 8.0, "interviews": 1},
        {"skill": "Python", "average": 6.0, "interviews": 1},
    ]
    # The seeded entry keeps no criteria, so there are no points to average.
    assert data["coding"] == {
        "evaluated": 1,
        "asked": 1,
        "average": 7.5,
        "average_points": None,
    }
    assert data["times"]["time_to_shortlist"] is not None
    assert data["times"]["time_to_interview"] is not None
    assert sum(data["proctoring"]["by_severity"].values()) > 0
    assert data["proctoring"]["reviews"] == {"false_positive": 1, "confirmed": 1}
    (person,) = [r for r in data["recruiters"] if r["user_id"] == str(world.recruiter)]
    assert person["status_changes"] == 6 and person["interviews_scheduled"] == 1


async def test_the_kpis_are_measured_as_defined(admin: AsyncClient) -> None:
    data = await read(admin)
    assert [k["key"] for k in data["kpis"]] == [m.key for m in KPIS]
    assert kpi(data, "screening_quality")["value"] == round(2 / 3, 4)
    assert kpi(data, "screening_quality")["details"]["override_rate"] == round(1 / 3, 4)
    assert kpi(data, "screening_quality")["details"]["shortlisted_interview_score"] == 7.2
    assert kpi(data, "recruiter_time_saved")["value"] == 1.2  # 12 resumes x 6 minutes
    assert kpi(data, "shortlist_conversion")["value"] == 0.5
    assert kpi(data, "candidate_drop_off")["value"] == 0.0
    assert kpi(data, "skill_coverage")["value"] == 0.5  # PostgreSQL asked, Kubernetes not
    assert kpi(data, "false_positive_rate")["value"] == 0.5
    assert kpi(data, "recording_availability")["value"] == 1.0
    assert kpi(data, "upload_success")["value"] == round(2 / 3, 4)
    assert kpi(data, "webrtc_reliability")["value"] == 0.0  # the run was interrupted once
    assert kpi(data, "report_generation_time")["value"] == pytest.approx(1800, abs=1)
    assert kpi(data, "interview_duration")["value"] == pytest.approx(40, abs=1)
    # What the database can't measure says where it is measured, and shows no number.
    assert kpi(data, "api_availability") == {
        "key": "api_availability",
        "group": "platform",
        "unit": "rate",
        "value": None,
        "measured_in": "health-dashboards",
        "details": {},
    }
    assert kpi(data, "desktop_crash_rate")["measured_in"] == "crash-reporting"
    steps = {s["step"]: s["count"] for s in data["drop_off"]}
    assert steps == {"invited": 1, "system_check": 1, "consent": 0, "started": 1, "finished": 1}


async def test_the_baseline_minutes_change_the_time_saved(admin: AsyncClient) -> None:
    data = await read(admin, baselineMinutes="10")
    assert kpi(data, "recruiter_time_saved")["value"] == 2.0
    response = await admin.get("/api/v1/analytics", params={"baselineMinutes": "0"})
    assert response.status_code == 422


async def test_adverse_impact_flags_a_group_under_four_fifths(admin: AsyncClient) -> None:
    data = await read(admin)
    location = {g["group"]: g for g in data["adverse_impact"] if g["dimension"] == "location"}
    assert location["Pune"]["selection_rate"] == 0.8
    assert location["Pune"]["impact_ratio"] == 1.0 and not location["Pune"]["flagged"]
    assert location["Chennai"]["selection_rate"] == 0.4
    assert location["Chennai"]["impact_ratio"] == 0.5 and location["Chennai"]["flagged"]
    # Too few to compare: shown, never flagged.
    assert location["Delhi"]["impact_ratio"] is None and not location["Delhi"]["flagged"]
    assert "four-fifths" in data["adverse_impact_definition"]


async def test_the_filters_narrow_the_figures(admin: AsyncClient, world: World) -> None:
    only_k = await read(admin, job=str(world.job_k))
    assert {s["stage"]: s["count"] for s in only_k["funnel"]}["applications"] == 1
    assert only_k["adverse_impact"] == []
    selected = await read(admin, candidateStatus="selected")
    assert {s["stage"]: s["count"] for s in selected["funnel"]}["applications"] == 1


async def test_every_metric_has_its_definition(admin: AsyncClient) -> None:
    data = await read(admin)
    keys = {d["key"] for d in data["definitions"]}
    assert keys == {m.key for m in (*ANALYTICS, *KPIS)}
    assert set(data["funnel_definitions"]) == {key for key, _ in FUNNEL}


async def test_a_table_exports_as_csv_and_the_export_is_audited(
    admin: AsyncClient, admin_engine: AsyncEngine, world: World
) -> None:
    response = await admin.get("/api/v1/analytics/export", params={"table": "impact"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert 'filename="analytics-impact.csv"' in response.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0] == [
        "dimension",
        "group",
        "screened",
        "shortlisted",
        "selection_rate",
        "impact_ratio",
    ]
    assert ["location", "Chennai", "5", "2", "0.4", "0.5"] in rows
    async with admin_engine.connect() as conn:
        audited = await conn.scalar(
            text(
                "SELECT count(*) FROM audit_logs WHERE organization_id = :org "
                "AND action = 'analytics.exported'"
            ),
            {"org": world.org},
        )
    assert audited == 1
    kpis = await admin.get("/api/v1/analytics/export", params={"table": "kpis"})
    assert kpis.text.splitlines()[0] == "kpi,group,unit,value,measured_in"


async def test_a_cell_that_looks_like_a_formula_is_defused(
    admin: AsyncClient, admin_engine: AsyncEngine, world: World
) -> None:
    await run(
        admin_engine,
        "UPDATE jobs SET title = '=HYPERLINK(\"x\")' WHERE id = :job",
        job=world.job_j,
    )
    response = await admin.get("/api/v1/analytics/export", params={"table": "jobs"})
    assert "'=HYPERLINK" in response.text


async def test_a_period_longer_than_a_year_is_refused(admin: AsyncClient) -> None:
    response = await admin.get(
        "/api/v1/analytics",
        params={"from": "2020-01-01T00:00:00Z", "to": "2026-12-01T00:00:00Z"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "window-too-long"


async def test_only_an_end_date_covers_the_30_days_before_it_for_every_figure(
    admin: AsyncClient, admin_engine: AsyncEngine, world: World
) -> None:
    await run(
        admin_engine,
        "UPDATE applications SET created_at = now() - interval '60 days' "
        "WHERE id = (SELECT id FROM applications WHERE job_id = :job ORDER BY id LIMIT 1)",
        job=world.job_j,
    )
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = (midnight + timedelta(days=1)).isoformat()
    data = await read(admin, to=tomorrow)
    assert {s["stage"]: s["count"] for s in data["funnel"]}["applications"] == 13
    assert len(data["daily"]) == 30


async def test_a_role_without_candidates_or_proctoring_sees_neither(
    signed_in, make_user, admin_engine: AsyncEngine, world: World
) -> None:
    role = uuid7()
    await run(
        admin_engine,
        "INSERT INTO roles (id, organization_id, name, system) VALUES (:i, :o, 'Analyst', false)",
        i=role,
        o=world.org,
    )
    await run(
        admin_engine,
        "INSERT INTO role_permissions (organization_id, role_id, permission) "
        "VALUES (:o, :r, 'reports.analytics.view')",
        o=world.org,
        r=role,
    )
    user = await make_user(world.org, roles=[])
    await run(
        admin_engine,
        "INSERT INTO user_roles (organization_id, user_id, role_id) VALUES (:o, :u, :r)",
        o=world.org,
        u=user,
        r=role,
    )
    analyst = await signed_in(world.org, user)
    data = await read(analyst)
    assert data["withheld"] == ["candidates", "proctoring"]
    assert all(stage["count"] == 0 for stage in data["funnel"])
    assert data["adverse_impact"] == [] and data["recruiters"] == []
    assert data["proctoring"] == {"by_severity": {}, "by_event": [], "reviews": {}}
    assert kpi(data, "false_positive_rate")["value"] is None
    # Without reports.export, no CSV either.
    response = await analyst.get("/api/v1/analytics/export", params={"table": "funnel"})
    assert response.status_code == 403


async def test_what_may_be_a_phone_is_counted_apart_from_a_phone(
    admin: AsyncClient, world: World, admin_engine: AsyncEngine, valkey: Redis
) -> None:
    """C9, ADR-0112: neither camera's possible phone reads as a phone in the figures."""

    async def kinds() -> dict[str, int]:
        return {e["event"]: e["count"] for e in (await read(admin))["proctoring"]["by_event"]}

    phones = (await kinds()).get("PHONE_DETECTED", 0)
    for details in ({"sure": False}, {"third_eye": {"sure": False}}, {"sure": True}, {}):
        await run(
            admin_engine,
            "INSERT INTO proctor_events (id, organization_id, proctor_session_id, interview_id, "
            "origin, event, source, started_at, ongoing, severity, details, policy_version) "
            "SELECT :id, organization_id, id, interview_id, 'server', 'PHONE_DETECTED', "
            "'camera', opened_at, false, 'INFO', CAST(:details AS jsonb), 1 "
            "FROM proctor_sessions WHERE interview_id = :iv",
            id=uuid7(),
            iv=world.interview,
            details=json.dumps(details),
        )
    await valkey.flushdb()  # a minute later, so to say (ADR-0137)
    after = await kinds()
    assert after["POSSIBLE_PHONE"] == 2 and after["PHONE_DETECTED"] == phones + 2


# Kept for a minute (audit Q153; ADR-0137)


def applications(data: dict[str, Any]) -> int:
    return int(data["funnel"][0]["count"])


async def test_a_second_look_gets_a_copy_until_somebody_changes_something(
    admin: AsyncClient, admin_engine: AsyncEngine, world: World
) -> None:
    async def one_more() -> None:
        await candidate(
            admin_engine,
            world.org,
            world.job_j,
            world.recruiter,
            location="Pune",
            screened=True,
            shortlisted=False,
        )

    first = await read(admin)
    await one_more()  # what a worker does by itself: seen within a minute
    second = await read(admin)
    assert second == first
    # Another question is counted for itself.
    assert applications(await read(admin, job=str(world.job_j))) == applications(first)

    renamed = await admin.patch(f"/api/v1/jobs/{world.job_j}", json={"title": "Renamed"})
    assert renamed.status_code == 200, renamed.text
    third = await read(admin)
    assert applications(third) == applications(first) + 1
    assert third["counted_at"] > first["counted_at"]
    assert "Renamed" in {job["title"] for job in third["jobs"]}
    # Looking at something isn't a change: the copy stays.
    await admin.get("/api/v1/analytics/export", params={"table": "funnel"})
    assert (await read(admin))["counted_at"] == third["counted_at"]
    # Nor does a note change any figure, and people write them all day.
    someone = (await admin.get("/api/v1/candidates")).json()["items"][0]["id"]
    written = await admin.post(f"/api/v1/candidates/{someone}/notes", json={"body": "Called."})
    assert written.status_code == 201, written.text
    assert (await read(admin))["counted_at"] == third["counted_at"]


async def test_a_copy_is_shared_only_by_people_who_see_the_same(
    admin: AsyncClient,
    signed_in,
    make_user,
    make_organization: MakeOrganization,
    admin_engine: AsyncEngine,
    world: World,
) -> None:
    everything = await read(admin)
    assert applications(everything) == 14
    colleague = await signed_in(world.org, await make_user(world.org, roles=["org_admin"]))
    assert (await read(colleague))["counted_at"] == everything["counted_at"]

    # Someone limited to their own jobs, before and after the limit is set.
    limited = await make_user(world.org, roles=["recruiter"])
    theirs = await signed_in(world.org, limited)
    assert applications(await read(theirs)) == 14
    await run(admin_engine, "UPDATE users SET access_scope = 'own' WHERE id = :u", u=limited)
    assert applications(await read(theirs)) == 0

    other = await make_organization("Other")
    stranger = await signed_in(other, await make_user(other, roles=["org_admin"]))
    assert applications(await read(stranger)) == 0


async def test_the_score_results_are_kept_the_same_way(admin: AsyncClient, valkey: Redis) -> None:
    first = await admin.get("/api/v1/analytics/score-validity")
    assert first.status_code == 200, first.text
    assert (await admin.get("/api/v1/analytics/score-validity")).json() == first.json()
    names = {str(key).split(":")[3] for key in await valkey.keys("analytics:*")}
    assert names == {"score-validity"}
    assert all([0 < await valkey.ttl(key) <= 60 for key in await valkey.keys("analytics:*")])
