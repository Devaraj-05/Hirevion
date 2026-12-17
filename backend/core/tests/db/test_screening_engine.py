"""Screening one application, v2 (C8-39, ADR-0097): eligibility, matching and a deterministic score
kept with its categories; the cache; blind passages; and a recruiter's verifications (C8-37)."""

from collections.abc import Awaitable, Callable, Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import func, select, update

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import ChatMessage
from hirevion_core.candidates import profiles
from hirevion_core.db.session import Database
from hirevion_core.documents.resume import ResumeResult
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, RequirementInput, SkillInput
from hirevion_core.models import (
    Application,
    ApplicationHistory,
    AuditLog,
    Document,
    Job,
    RequirementVerification,
    ScreeningResult,
)
from hirevion_core.screening import config, verification
from hirevion_core.screening.engine import screen_application
from hirevion_core.screening.evidence import PURPOSE as EVIDENCE

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]

RESUME = (
    "Asha Rao\nasha.rao@example.test | +91 98765 43210 | Pune\n\n"
    "Summary\nAsha Rao, backend engineer for payments\n\n"
    "Skills\nPython, Kubernetes\n\n"
    "Experience\nSenior Backend Engineer, Acme Payments (2019 - 2024)\n"
    "- Built a payments gateway handling UPI transfers\nPython\n\n"
    "Personal Details\nDate of Birth: 14/03/1996\nMarital Status: Married\n"
)
SIX_YEARS = {
    "company": "Acme Payments",
    "title": "Senior Backend Engineer",
    "start": "2019-01",
    "end": "2024-12",
    "quote": "Senior Backend Engineer, Acme Payments (2019 - 2024)",
    "responsibilities": [
        {"text": "Payments", "quote": "Built a payments gateway handling UPI transfers"}
    ],
    "technologies": ["Python"],
    "technologies_quote": "Python",
}


