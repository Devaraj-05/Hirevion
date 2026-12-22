"""The known hidden helpers reach every interview's policy, after the platform's own rules, and a
rule the platform switched off stays off (Q117)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.db.session import Database
from hirevion_core.models import Interview
from hirevion_core.proctoring.known_tools import known_tools
from hirevion_core.proctoring.policy import build_policy

pytestmark = pytest.mark.db


async def blocked_titles(app_db: Database, scene: Any) -> tuple[dict[str, Any], list[str]]:
    async with app_db.tenant(scene.organization_id) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        policy = await build_policy(session, interview)
    titles = [r["value"] for r in policy["app_rules"]["blocked"] if r["match"] == "window_title"]
    return policy, titles


async def test_the_policy_carries_the_known_tools_after_the_platforms_rules(
    make_organization: Any, make_completed_interview: Any, app_db: Database
) -> None:
    scene = await make_completed_interview(await make_organization("Tools"))
    policy, titles = await blocked_titles(app_db, scene)
    assert policy["known_tools_version"] == known_tools()["version"]
    # Seeded in the database and also in the list: there once.
    assert titles.count("Interview Coder") == 1
    assert titles.index("Interview Coder") < titles.index("Verve AI")
    pluely = next(r for r in policy["app_rules"]["blocked"] if r["value"] == "pluely")
    assert pluely["category"] == "ai_assistant" and pluely["with"]


async def test_a_rule_the_platform_switched_off_stays_off(
    make_organization: Any,
    make_completed_interview: Any,
    app_db: Database,
    admin_engine: AsyncEngine,
) -> None:
    scene = await make_completed_interview(await make_organization("Tools off"))
    where = "WHERE organization_id IS NULL AND value = 'Interview Coder'"
    async with admin_engine.begin() as conn:
        await conn.execute(text(f"UPDATE app_rules SET enabled = false {where}"))  # noqa: S608
    try:
        _, titles = await blocked_titles(app_db, scene)
    finally:
        async with admin_engine.begin() as conn:
            await conn.execute(text(f"UPDATE app_rules SET enabled = true {where}"))  # noqa: S608
    assert "Interview Coder" not in titles and "Verve AI" in titles
