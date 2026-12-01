"""The proctoring policy editor and the app catalogue (D5-2 SP-22; PRD §61, §64; ADR-0057):
overrides are checked and audited, sit under each interview's own, and decide the accommodations
offered; organisations manage their own app rules, never by name alone; only the platform writes
the catalogue and the rules everyone inherits."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Invalid, Refused
from hirevion_core.db.session import Database
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.interview_session import preparation
from hirevion_core.interviews.lifecycle import By
from hirevion_core.models import AppRule, AuditLog, Interview
from hirevion_core.proctoring import admin
from hirevion_core.proctoring.policy import build_policy

pytestmark = pytest.mark.db


def actor(org: UUID, user: UUID | None = None) -> Actor:
    return Actor(user_id=user or org, organization_id=org, permissions=frozenset())


@pytest.fixture
async def scene(make_organization, make_completed_interview) -> Any:
    return await make_completed_interview(await make_organization("Policy"))


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"tiers": {"NOT_AN_EVENT": {"warn_after_ms": 1}}}, "unknown-event"),
        (
            {"tiers": {"FACE_ABSENT": {"warn_after_ms": 9000, "critical_after_ms": 5000}}},
            "tier-order",
        ),
        (
            {"tiers": {"FACE_ABSENT": {"warn_after_ms": 1}}, "fixed": {"FACE_ABSENT": "INFO"}},
            "tier-and-fixed",
        ),
        ({"fixed": {"PHONE_DETECTED": "SEVERE"}}, "severity"),
        ({"escalation": {"repeat_count": 1, "window_seconds": 600}}, "out-of-range"),
        ({"surprise": {}}, "unknown-setting"),
    ],
)
def test_overrides_outside_the_rules_are_refused(overrides: dict[str, Any], code: str) -> None:
    with pytest.raises(Invalid) as refused:
        admin.validate_overrides(overrides)
    assert refused.value.code == code


async def test_the_organisations_overrides_sit_under_the_interviews_own_and_are_audited(
    scene: Any, app_db: Database, admin_engine: AsyncEngine
) -> None:
    org = scene.organization_id
    async with app_db.tenant(org) as session:
        await admin.set_settings(
            session,
            actor(org, scene.hiring.recruiter_id),
            overrides={
                "tiers": {"FACE_ABSENT": {"warn_after_ms": 8000, "critical_after_ms": 40000}},
                "fixed": {"VM_DETECTED": "WARNING"},
            },
            accommodations=["extended_time", "breaks"],
        )
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        policy = await build_policy(session, interview)
    assert policy["tiers"]["FACE_ABSENT"] == {"warn_after_ms": 8000, "critical_after_ms": 40000}
    assert policy["fixed"]["VM_DETECTED"] == "WARNING"
    # The interview's own override wins over the organisation's.
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        interview.policy = {
            **interview.policy,
            "proctoring": {
                "tiers": {"FACE_ABSENT": {"warn_after_ms": 3000, "critical_after_ms": None}}
            },
        }
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        policy = await build_policy(session, interview)
    assert policy["tiers"]["FACE_ABSENT"] == {"warn_after_ms": 3000, "critical_after_ms": None}
    async with app_db.tenant(org) as session:
        entries = (
            await session.scalars(
                select(AuditLog).where(AuditLog.action == "proctoring.policy_changed")
            )
        ).all()
    assert len(entries) == 1
    assert entries[0].details["after"]["accommodations_offered"] == ["extended_time", "breaks"]


async def test_an_accommodation_the_organisation_doesnt_offer_is_refused(
    scene: Any, app_db: Database, admin_engine: AsyncEngine
) -> None:
    org = scene.organization_id
    async with app_db.tenant(org) as session:
        await admin.set_settings(
            session, actor(org), overrides={}, accommodations=["extended_time"]
        )
    from sqlalchemy import text

    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET status = 'invited' WHERE id = :id"),
            {"id": scene.interview_id},
        )
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        with pytest.raises(Invalid) as refused:
            await preparation.request_accommodation(
                session, interview, ["relaxed_gaze"], None, By("candidate", "c")
            )
    assert refused.value.code == "accommodation-not-offered"


async def test_an_organisation_manages_its_own_rules_never_by_name_alone(
    scene: Any, app_db: Database
) -> None:
    org = scene.organization_id
    who = actor(org)
    async with app_db.tenant(org) as session:
        with pytest.raises(Invalid) as refused:
            await admin.create_rule(
                session,
                who,
                action="block",
                match="name",
                value="cheat.exe",
                label="Cheat",
                category="ai_assistant",
            )
        assert refused.value.code == "name-alone"
        rule = await admin.create_rule(
            session,
            who,
            action="block",
            match="publisher",
            value="Overlay Labs Ltd",
            label="Overlay",
            category="ai_assistant",
        )
        await admin.update_rule(session, who, rule.id, enabled=False)
    async with app_db.tenant(org) as session:
        mine = [r for r in await admin.list_rules(session) if r.organization_id == org]
        assert [(r.value, r.enabled) for r in mine] == [("Overlay Labs Ltd", False)]
        platform_rule = next(
            r for r in await admin.list_rules(session) if r.organization_id is None
        )
        with pytest.raises(Refused):
            await admin.update_rule(session, who, platform_rule.id, enabled=False)
        await admin.delete_rule(session, who, rule.id)
    async with app_db.tenant(org) as session:
        assert all(r.organization_id is None for r in await admin.list_rules(session))


async def test_only_the_platform_writes_the_catalogue_and_its_rules_reach_everyone(
    scene: Any, app_db: Database
) -> None:
    org = scene.organization_id
    async with app_db.tenant(org) as session:
        with pytest.raises(Refused):
            await admin.save_category(
                session,
                actor(org),
                key="note_takers",
                name="Note takers",
                description="",
                severity="WARNING",
            )
    platform = actor(PLATFORM_ORGANIZATION_ID)
    async with app_db.tenant(PLATFORM_ORGANIZATION_ID) as session:
        await admin.save_category(
            session,
            platform,
            key="note_takers",
            name="Note takers",
            description="Apps that transcribe calls",
            severity="WARNING",
        )
        rule = await admin.create_rule(
            session,
            platform,
            action="block",
            match="publisher",
            value="Notes Inc",
            label="Notes",
            category="note_takers",
            platform=True,
        )
    async with app_db.tenant(org) as session:
        keys = [c.key for c in await admin.list_categories(session)]
        assert "note_takers" in keys
        seen = await session.get(AppRule, rule.id)
        assert seen is not None and seen.organization_id is None


# Review findings, 2026-12-01.


@pytest.mark.parametrize(
    "overrides",
    [{"tiers": ["FACE_ABSENT"]}, {"escalation": [1]}, {"fixed": {"FACE_ABSENT": ["x"]}}],
)
def test_badly_shaped_overrides_are_refused_not_a_server_error(overrides: dict[str, Any]) -> None:
    with pytest.raises(Invalid):
        admin.validate_overrides(overrides)


async def test_a_name_rule_needs_an_identifying_second_condition(
    scene: Any, app_db: Database
) -> None:
    org = scene.organization_id
    async with app_db.tenant(org) as session:
        for conditions in (
            [{"match": "name", "value": "chrome.exe"}],
            [{"match": "window_title", "value": "Chat"}],
            [{"match": "publisher", "value": "   "}],
        ):
            with pytest.raises(Invalid):
                await admin.create_rule(
                    session,
                    actor(org),
                    action="block",
                    match="name",
                    value="chrome.exe",
                    label="x",
                    category="ai_assistant",
                    conditions=conditions,
                )


async def test_an_organisations_weights_never_undo_a_candidates_accommodation(
    scene: Any, app_db: Database
) -> None:
    org = scene.organization_id
    async with app_db.tenant(org) as session:
        await admin.set_settings(
            session,
            actor(org),
            overrides={
                "tiers": {
                    "GAZE_DEVIATION": {"warn_after_ms": 8000, "critical_after_ms": None},
                    "FACE_ABSENT": {"warn_after_ms": 8000, "critical_after_ms": 40000},
                }
            },
            accommodations=["relaxed_gaze"],
        )
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, scene.interview_id)
        interview.policy = {
            **interview.policy,
            "accommodations": ["relaxed_gaze"],
            "proctoring": {"fixed": {"FACE_ABSENT": "INFO"}},
        }
    async with app_db.tenant(org) as session:
        policy = await build_policy(session, await session.get_one(Interview, scene.interview_id))
    assert "GAZE_DEVIATION" not in policy["tiers"] and policy["fixed"]["GAZE_DEVIATION"] == "INFO"
    # The interview's fixed severity wins whole over the organisation's tiers for that event.
    assert "FACE_ABSENT" not in policy["tiers"] and policy["fixed"]["FACE_ABSENT"] == "INFO"


async def test_a_category_key_is_plain_lower_case(app_db: Database) -> None:
    async with app_db.tenant(PLATFORM_ORGANIZATION_ID) as session:
        with pytest.raises(Invalid):
            await admin.save_category(
                session,
                actor(PLATFORM_ORGANIZATION_ID),
                key="café_²",
                name="Cafe",
                description="",
                severity="WARNING",
            )
