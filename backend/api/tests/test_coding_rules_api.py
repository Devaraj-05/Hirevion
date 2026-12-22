"""The organisation's rules for coding questions over HTTP (C9, Q9, Q11, Q77; ADR-0108): which
languages it allows, how much coding counts, and what templates, scheduling and the question
writer do with them."""

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.ai import build_ai
from hirevion_core.ai.mock import MockLLM
from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.types import ChatMessage
from hirevion_core.db.session import Database
from hirevion_core.models.coding import CODING_LANGUAGES

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
NOW = datetime.now(UTC).replace(microsecond=0)
DEFAULTS = "/api/v1/interview-defaults"
TEMPLATES = "/api/v1/interview-templates"
SKILLS = [{"name": "Python", "weight": 100}]


@pytest.fixture
async def acme(make_organization: MakeOrganization) -> UUID:
    return await make_organization("Acme")


@pytest.fixture
async def recruiter_id(acme: UUID, make_user) -> UUID:
    return UUID(str(await make_user(acme, roles=["recruiter"])))


@pytest.fixture
async def recruiter(signed_in, acme: UUID, recruiter_id: UUID) -> AsyncClient:
    return await signed_in(acme, recruiter_id)


@pytest.fixture
async def admin(signed_in, acme: UUID, make_user) -> AsyncClient:
    return await signed_in(acme, await make_user(acme, roles=["org_admin"]))


async def save(client: AsyncClient, **changes: Any) -> dict[str, Any]:
    response = await client.put(DEFAULTS, json=changes)
    assert response.status_code == 200, response.text
    return dict(response.json())


def coding(*languages: str, **extra: Any) -> dict[str, Any]:
    return {"enabled": True, "languages": list(languages), "minutes": 15, **extra}


async def template(client: AsyncClient, name: str, **fields: Any) -> dict[str, Any]:
    response = await client.post(TEMPLATES, json={"name": name, "skills": SKILLS, **fields})
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_an_admin_chooses_the_languages_and_the_rest_of_the_team_reads_them(
    admin: AsyncClient, recruiter: AsyncClient, acme: UUID, audit_count, admin_engine: AsyncEngine
) -> None:
    before = (await recruiter.get(DEFAULTS)).json()
    assert before["allowed_coding_languages"] == list(CODING_LANGUAGES)
    assert (before["coding"]["weight"], before["plan_approval"]) == (0, False)

    saved = await save(admin, allowed_coding_languages=["go", "java"], coding={"weight": 20})
    # In the console's order; the default language, no longer allowed, gives way to one that is.
    assert saved["allowed_coding_languages"] == ["java", "go"]
    assert saved["coding"] == {**before["coding"], "languages": ["java"], "weight": 20}
    assert (await recruiter.get(DEFAULTS)).json() == saved
    assert await audit_count(acme, "interview_defaults.changed") == 1
    async with admin_engine.connect() as conn:
        details = await conn.scalar(
            text(
                "SELECT details FROM audit_logs WHERE action = 'interview_defaults.changed' "
                "AND organization_id = :o"
            ),
            {"o": acme},
        )
    assert details["changed"]["allowed_coding_languages"]["to"] == ["java", "go"]

    refused = await recruiter.put(DEFAULTS, json={"allowed_coding_languages": ["python"]})
    assert refused.status_code == 403
    for wrong in ([], ["cobol"]):
        assert (
            await admin.put(DEFAULTS, json={"allowed_coding_languages": wrong})
        ).status_code == 422
    outside = await admin.put(DEFAULTS, json={"coding": {"languages": ["python"]}})
    assert outside.status_code == 422
    assert outside.json()["code"] == "coding-language-not-allowed"
    for weight in (-1, 51):
        assert (await admin.put(DEFAULTS, json={"coding": {"weight": weight}})).status_code == 422
    # Every language is no rule at all.
    every = await save(admin, allowed_coding_languages=list(CODING_LANGUAGES))
    assert every["allowed_coding_languages"] == list(CODING_LANGUAGES)


