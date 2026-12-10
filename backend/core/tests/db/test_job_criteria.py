"""A job's matching criteria (C8-35, ADR-0093): skills with their weight, gate, evidence level and
alternatives, typed requirements with their policies, versioned with the job."""

from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Invalid
from hirevion_core.db.session import Database
from hirevion_core.documents import intake
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, RequirementInput, SkillInput
from hirevion_core.models import Document, Job, JobRequirement, JobSkill, JobVersion

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]

SKILLS = [
    SkillInput(
        "Python",
        "required",
        kind="technical",
        weight=3,
        mandatory=True,
        min_evidence="professional",
        alternatives=("Django",),
        quote="strong Python",
        origin="jd",
    ),
    SkillInput("Kafka", "preferred"),
    SkillInput("Communication", "required", kind="soft"),
]
REQUIREMENTS = [
    RequirementInput("experience", "At least 5 years of experience", mandatory=True),
    RequirementInput(
        "education",
        "A bachelor's degree in computer science",
        rule={"level": "bachelor", "fields": ["Computer Science"]},
    ),
    RequirementInput(
        "certification",
        "AWS Certified Solutions Architect",
        rule={"name": "AWS Certified Solutions Architect"},
        mandatory=True,
        on_fail="review",
        if_absent="fail",
    ),
    RequirementInput("custom", "Can work night shifts", rule={"topic": "shift"}),
]


@pytest.fixture
async def acme(make_organization: MakeOrganization, make_user) -> Actor:
    organization = await make_organization("Acme")
    user = await make_user(organization, roles=["recruiter"])
    return Actor(user, organization, frozenset(permissions_for(["recruiter"])))


async def new_job(app_db: Database, actor: Actor) -> UUID:
    async with app_db.tenant(actor.organization_id) as session:
        job = await jobs.create_job(session, actor, JobChanges(title="Backend Engineer"))
        return job.id


async def criteria(app_db: Database, actor: Actor, job_id: UUID) -> tuple[Any, Any]:
    async with app_db.tenant(actor.organization_id) as session:
        skills = (
            await session.scalars(
                select(JobSkill).where(JobSkill.job_id == job_id).order_by(JobSkill.position)
            )
        ).all()
        requirements = (
            await session.scalars(
                select(JobRequirement)
                .where(JobRequirement.job_id == job_id)
                .order_by(JobRequirement.position)
            )
        ).all()
        return skills, requirements


