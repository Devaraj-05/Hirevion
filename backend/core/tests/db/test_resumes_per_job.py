"""A resume stays in its job (C8-23, ADR-0080): one person uploaded to two jobs with two
different resumes is ranked and interviewed on each job's own resume. The person's record holds
the latest resume, but neither job reads it in place of its own."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from hirevion_core.access.actor import Actor
from hirevion_core.access.scope import ResourceScope
from hirevion_core.ai import build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.candidates import profiles
from hirevion_core.db.session import Database
from hirevion_core.documents.resume import ResumeResult
from hirevion_core.engine.context import ContextBuilder
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7
from hirevion_core.interviews import assignment
from hirevion_core.interviews.assignment import Assignment
from hirevion_core.interviews.plan import _inputs
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, SkillInput
from hirevion_core.models import Application, Candidate, Document, Interview, Job
from hirevion_core.screening.engine import screen_application

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
DIMENSIONS = 1536


def vector(axis: int) -> list[float]:
    out = [0.0] * DIMENSIONS
    out[axis] = 1.0
    return out


def item(value: Any) -> dict[str, Any]:
    return {"value": value, "quote": str(value), "page": 1, "section": None}


def resume_profile(skill: str, title: str, years: int) -> dict[str, Any]:
    return {
        "name": item("Asha Rao"),
        "email": item("asha.rao@example.test"),
        "skills": [{"name": skill, "years": years, "quote": skill}],
        "total_experience_years": years,
        "positions": [{"title": title, "company": "Acme", "current": True}],
    }


async def upload(
    session: Any, actor: Actor, job: Job, profile: dict[str, Any], axis: int, sha: str
) -> Document:
    """What the documents pipeline does with a parsed resume (`_save_resume`)."""
    document = Document(
        organization_id=actor.organization_id,
        kind="resume",
        job_id=job.id,
        sha256=sha * 64,
        text="\n".join(
            ("Asha Rao", profile["positions"][0]["title"], "Skills", profile["skills"][0]["name"])
        ),
        status="parsed",
        created_by=actor.user_id,
    )
    session.add(document)
    await session.flush()
    await profiles.build(
        session, document, ResumeResult(profile, 0, "fake"), flags={}, embedding=vector(axis)
    )
    document.embedding = vector(axis)
    document.extraction = {**profile, "dropped": 0, "sections": [], "model": "fake"}
    await session.flush()
    return document


@pytest.fixture
async def acme(make_organization: MakeOrganization, make_user) -> Actor:
    organization = await make_organization("Acme")
    user = await make_user(organization, roles=["recruiter"])
    return Actor(user, organization, frozenset(permissions_for(["recruiter"])))


async def two_jobs_one_person(app_db: Database, acme: Actor) -> tuple[Job, Job, Candidate]:
    async with app_db.tenant(acme.organization_id) as session:
        both = [SkillInput("Python"), SkillInput("Go")]
        data = await jobs.create_job(session, acme, JobChanges(title="Data", skills=both))
        platform = await jobs.create_job(session, acme, JobChanges(title="Platform", skills=both))
        # Both jobs read like the first resume, so its embedding matches and the other's doesn't.
        data.embedding = platform.embedding = vector(0)
        await upload(session, acme, data, resume_profile("Python", "Data engineer", 3), 0, "a")
        await upload(session, acme, platform, resume_profile("Go", "Go developer", 9), 1, "b")
        candidate = await session.scalar(select(Candidate))
        assert candidate is not None
        # One person, whose record now holds the later resume.
        assert (await session.scalar(select(Candidate.profile)))["skills"][0]["name"] == "Go"
        return data, platform, candidate


async def application_for(app_db: Database, acme: Actor, job: Job) -> UUID:
    async with app_db.tenant(acme.organization_id) as session:
        found = await session.scalar(select(Application.id).where(Application.job_id == job.id))
        assert found is not None
        return found


async def test_each_job_ranks_the_resume_uploaded_to_it(app_db: Database, acme: Actor) -> None:
    data, platform, _ = await two_jobs_one_person(app_db, acme)
    ai = build_ai(AiSettings(profile="mock"), app_db)
    assert isinstance(ai.llm, MockLLM)
    sent: list[str] = []

    def assess(messages: Any) -> Any:
        sent.append(messages[-1]["content"])
        factor = {"score": 50, "evidence": []}
        return {
            "roles": factor,
            "projects": factor,
            "domain": factor,
            "education": factor,
            "location": factor,
            "strengths": [],
            "concerns": [],
            "missing_requirements": [],
        }

    ai.llm.scripted["screening.assess"] = assess
    first = await screen_application(
        app_db, ai, acme.organization_id, await application_for(app_db, acme, data)
    )
    second = await screen_application(
        app_db, ai, acme.organization_id, await application_for(app_db, acme, platform)
    )
    assert first is not None and second is not None
    assert (first.skill_match["matched_required"], first.skill_match["missing_required"]) == (
        ["Python"],
        ["Go"],
    )
    assert (second.skill_match["matched_required"], second.skill_match["missing_required"]) == (
        ["Go"],
        ["Python"],
    )
    assert (first.experience["years"], second.experience["years"]) == (3, 9)
    assert first.semantic_similarity == pytest.approx(1.0)
    assert second.semantic_similarity == pytest.approx(0.0)
    assert "Data engineer" in sent[0] and "Go developer" not in sent[0]


async def test_a_resume_for_another_job_doesnt_change_this_jobs_result(
    app_db: Database, acme: Actor
) -> None:
    data, _, _ = await two_jobs_one_person(app_db, acme)
    ai = build_ai(AiSettings(profile="mock"), app_db)
    assert isinstance(ai.llm, MockLLM)
    ai.llm.scripted["screening.assess"] = lambda _: {
        **{k: {"score": 50, "evidence": []} for k in ("roles", "projects", "domain")},
        **{k: {"score": 50, "evidence": []} for k in ("education", "location")},
        "strengths": [],
        "concerns": [],
        "missing_requirements": [],
    }
    application_id = await application_for(app_db, acme, data)
    first = await screen_application(app_db, ai, acme.organization_id, application_id)
    async with app_db.tenant(acme.organization_id) as session:
        later = await jobs.create_job(session, acme, JobChanges(title="Later"))
        await upload(session, acme, later, resume_profile("Rust", "Rust developer", 12), 2, "c")
    again = await screen_application(app_db, ai, acme.organization_id, application_id)
    assert first is not None and again is not None
    assert again.id == first.id  # the same inputs: the result is reused, not redone


async def test_an_interview_asks_about_the_resume_for_its_job(
    app_db: Database, acme: Actor, make_hiring
) -> None:
    data, _, _ = await two_jobs_one_person(app_db, acme)
    application_id = await application_for(app_db, acme, data)
    template_id = (await make_hiring(acme.organization_id)).template_id
    async with app_db.tenant(acme.organization_id) as session:
        job = await session.get_one(Job, data.id)
        job.status = "open"
        made = await assignment.assign(
            session,
            acme,
            Assignment(
                application_ids=[application_id],
                template_id=template_id,
                starts_at=datetime.now(UTC) + timedelta(days=1),
                expires_at=datetime.now(UTC) + timedelta(days=2),
                invite=False,
            ),
            ResourceScope(uuid7(), organization_wide=True, team_ids=frozenset()),
            settings=IdentitySettings(hibp_enabled=False),
        )
        assert made.created, made.skipped
        interview = await session.get_one(Interview, made.created[0].id)
        context = await ContextBuilder().build(session, interview)
        inputs = await _inputs(session, interview)
    assert [s["name"] for s in context.profile["skills"]] == ["Python"]
    assert context.candidate.experience_years == 3
    assert "Data engineer" in inputs.resume
    assert "Go developer" not in inputs.resume
    assert Decimal(3) == Decimal(str(context.profile["total_experience_years"]))