async def test_templates_follow_the_list_and_old_ones_work_until_edited(
    admin: AsyncClient,
    recruiter: AsyncClient,
    recruiter_id: UUID,
    acme: UUID,
    make_hiring: Any,
) -> None:
    old = await template(recruiter, "Before the rule", coding=coding("python", "sql"))
    await save(admin, allowed_coding_languages=["java", "csharp"])

    refused = await recruiter.post(
        TEMPLATES, json={"name": "New", "skills": SKILLS, "coding": coding("python", "java")}
    )
    body = refused.json()
    assert (refused.status_code, body["code"]) == (422, "coding-language-not-allowed")
    assert "Python" in body["title"] and "Java and C#" in body["title"]
    # One without a coding question isn't stopped by a language it doesn't use.
    plain = await template(recruiter, "No coding")
    assert plain["coding_languages"] == ["java"]

    url = f"{TEMPLATES}/{old['id']}"
    renamed = await recruiter.patch(url, json={"name": "Older"})
    assert renamed.status_code == 200 and renamed.json()["version"] == 1
    hiring = await make_hiring(acme, recruiter_id=recruiter_id, template_id=UUID(old["id"]))
    kept = await schedule(recruiter, hiring, old["id"])
    assert kept.json()["policy"]["coding"]["languages"] == ["python", "sql"]
    edited = await recruiter.patch(url, json={"question_count": 8})
    assert edited.status_code == 422 and edited.json()["code"] == "coding-language-not-allowed"
    fixed = await recruiter.patch(url, json={"question_count": 8, "coding": coding("java")})
    assert fixed.status_code == 200 and fixed.json()["coding_languages"] == ["java"]


async def schedule(client: AsyncClient, hiring: Any, template_id: Any, **extra: Any) -> Any:
    return await client.post(
        "/api/v1/interviews",
        json={
            "application_id": str(hiring.application_id),
            "template_id": str(template_id),
            "starts_at": (NOW + timedelta(days=2)).isoformat(),
            "expires_at": (NOW + timedelta(days=3)).isoformat(),
            **extra,
        },
    )


async def test_scheduling_refuses_a_language_outside_the_list(
    admin: AsyncClient,
    recruiter: AsyncClient,
    recruiter_id: UUID,
    acme: UUID,
    make_hiring: Any,
) -> None:
    await save(admin, allowed_coding_languages=["cpp"])
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    refused = await schedule(
        recruiter, hiring, hiring.template_id, coding=coding("cpp", "typescript")
    )
    assert refused.status_code == 422
    assert refused.json()["code"] == "coding-language-not-allowed"
    assert [error["pointer"] for error in refused.json()["errors"]] == ["#/coding"]
    off = await schedule(recruiter, hiring, hiring.template_id, coding={"enabled": False})
    assert off.status_code == 201, off.text
    other = await make_hiring(acme, recruiter_id=recruiter_id)
    made = await schedule(recruiter, other, other.template_id, coding=coding("cpp"))
    assert made.json()["policy"]["coding"]["languages"] == ["cpp"]


