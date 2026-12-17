"""What the screening consumer relies on (C8-41, ADR-0099): an AI failure loses nothing and the
retry screens; two consumers at once leave one result; the same event twice screens once."""

import asyncio
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from hirevion_core.access.actor import Actor
from hirevion_core.ai import AiServices, build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import AiUnavailable
from hirevion_core.candidates import profiles
from hirevion_core.db.session import Database
from hirevion_core.documents.resume import ResumeResult
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.jobs import jobs
from hirevion_core.jobs.jobs import JobChanges, SkillInput
from hirevion_core.models import Application, Document, ScreeningResult
from hirevion_core.screening.engine import screen_application
from hirevion_core.screening.runner import handle_screening_event

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]

RESUME = (
    "Asha Rao\nasha.rao@example.test | Pune\n\n"
    "Skills\nPython, PostgreSQL\n\n"
    "Experience\nBackend Engineer, Acme Payments (Jan 2020 - Dec 2024)\n"
    "- Built payment APIs in Python\nTech stack: Python, PostgreSQL\n"
)
POSITION = {
    "company": "Acme Payments",
    "title": "Backend Engineer",
    "start": "2020-01",
    "end": "2024-12",
    "quote": "Backend Engineer, Acme Payments (Jan 2020 - Dec 2024)",
    "responsibilities": [{"text": "Payment APIs", "quote": "Built payment APIs in Python"}],
    "technologies": ["Python", "PostgreSQL"],
    "technologies_quote": "Python, PostgreSQL",
}


@pytest.fixture
async def acme(make_organization: MakeOrganization, make_user) -> Actor:
    organization = await make_organization("Acme")
    user = await make_user(organization, roles=["recruiter"])
    return Actor(user, organization, frozenset(permissions_for(["recruiter"])))


@pytest.fixture
def ai(app_db: Database) -> AiServices:
    return build_ai(AiSettings(profile="mock"), app_db)


def mock_llm(ai: AiServices) -> MockLLM:
    assert isinstance(ai.llm, MockLLM)
    return ai.llm


async def setup(app_db: Database, acme: Actor) -> Application:
    """A job with a responsibility, so screening makes its evidence call, and one parsed
    resume applied to it."""
    async with app_db.tenant(acme.organization_id) as session:
        job = await jobs.create_job(
            session,
            acme,
            JobChanges(
                title="Backend Engineer",
                experience_min=Decimal(2),
                responsibilities=["Build payment APIs"],
                skills=[SkillInput("Python", mandatory=True), SkillInput("PostgreSQL")],
            ),
        )
        document = Document(
            organization_id=acme.organization_id,
            kind="resume",
            job_id=job.id,
            sha256="b" * 64,
            text=RESUME,
            status="parsed",
            created_by=acme.user_id,
        )
        session.add(document)
        await session.flush()
        profile: dict[str, Any] = {
            "name": {"value": "Asha Rao", "quote": "Asha Rao"},
            "email": {"value": "asha.rao@example.test", "quote": "asha.rao@example.test"},
            "skills": [
                {"name": "Python", "years": None, "quote": "Python"},
                {"name": "PostgreSQL", "years": None, "quote": "PostgreSQL"},
            ],
            "positions": [POSITION],
        }
        await profiles.build(
            session, document, ResumeResult(profile, 0, "fake"), flags={}, embedding=None
        )
        document.extraction = dict(profile)
        application = await session.scalar(select(Application))
        assert application is not None
        return application


async def results(app_db: Database, acme: Actor, application_id: UUID) -> int:
    async with app_db.tenant(acme.organization_id) as session:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(ScreeningResult)
                .where(ScreeningResult.application_id == application_id)
            )
            or 0
        )


async def test_an_ai_failure_keeps_the_parse_and_the_retry_screens(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    application = await setup(app_db, acme)
    mock_llm(ai).failures.append(AiUnavailable("the vendor is down"))

    with pytest.raises(AiUnavailable):  # the consumer tries again later
        await screen_application(app_db, ai, acme.organization_id, application.id)

    async with app_db.tenant(acme.organization_id) as session:
        document = await session.get_one(Document, application.document_id)
        assert document.status == "parsed"
        assert document.extraction is not None
        assert document.extraction["positions"][0]["company"] == "Acme Payments"
        current = await session.get_one(Application, application.id)
        assert current.stage == "parsed" and current.screening_result_id is None
    assert await results(app_db, acme, application.id) == 0

    result = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert result is not None and result.scoring_version == 2
    async with app_db.tenant(acme.organization_id) as session:
        current = await session.get_one(Application, application.id)
        assert current.screening_result_id == result.id


async def test_two_consumers_at_once_leave_one_result(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    application = await setup(app_db, acme)

    outcomes = await asyncio.gather(
        screen_application(app_db, ai, acme.organization_id, application.id),
        screen_application(app_db, ai, acme.organization_id, application.id),
        return_exceptions=True,
    )

    finished = [outcome for outcome in outcomes if isinstance(outcome, ScreeningResult)]
    lost = [outcome for outcome in outcomes if isinstance(outcome, BaseException)]
    assert finished, outcomes
    # The one that lost the race fails on the result's unique key; the consumer retries it.
    assert all(isinstance(error, IntegrityError) for error in lost), lost
    retried = await screen_application(app_db, ai, acme.organization_id, application.id)
    assert retried is not None
    assert {result.id for result in finished} == {retried.id}
    assert await results(app_db, acme, application.id) == 1


async def test_the_same_event_twice_screens_once(
    app_db: Database, acme: Actor, ai: AiServices
) -> None:
    application = await setup(app_db, acme)
    event = {"action": "screen", "application_id": str(application.id)}

    await handle_screening_event(app_db, ai, acme.organization_id, event)
    calls = mock_llm(ai).calls
    await handle_screening_event(app_db, ai, acme.organization_id, event)

    assert mock_llm(ai).calls == calls  # the second found the first's result
    assert await results(app_db, acme, application.id) == 1
    async with app_db.tenant(acme.organization_id) as session:
        current = await session.get_one(Application, application.id)
        assert current.rank == 1 and current.stage == "ranked"
