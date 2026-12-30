"""An interview held in Hindi over HTTP (ADR-0161; product audit Q59): the template's default,
the choice when scheduling, a change before the start by a recruiter or by the candidate where
that is allowed, what the invitation says, and the questions in the language."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_api.app import create_app
from hirevion_api.settings import ApiSettings
from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import AiSettings
from hirevion_core.db.session import Database
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interview_languages import PACKS
from hirevion_core.interview_session.media import FakeMedia
from hirevion_core.interviews.plan import handle_plan_event
from hirevion_core.mail.sealing import opened_context
from hirevion_core.mail.settings import load_mail_settings
from hirevion_core.models import Interview, InterviewQuestionPlan
from hirevion_interview_simulator.client import DesktopClient
from hirevion_interview_simulator.seed import Seeded, seed_interview

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
NOW = datetime.now(UTC).replace(microsecond=0)
BASE = "http://api.hirevion.localhost"
ORIGIN = "https://app.hirevion.localhost"
PASSWORD = "a long simulated passphrase"  # noqa: S105 (a test password)
IDENTITY = IdentitySettings(hibp_enabled=False, web_origin=ORIGIN)
HINDI = PACKS["hi"]


def window() -> dict[str, str]:
    return {
        "starts_at": (NOW + timedelta(days=2)).isoformat(),
        "expires_at": (NOW + timedelta(days=3)).isoformat(),
    }


@pytest.fixture
async def acme(make_organization: MakeOrganization) -> UUID:
    return await make_organization("Acme")


@pytest.fixture
async def recruiter_id(acme: UUID, make_user: Any) -> UUID:
    return UUID(str(await make_user(acme, roles=["recruiter"])))


@pytest.fixture
async def recruiter(signed_in: Any, acme: UUID, recruiter_id: UUID) -> AsyncClient:
    client: AsyncClient = await signed_in(acme, recruiter_id)
    return client


async def schedule(client: AsyncClient, hiring: Any, **extra: Any) -> dict[str, Any]:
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


async def template_in(client: AsyncClient, **settings: Any) -> dict[str, Any]:
    response = await client.post(
        "/api/v1/interview-templates",
        json={"name": "Backend", "skills": [{"name": "Python", "weight": 100}], **settings},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_the_language_is_chosen_when_scheduling_and_told_to_the_candidate(
    recruiter: AsyncClient,
    acme: UUID,
    recruiter_id: UUID,
    make_hiring: Any,
    app_db: Database,
    admin_engine: AsyncEngine,
) -> None:
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    body = await schedule(recruiter, hiring, language="hi", language_choice=True)
    assert body["language"] == "hi" and body["language_choice"] is True
    assert body["events"][0]["details"]["language"] == "hi"
    [invitation] = body["invitations"]
    said = invitation["contents"]["language"]
    assert said["name"] == "Hindi" and said["choice"] is True
    assert HINDI.written_in(said["note"])
    assert invitation["locale"] == "en-IN"  # the email itself is in a language emails exist in
    async with app_db.tenant(acme) as session:
        interview = await session.get_one(Interview, UUID(body["id"]))
        assert interview.locale == "hi-IN" and interview.policy["language_choice"] is True
    async with admin_engine.connect() as conn:
        [mail] = (
            await conn.scalars(
                text(
                    "SELECT payload FROM outbox_events WHERE topic = 'mail' "
                    "AND payload->>'template' = 'interview_invitation' AND payload->>'to' = :to"
                ),
                {"to": body["candidate_email"]},
            )
        ).all()
    context = opened_context(load_mail_settings(), mail)
    assert context["language"] == "Hindi" and HINDI.written_in(context["language_note"])


async def test_the_template_decides_when_scheduling_says_nothing(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring: Any
) -> None:
    plain = await template_in(recruiter)
    assert plain["language"] == "en" and plain["language_choice"] is False
    made = await template_in(recruiter, name="Hindi backend", language="hi", language_choice=True)
    assert made["current"]["language"] == "hi" and made["language_choice"] is True
    unknown = await recruiter.post(
        "/api/v1/interview-templates",
        json={"name": "X", "skills": [{"name": "Python", "weight": 100}], "language": "fr"},
    )
    assert unknown.status_code == 422
    hiring = await make_hiring(acme, recruiter_id=recruiter_id, template_id=UUID(made["id"]))
    body = await schedule(recruiter, hiring)
    assert body["language"] == "hi" and body["language_choice"] is True


async def test_a_recruiter_changes_it_before_the_start_only(
    recruiter: AsyncClient,
    acme: UUID,
    recruiter_id: UUID,
    make_hiring: Any,
    admin_engine: AsyncEngine,
    audit_count: Any,
    make_organization: MakeOrganization,
    make_user: Any,
    signed_in: Any,
) -> None:
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    body = await schedule(recruiter, hiring)
    assert body["language"] == "en" and body["language_choice"] is False
    path = f"/api/v1/interviews/{body['id']}/language"
    changed = await recruiter.put(path, json={"language": "hi"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["language"] == "hi"
    assert changed.json()["events"][-1]["action"] == "language_changed"
    assert changed.json()["events"][-1]["details"] == {"from": "en", "to": "hi"}
    assert await audit_count(acme, "interview.language_changed") == 1
    # The same again changes nothing and says nothing.
    assert (await recruiter.put(path, json={"language": "hi"})).status_code == 200
    assert await audit_count(acme, "interview.language_changed") == 1
    assert (await recruiter.put(path, json={"language": "fr"})).status_code == 422
    # Another organisation's recruiter can't even see it.
    other = await make_organization("Globex")
    stranger = await signed_in(other, await make_user(other, roles=["recruiter"]))
    assert (await stranger.put(path, json={"language": "en"})).status_code == 404
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET status = 'in_progress' WHERE id = :id"),
            {"id": UUID(body["id"])},
        )
    late = await recruiter.put(path, json={"language": "en"})
    assert late.status_code == 409 and late.json()["code"] == "interview-started"


# The candidate's side


@pytest.fixture
def api(app_db: Database, valkey: Redis) -> FastAPI:
    return create_app(
        ApiSettings(allowed_origins=ORIGIN, run_workers=False, ip_rate_limit=100_000),
        db=app_db,
        redis=valkey,
        identity=IDENTITY,
        ai=build_ai(AiSettings(profile="mock"), app_db),
        media=FakeMedia(),
    )


async def invited(
    api: FastAPI,
    client_for: Callable[[FastAPI], AsyncClient],
    admin_engine: AsyncEngine,
    app_db: Database,
    make_organization: MakeOrganization,
    make_user: Any,
    *,
    choice: bool,
) -> tuple[DesktopClient, Seeded]:
    org = await make_organization("Initech")
    user = await make_user(org, roles=["recruiter"])
    seed = await seed_interview(
        admin_engine, app_db, org, user, password=PASSWORD, settings=IDENTITY, duration_minutes=30
    )
    if choice:
        async with admin_engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE interviews SET policy = policy || '{\"language_choice\": true}' "
                    "WHERE id = :id"
                ),
                {"id": seed.interview_id},
            )
    desktop = DesktopClient(client_for(api), base_url=BASE)
    await desktop.login(seed.email, PASSWORD)
    await desktop.session_token(str(seed.interview_id))
    return desktop, seed


async def test_the_candidate_asks_for_hindi_where_the_recruiter_allows_it(
    api: FastAPI,
    client_for: Any,
    admin_engine: AsyncEngine,
    app_db: Database,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    desktop, seed = await invited(
        api, client_for, admin_engine, app_db, make_organization, make_user, choice=True
    )
    interview = str(seed.interview_id)
    before = await desktop.briefing(interview)
    assert before["language"]["code"] == "en"
    assert [one["code"] for one in before["language_choices"]] == ["en", "hi"]
    answer = await desktop.interview("PUT", interview, "briefing/language", {"language": "hi"})
    assert answer.status_code == 200, answer.text
    after = answer.json()
    assert after["language"] == {"code": "hi", "name": "Hindi", "own_name": "हिंदी"}
    assert all(HINDI.written_in(line) for line in after["instructions"])
    assert all(HINDI.written_in(item["text"]) for item in after["notice"]["items"])
    assert all(HINDI.written_in(group["text"]) for group in after["notice"]["groups"])
    assert after["notice"]["version"] == before["notice"]["version"]
    # What they agree to is kept with the language they read it in.
    consent = await desktop.consent(interview, after["notice"])
    assert consent["complete"]
    async with app_db.tenant(seed.organization_id) as session:
        kept = await session.scalar(
            text("SELECT locale FROM consents WHERE interview_id = :id LIMIT 1"),
            {"id": seed.interview_id},
        )
        who = await session.scalar(
            text(
                "SELECT actor_type FROM interview_events WHERE interview_id = :id "
                "AND action = 'language_changed'"
            ),
            {"id": seed.interview_id},
        )
    assert kept == "hi-IN" and who == "candidate"


async def test_the_candidate_cannot_change_what_the_recruiter_fixed(
    api: FastAPI,
    client_for: Any,
    admin_engine: AsyncEngine,
    app_db: Database,
    make_organization: MakeOrganization,
    make_user: Any,
) -> None:
    desktop, seed = await invited(
        api, client_for, admin_engine, app_db, make_organization, make_user, choice=False
    )
    interview = str(seed.interview_id)
    assert (await desktop.briefing(interview))["language_choices"] == []
    refused = await desktop.interview("PUT", interview, "briefing/language", {"language": "hi"})
    assert refused.status_code == 409 and refused.json()["code"] == "language-fixed"
    assert (await desktop.briefing(interview))["language"]["code"] == "en"


# The questions


async def plan_of(app_db: Database, organization: UUID, interview: UUID) -> InterviewQuestionPlan:
    async with app_db.tenant(organization) as session:
        plan = await session.scalar(
            select(InterviewQuestionPlan).where(InterviewQuestionPlan.interview_id == interview)
        )
    assert plan is not None and plan.status == "ready"
    return plan


async def test_the_questions_are_prepared_in_the_language_and_follow_a_change(
    recruiter: AsyncClient, acme: UUID, recruiter_id: UUID, make_hiring: Any, app_db: Database
) -> None:
    ai = build_ai(AiSettings(profile="mock"), app_db)
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    body = await schedule(recruiter, hiring, language="hi")
    interview = UUID(body["id"])
    event = {"interview_id": body["id"], "action": "plan"}
    await handle_plan_event(app_db, ai, acme, event)
    plan = await plan_of(app_db, acme, interview)
    assert plan.items and all(HINDI.written_in(entry["text"]) for entry in plan.items)
    # The levels asked for are the same whatever the language.
    levels = [entry["difficulty"] for entry in plan.items]
    keys = [entry["key"] for entry in plan.items]
    version = plan.version

    await recruiter.put(f"/api/v1/interviews/{interview}/language", json={"language": "en"})
    await handle_plan_event(app_db, ai, acme, {**event, "action": "translate"})
    english = await plan_of(app_db, acme, interview)
    assert all(PACKS["en"].written_in(entry["text"]) for entry in english.items)
    assert [entry["key"] for entry in english.items] == keys
    assert [entry["difficulty"] for entry in english.items] == levels
    assert english.version == version  # the same questions: an approval stands
    originals = [entry["source_ref"]["original_text"] for entry in english.items]
    assert all(HINDI.written_in(text) for text in originals)

    # Back again: the questions as they were first written, never a translation of one.
    await recruiter.put(f"/api/v1/interviews/{interview}/language", json={"language": "hi"})
    await handle_plan_event(app_db, ai, acme, {**event, "action": "translate"})
    again = await plan_of(app_db, acme, interview)
    assert [entry["text"] for entry in again.items] == [entry["text"] for entry in plan.items]