async def test_the_criteria_are_kept_and_versioned_with_the_job(
    app_db: Database, admin_engine: AsyncEngine, acme: Actor
) -> None:
    job_id = await new_job(app_db, acme)
    async with app_db.tenant(acme.organization_id) as session:
        job = await jobs.update_criteria(
            session,
            acme,
            job_id,
            JobChanges(
                skills=SKILLS,
                requirements=REQUIREMENTS,
                alternative_titles=["Platform Engineer"],
                seniority="senior",
                industry="Payments",
                experience_min=Decimal("5"),
            ),
        )
        assert job.version == 2
        assert (job.alternative_titles, job.seniority, job.industry) == (
            ["Platform Engineer"],
            "senior",
            "Payments",
        )

    skills, requirements = await criteria(app_db, acme, job_id)
    python = skills[0]
    assert (python.kind, python.weight, python.mandatory, python.min_evidence) == (
        "technical",
        3,
        True,
        "professional",
    )
    assert (python.alternatives, python.quote, python.origin) == (["Django"], "strong Python", "jd")
    # A new skill without settings gets the defaults.
    kafka = skills[1]
    assert (kafka.kind, kafka.weight, kafka.mandatory, kafka.min_evidence) == (
        "technical",
        1,
        False,
        "any",
    )
    assert (kafka.alternatives, kafka.origin) == ([], "recruiter")
    assert skills[2].kind == "soft"
    assert [(r.kind, r.mandatory, r.on_fail, r.if_absent) for r in requirements] == [
        ("experience", True, "not_eligible", "review"),
        ("education", False, "not_eligible", "review"),
        ("certification", True, "review", "fail"),
        ("custom", False, "not_eligible", "review"),
    ]
    assert requirements[1].rule == {"level": "bachelor", "fields": ["Computer Science"]}

    async with app_db.tenant(acme.organization_id) as session:
        version = await session.get_one(JobVersion, (job_id, 2))
    assert version.reason == "criteria"
    snapshot = version.snapshot
    assert snapshot["seniority"] == "senior"
    assert snapshot["alternative_titles"] == ["Platform Engineer"]
    assert snapshot["skills"][0] == {
        "name": "Python",
        "skill_id": snapshot["skills"][0]["skill_id"],
        "importance": "required",
        "min_years": None,
        "kind": "technical",
        "weight": 3,
        "mandatory": True,
        "min_evidence": "professional",
        "alternatives": ["Django"],
        "quote": "strong Python",
        "origin": "jd",
    }
    assert [r["kind"] for r in snapshot["requirements"]] == [
        "experience",
        "education",
        "certification",
        "custom",
    ]
    async with admin_engine.connect() as conn:
        actions = (
            await conn.scalars(
                text("SELECT action FROM audit_logs WHERE organization_id = :o ORDER BY seq"),
                {"o": acme.organization_id},
            )
        ).all()
    assert "job.criteria.updated" in actions

    # Saving the same criteria again makes no new version.
    async with app_db.tenant(acme.organization_id) as session:
        again = await jobs.update_criteria(
            session, acme, job_id, JobChanges(skills=SKILLS, requirements=REQUIREMENTS)
        )
        assert again.version == 2


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        (JobChanges(requirements=[RequirementInput("lottery", "Lucky")]), "invalid-kind"),
        (JobChanges(requirements=[RequirementInput("custom", "  ")]), "statement-required"),
        (JobChanges(requirements=[RequirementInput("custom", "x" * 301)]), "too-long"),
        (
            JobChanges(requirements=[RequirementInput("education", "Degree", rule={"grade": 1})]),
            "invalid-rule",
        ),
        (
            JobChanges(
                requirements=[RequirementInput("education", "Degree", rule={"level": "phd"})]
            ),
            "invalid-rule",
        ),
        (
            JobChanges(requirements=[RequirementInput("certification", "AWS", rule={})]),
            "invalid-rule",
        ),
        (
            JobChanges(requirements=[RequirementInput("custom", "Shifts", on_fail="reject")]),
            "invalid-policy",
        ),
        (
            JobChanges(
                requirements=[
                    RequirementInput("experience", "5 years"),
                    RequirementInput("experience", "6 years"),
                ]
            ),
            "duplicate-requirement",
        ),
        (JobChanges(requirements=[RequirementInput("custom", "x")] * 51), "too-many"),
        (JobChanges(skills=[SkillInput("Python", weight=6)]), "invalid-weight"),
        (JobChanges(skills=[SkillInput("Python", kind="magic")]), "invalid-kind"),
        (JobChanges(skills=[SkillInput("Python", min_evidence="rumour")]), "invalid-evidence"),
        (JobChanges(skills=[SkillInput("Python", alternatives=("x",) * 11)]), "too-many"),
        (JobChanges(seniority="wizard"), "invalid-seniority"),
        (JobChanges(alternative_titles=["x" * 201]), "too-long"),
    ],
)
async def test_criteria_are_checked(
    app_db: Database, acme: Actor, changes: JobChanges, code: str
) -> None:
    job_id = await new_job(app_db, acme)
    with pytest.raises(Invalid) as refused:
        async with app_db.tenant(acme.organization_id) as session:
            await jobs.update_criteria(session, acme, job_id, changes)
    assert refused.value.code == code


async def test_an_edit_that_doesnt_send_the_settings_keeps_them(
    app_db: Database, acme: Actor
) -> None:
    """The Edit details sheet and the description review send only names and importance."""
    job_id = await new_job(app_db, acme)
    async with app_db.tenant(acme.organization_id) as session:
        await jobs.update_criteria(session, acme, job_id, JobChanges(skills=SKILLS))
        await jobs.update_job(
            session,
            acme,
            job_id,
            JobChanges(skills=[SkillInput("Python", "required"), SkillInput("Go", "preferred")]),
        )
    skills, _ = await criteria(app_db, acme, job_id)
    python, go = skills
    assert (python.weight, python.mandatory, python.min_evidence, python.alternatives) == (
        3,
        True,
        "professional",
        ["Django"],
    )
    assert (python.quote, python.origin) == ("strong Python", "jd")
    assert (go.weight, go.mandatory, go.origin) == (1, False, "recruiter")