class Recorder:
    """The evidence call's messages, with an answer that judges nothing."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def __call__(self, messages: Sequence[ChatMessage]) -> Any:
        self.sent.append(messages[-1]["content"])
        return {"verdicts": []}


@pytest.fixture
async def acme(make_organization: MakeOrganization, make_user) -> Actor:
    organization = await make_organization("Acme")
    user = await make_user(organization, roles=["recruiter"])
    return Actor(user, organization, frozenset(permissions_for(["recruiter"])))


@pytest.fixture
def ai(app_db: Database) -> AiServices:
    return build_ai(AiSettings(profile="mock"), app_db)


async def setup(
    app_db: Database,
    acme: Actor,
    *,
    years: float = 6,
    positions: Sequence[dict[str, Any]] = (SIX_YEARS,),
    requirements: Sequence[RequirementInput] = (),
) -> tuple[Job, Application]:
    async with app_db.tenant(acme.organization_id) as session:
        job = await jobs.create_job(
            session,
            acme,
            JobChanges(
                title="Backend Engineer",
                experience_min=Decimal(4),
                responsibilities=["Build payment gateways"],
                skills=[
                    SkillInput("Python"),
                    SkillInput("Kubernetes", min_years=Decimal(3)),
                    SkillInput("Terraform", mandatory=True),  # a gate (C8-37)
                    SkillInput("Go", "preferred"),
                ],
                requirements=list(requirements),
            ),
        )
        document = Document(
            organization_id=acme.organization_id,
            kind="resume",
            job_id=job.id,
            sha256="a" * 64,
            text=RESUME,
            status="parsed",
            created_by=acme.user_id,
        )
        session.add(document)
        await session.flush()

        def item(value: str) -> dict[str, Any]:
            return {"value": value, "quote": value, "page": 1, "section": None}

        profile = {
            "name": item("Asha Rao"),
            "email": item("asha.rao@example.test"),
            "summary": {
                "value": "Backend engineer",
                "quote": "Asha Rao, backend engineer for payments",
            },
            "skills": [
                {"name": "Python", "years": 6, "quote": "Python"},
                {"name": "Kubernetes", "years": 2, "quote": "Kubernetes"},
            ],
            "total_experience_years": years,
            "positions": list(positions),
        }
        await profiles.build(
            session, document, ResumeResult(profile, 0, "fake"), flags={}, embedding=None
        )
        document.extraction = dict(profile)
        application = await session.scalar(select(Application))
        assert application is not None
        return job, application


async def test_an_application_is_scored_from_its_evidence(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    _, application = await setup(app_db, acme)
    result = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert result is not None and result.scoring_version == 2

    skills = {record["name"]: record for record in result.criteria["skills"]}  # type: ignore[index]
    assert (skills["Python"]["match"], skills["Python"]["level"]) == ("direct", "professional")
    # Kubernetes is only listed, with none of the three years the job asks for.
    assert (skills["Kubernetes"]["status"], skills["Kubernetes"]["meets_years"]) == (
        "partial",
        False,
    )
    assert skills["Terraform"]["status"] == "no_match"
    categories = result.categories
    assert categories is not None
    # Must-have: (1 + 0.35 x 0.5 + 0) / 3; experience: all 72 months are relevant (Python at work),
    # and the title says nothing with the mock's vectors: 0.8 x 1 + 0.2 x 0.
    assert categories["must_have"]["score"] == 0.3917
    assert categories["experience"]["score"] == 0.8
    assert categories["responsibilities"]["score"] == 0.0  # nothing judged it
    assert categories["education"]["applicable"] is False
    # (35 x 0.3917 + 25 x 0.8) / 90 of the weights that apply.
    assert (result.score, result.match_category) == (37, "partial")
    assert (result.relevant_months, result.total_months) == (72, 72)
    assert result.required_coverage == round(2 / 3, 4)

    # What the current screens read, in v2.
    assert result.skill_match["matched_required"] == ["Python", "Kubernetes"]
    assert result.skill_match["missing_required"] == ["Terraform"]
    assert result.knockouts == ["Terraform: Not on the resume"]
    assert result.eligibility is not None and result.eligibility["status"] == "fail"
    assert "Required skill: Terraform" in result.missing
    assert result.strengths[0] == "Python: used at work for 6 years"
    assert result.versions["scoring"] == 2 and result.versions["matching"] == 1

    async with app_db.tenant(acme.organization_id) as session:
        stored = await session.get_one(Application, application.id)
        assert (stored.stage, stored.screening_result_id) == ("screened", result.id)
        history = (await session.scalars(select(ApplicationHistory))).all()
        assert [(h.from_stage, h.to_stage, h.score) for h in history] == [
            ("parsed", "screened", 37)
        ]


async def test_the_ai_reads_blind_passages(app_db: Database, acme: Actor, ai: AiServices) -> None:
    _, application = await setup(app_db, acme)
    recorder = Recorder()
    assert isinstance(ai.llm, MockLLM)
    ai.llm.scripted[EVIDENCE] = recorder
    await screen_application(app_db, ai, acme.organization_id, application.id)
    [sent] = recorder.sent
    for hidden in ("Asha", "asha.rao@", "98765", "14/03/1996", "Married"):
        assert hidden not in sent, hidden
    assert "Built a payments gateway handling UPI transfers" in sent


async def test_results_are_reused_and_a_new_configuration_makes_a_new_one(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    job, application = await setup(app_db, acme)
    assert isinstance(ai.llm, MockLLM)
    first = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert first is not None
    calls = ai.llm.calls

    again = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert again is not None and again.id == first.id
    assert ai.llm.calls == calls

    async with app_db.tenant(acme.organization_id) as session:
        await config.save(session, acme, job.id, blind=False)
    third = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert third is not None and third.id != first.id and ai.llm.calls == calls + 1
    assert third.criteria is not None and third.criteria["blind"] is False


TWO_YEARS = {
    "company": "Acme Payments",
    "title": "Backend Engineer",
    "start": "2022-01",
    "end": "2023-12",
    "quote": "Backend Engineer, Acme Payments",
}
EXPERIENCE_GATE = RequirementInput("experience", "At least 4 years of experience", mandatory=True)


async def test_too_few_years_raise_a_knock_out_flag(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    _, application = await setup(
        app_db, acme, years=2, positions=[TWO_YEARS], requirements=[EXPERIENCE_GATE]
    )
    result = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert result is not None
    assert (
        "At least 4 years of experience: 2 years of professional work; "
        "the job asks for at least 4 years"
    ) in result.knockouts
    # Python is only listed, so none of the two years counts as relevant.
    assert (result.total_months, result.relevant_months) == (24, 0)


# Eligibility (C8-37)


async def test_a_reused_result_gains_its_eligibility_without_an_ai_call(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    _, application = await setup(app_db, acme)
    assert isinstance(ai.llm, MockLLM)
    first = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert first is not None
    async with app_db.tenant(acme.organization_id) as session:  # as made before C8-37
        await session.execute(
            update(ScreeningResult)
            .where(ScreeningResult.id == first.id)
            .values(eligibility=None, knockouts=["Missing required skills: Terraform"])
        )
    calls = ai.llm.calls

    again = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert again is not None and again.id == first.id and ai.llm.calls == calls
    assert again.eligibility is not None and again.eligibility["version"] == 1
    assert again.knockouts == ["Terraform: Not on the resume"]


async def test_a_gate_skill_follows_the_configured_policy(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    job, application = await setup(app_db, acme)
    async with app_db.tenant(acme.organization_id) as session:
        await config.save(session, acme, job.id, policies={"gate_skills": "review"})
    result = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert result is not None and result.eligibility is not None
    [terraform] = [i for i in result.eligibility["items"] if i["label"] == "Terraform"]
    assert (terraform["on_fail"], result.eligibility["status"]) == ("review", "needs_review")


async def verified_count(app_db: Database, acme: Actor, action: str) -> int:
    async with app_db.tenant(acme.organization_id) as session:
        return int(
            await session.scalar(
                select(func.count()).select_from(AuditLog).where(AuditLog.action == action)
            )
            or 0
        )


async def test_a_recruiter_verifies_a_requirement_and_the_overall_follows(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    _, application = await setup(app_db, acme)
    assert isinstance(ai.llm, MockLLM)
    result = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert result is not None and result.eligibility is not None
    [terraform] = [i for i in result.eligibility["items"] if i["label"] == "Terraform"]
    calls = ai.llm.calls

    async with app_db.tenant(acme.organization_id) as session:
        seen = await verification.verify(
            session, acme, application.id, terraform["key"], "pass", " Wrote our modules "
        )
        assert seen is not None and seen["status"] == "pass"
        [item] = [i for i in seen["items"] if i["key"] == terraform["key"]]
        assert (item["status"], item["assessed"]) == ("pass", "fail")
        assert item["verification"]["reason"] == "Wrote our modules"
        assert item["verification"]["verified_by"] == str(acme.user_id)
        # Said again the other way: replaced, never doubled.
        seen = await verification.verify(
            session, acme, application.id, terraform["key"], "fail", "Only read about it"
        )
        assert seen is not None and seen["status"] == "fail"
        rows = (await session.scalars(select(RequirementVerification))).all()
        assert [(row.status, row.reason) for row in rows] == [("fail", "Only read about it")]
        assert verification.knockouts(result, seen) == ["Terraform: Only read about it"]

        cleared = await verification.clear(session, acme, application.id, terraform["key"])
        assert cleared is not None and cleared["items"][0]["verification"] is None
        assert (await session.scalars(select(RequirementVerification))).all() == []
        stored = await session.get_one(ScreeningResult, result.id)
        assert stored.eligibility == result.eligibility  # the result itself never changes

    assert ai.llm.calls == calls
    assert await verified_count(app_db, acme, "screening.requirement_verified") == 2
    assert await verified_count(app_db, acme, "screening.requirement_cleared") == 1


async def test_a_verification_needs_a_known_item_a_status_and_a_reason(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    _, application = await setup(app_db, acme)
    async with app_db.tenant(acme.organization_id) as session:  # not screened yet
        with pytest.raises(NotFound, match="requirement-not-found"):
            await verification.verify(session, acme, application.id, "s-0", "pass", "Seen it")
    result = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert result is not None and result.eligibility is not None
    key = result.eligibility["items"][0]["key"]
    async with app_db.tenant(acme.organization_id) as session:
        with pytest.raises(Invalid, match="invalid-status"):
            await verification.verify(session, acme, application.id, key, "maybe", "Hmm")
        with pytest.raises(Invalid, match="reason-required"):
            await verification.verify(session, acme, application.id, key, "pass", "   ")
        with pytest.raises(NotFound, match="requirement-not-found"):
            await verification.clear(session, acme, application.id, "s-1234567890abcdef")