async def test_the_recruiters_weight_wins_then_the_templates_then_the_organisations(
    admin: AsyncClient,
    recruiter: AsyncClient,
    recruiter_id: UUID,
    acme: UUID,
    make_hiring: Any,
) -> None:
    async def weight(template_id: Any, **extra: Any) -> int:
        hiring = await make_hiring(acme, recruiter_id=recruiter_id)
        response = await schedule(recruiter, hiring, template_id, **extra)
        assert response.status_code == 201, response.text
        return int(response.json()["policy"]["coding"]["weight"])

    weighed = await template(recruiter, "Weighed", coding=coding("python", weight=30))
    silent = await template(recruiter, "Silent", coding=coding("python"))
    assert (weighed["coding_weight"], silent["coding_weight"]) == (30, None)
    assert await weight(silent["id"]) == 0  # nobody said: coding doesn't count
    await save(admin, coding={"weight": 15})
    assert await weight(silent["id"]) == 15  # a template that says nothing follows
    assert await weight(weighed["id"]) == 30
    assert await weight(weighed["id"], coding=coding("python", weight=50)) == 50
    assert await weight(weighed["id"], coding=coding("python")) == 30
    # Without a coding question nothing counts for it.
    assert await weight(weighed["id"], coding={"enabled": False}) == 0
    # A template can go back to following the organisation.
    back = await recruiter.patch(
        f"{TEMPLATES}/{weighed['id']}", json={"coding": {**coding("python"), "weight": None}}
    )
    assert back.json()["coding_weight"] is None and back.json()["version"] == 2
    hiring = await make_hiring(acme, recruiter_id=recruiter_id)
    too_much = await schedule(
        recruiter, hiring, hiring.template_id, coding=coding("python", weight=60)
    )
    assert too_much.status_code == 422


# The question writer (Q9)

MERGE = {
    "text": "Write merge(rows) that merges overlapping [start, end] pairs into the fewest pairs.",
    "skill_name": "Algorithms",
    "difficulty": "medium",
    "type": "coding",
    "kind": "function",
    "signature": {
        "function": "merge",
        "parameters": [{"name": "rows", "type": "list<list<int>>"}],
        "returns": "list<list<int>>",
    },
}
COUNT = {
    "text": "Write one query that counts each customer's orders in the last month.",
    "skill_name": "PostgreSQL",
    "difficulty": "easy",
    "type": "coding",
    "kind": "query",
    "tables": [{"name": "orders", "fields": [{"name": "customer_id", "type": "int"}]}],
}


async def test_drafts_come_with_starter_code_in_the_languages_that_suit_them(
    api: FastAPI, app_db: Database, admin: AsyncClient, recruiter: AsyncClient
) -> None:
    ai = build_ai(AiSettings(profile="mock"), app_db)
    assert isinstance(ai.llm, MockLLM)
    sent: list[str] = []

    def script(messages: Sequence[ChatMessage]) -> Any:
        sent.append(messages[-1]["content"])
        return {
            "questions": [
                MERGE,
                COUNT,
                {**MERGE, "text": "Write age(name) that prints how old you are and your religion."},
            ]
        }

    ai.llm.scripted["questions.generate"] = script
    api.state.ai = ai
    await save(admin, allowed_coding_languages=["java", "csharp", "go", "sql"])
    ask = {"skills": ["Algorithms", "PostgreSQL"], "count": 3}
    made = await recruiter.post("/api/v1/questions/generate", json=ask)
    assert made.status_code == 200, made.text
    assert "<languages>\nsql, java, csharp, go\n</languages>" in sent[0]
    merge, count = made.json()["drafts"]
    assert made.json()["skipped"] == 1  # it asks who the candidate is
    assert merge["coding"]["languages"] == ["java", "csharp", "go"]
    code = merge["coding"]["starter_code"]
    assert set(code) == {"java", "csharp", "go"} and "Merge(" in code["csharp"]
    assert count["coding"]["languages"] == ["sql"]
    assert "orders" in count["coding"]["starter_code"]["sql"]

    # Asked for Go alone, the query can't be answered in it, so it isn't kept.
    drafts = (await recruiter.get("/api/v1/questions", params={"status": "draft"})).json()["items"]
    for draft in drafts:
        await recruiter.post(f"/api/v1/questions/{draft['id']}/archive")
    one = await recruiter.post("/api/v1/questions/generate", json={**ask, "languages": ["go"]})
    [kept] = one.json()["drafts"]
    assert kept["coding"]["languages"] == ["go"] and one.json()["skipped"] == 2
    refused = await recruiter.post("/api/v1/questions/generate", json={**ask, "languages": ["cpp"]})
    assert refused.status_code == 422
    assert refused.json()["code"] == "coding-language-not-allowed"