V2_EXTRACTION: dict[str, Any] = {
    "title": "Senior Backend Engineer",
    "required_skills": [
        {"name": "Python", "skill_id": None, "quote": "strong Python", "mandatory": True}
    ],
    "preferred_skills": [{"name": "Kafka", "skill_id": None, "quote": "Kafka", "mandatory": False}],
    "soft_skills": [
        {
            "name": "Communication",
            "skill_id": None,
            "quote": "Excellent communication skills",
            "importance": "must_have",
            "mandatory": False,
        }
    ],
    "experience_min": 5,
    "experience_max": None,
    "experience_quote": "Minimum 5 years of backend development",
    "experience_mandatory": True,
    "alternative_titles": [{"text": "Platform Engineer", "quote": "Platform Engineer"}],
    "industry": None,
    "seniority": "senior",
    "seniority_quote": "Senior Backend Engineer",
    "employment_type": None,
    "education": [],
    "certifications": [
        {
            "name": "AWS Certified Solutions Architect",
            "importance": "must_have",
            "mandatory": True,
            "quote": "AWS Certified Solutions Architect is mandatory",
        }
    ],
    "eligibility": [],
    "responsibilities": [],
    "qualifications": [],
    "domain": [],
    "location": None,
    "work_model": None,
}
JD_TEXT = (
    "Senior Backend Engineer\nMinimum 5 years of backend development\nMust have strong Python\n"
    "Kafka\nExcellent communication skills\nAWS Certified Solutions Architect is mandatory\n"
)


async def parsed_description(app_db: Database, actor: Actor, job_id: UUID) -> UUID:
    async with app_db.tenant(actor.organization_id) as session:
        document = await intake.submit_jd_text(session, actor, job_id, JD_TEXT)
        document.status = "parsed"
        document.extraction = V2_EXTRACTION
        return document.id


async def test_applying_a_reviewed_description_keeps_what_the_form_doesnt_carry(
    app_db: Database, acme: Actor
) -> None:
    """The review form sends the skills' names and importance; the requirements, the soft skills,
    the quotes and the role's fields come from the description itself."""
    job_id = await new_job(app_db, acme)
    document_id = await parsed_description(app_db, acme, job_id)
    async with app_db.tenant(acme.organization_id) as session:
        job = await jobs.apply_jd(
            session,
            acme,
            job_id,
            document_id,
            JobChanges(
                title="Senior Backend Engineer",
                skills=[SkillInput("Python", "required"), SkillInput("Go", "preferred")],
            ),
        )
        assert (job.seniority, job.alternative_titles) == ("senior", ["Platform Engineer"])
    skills, requirements = await criteria(app_db, acme, job_id)
    assert [(s.name, s.kind, s.origin) for s in skills] == [
        ("Python", "technical", "jd"),
        ("Go", "technical", "recruiter"),
        ("Communication", "soft", "jd"),
    ]
    assert (skills[0].quote, skills[0].mandatory) == ("strong Python", True)
    assert [(r.kind, r.mandatory, r.origin) for r in requirements] == [
        ("experience", True, "jd"),
        ("certification", True, "jd"),
    ]


async def test_an_imported_job_fills_in_its_criteria(app_db: Database, acme: Actor) -> None:
    async with app_db.tenant(acme.organization_id) as session:
        job, document = await jobs.import_job_text(session, acme, JD_TEXT)
        job_id, document_id = job.id, document.id
    async with app_db.tenant(acme.organization_id) as session:
        document = await session.get_one(Document, document_id)
        document.status = "parsed"
        document.extraction = V2_EXTRACTION
        filled = await jobs.fill_imported_job(session, document)
        assert filled is not None
    async with app_db.tenant(acme.organization_id) as session:
        job = await session.get_one(Job, job_id)
        assert (job.title, job.seniority) == ("Senior Backend Engineer", "senior")
    skills, requirements = await criteria(app_db, acme, job_id)
    # The taxonomy spells each skill its own way.
    assert [s.name for s in skills] == ["Python", "Apache Kafka", "Communication"]
    assert [r.kind for r in requirements] == ["experience", "certification"]
