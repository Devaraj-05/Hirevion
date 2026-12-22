"""Migration 0046: the coding languages, a reviewed question plan, why an interview ended, the
questions a candidate asked, blind scoring by people, a held-back overall score and the
organisation's coding settings. Its downgrade and backfill run here too, in a transaction that is
rolled back."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from alembic import command
from sqlalchemy import Connection, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from hirevion_core.db.migrate import alembic_config
from hirevion_core.db.session import Database
from hirevion_core.ids import uuid7
from hirevion_core.models import (
    CandidateQuestion,
    CodingSubmission,
    Evaluation,
    HumanScoreSheet,
    Interview,
    InterviewQuestionPlan,
    OrganizationSettings,
)
from hirevion_core.models.coding import CODING_LANGUAGES
from hirevion_core.models.evaluation import WITHHELD_REASONS
from hirevion_core.models.interview import ENDED_REASONS
from hirevion_core.models.interview_session import PlanEdit

from .test_coding_schema import coding_question, submission
from .test_interviews_schema import insert_interview

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


# Coding languages


async def test_code_is_kept_in_every_language(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    org = await make_organization("Acme")
    interview, question = await coding_question(app_db, admin_engine, make_hiring, org)
    async with app_db.tenant(org) as session:
        session.add_all(
            submission(org, interview, question, language=language) for language in CODING_LANGUAGES
        )
    async with app_db.tenant(org) as session:
        kept = (await session.scalars(select(CodingSubmission.language))).all()
    assert set(kept) == set(CODING_LANGUAGES)


# Why an interview ended


async def test_an_interview_keeps_why_it_ended(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    org = await make_organization("Acme")
    interview = await insert_interview(admin_engine, await make_hiring(org), status="completed")
    async with app_db.tenant(org) as session:
        row = await session.get_one(Interview, interview)
        assert row.ended_reason is None
        for reason in ENDED_REASONS:
            row.ended_reason = reason
            await session.flush()
    with pytest.raises(IntegrityError, match="ck_interviews_ended_reason"):
        async with app_db.tenant(org) as session:
            (await session.get_one(Interview, interview)).ended_reason = "bored"


# The question plan's review


def edited(by: UUID) -> PlanEdit:
    before = {"key": "plan:1", "text": "How do you index a table?"}
    after = {"key": "plan:1", "text": "How do you choose an index?"}
    return PlanEdit(
        key="plan:1",
        action="edited",
        by=str(by),
        at=NOW.isoformat(),
        before=before,
        after=after,
    )


async def test_a_plan_keeps_its_approval_and_its_edits(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    org = await make_organization("Acme")
    hiring = await make_hiring(org)
    interview = await insert_interview(admin_engine, hiring)
    async with app_db.tenant(org) as session:
        session.add(
            InterviewQuestionPlan(
                organization_id=org, interview_id=interview, status="ready", version=1
            )
        )
    async with app_db.tenant(org) as session:
        plan = await session.get_one(InterviewQuestionPlan, interview)
        assert (plan.edits, plan.approved_by, plan.approved_at) == ([], None, None)
        plan.edits = [*plan.edits, edited(hiring.recruiter_id)]
        plan.version = 2
        plan.approved_by, plan.approved_at = hiring.recruiter_id, NOW
        plan.approved_version = plan.version
    async with app_db.tenant(org) as session:
        plan = await session.get_one(InterviewQuestionPlan, interview)
        assert plan.edits[0]["action"] == "edited"
        assert plan.edits[0]["by"] == str(hiring.recruiter_id)
        assert (plan.approved_version, plan.version) == (2, 2)
    with pytest.raises(IntegrityError, match="ck_interview_question_plans_approval"):
        async with app_db.tenant(org) as session:
            (await session.get_one(InterviewQuestionPlan, interview)).approved_by = None


async def test_a_plan_is_approved_only_by_someone_in_the_organisation(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring: Any,
    make_user: Any,
) -> None:
    org = await make_organization("Acme")
    outsider = await make_user(await make_organization("Globex"))
    interview = await insert_interview(admin_engine, await make_hiring(org))
    with pytest.raises(IntegrityError, match="approved_by_users"):
        async with app_db.tenant(org) as session:
            session.add(
                InterviewQuestionPlan(
                    organization_id=org,
                    interview_id=interview,
                    approved_by=outsider,
                    approved_at=NOW,
                    approved_version=1,
                )
            )


# What the candidate asked


def asked(org: UUID, interview: UUID, **changes: Any) -> CandidateQuestion:
    fields: dict[str, Any] = {
        "organization_id": org,
        "interview_id": interview,
        "text": "How many days a week are in the office?",
        "asked_at": NOW,
    }
    return CandidateQuestion(**{**fields, **changes})


async def test_a_candidates_questions_are_tenant_scoped_and_wait_for_an_answer(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    acme, globex = await make_organization("Acme"), await make_organization("Globex")
    recruiters = {}
    for org in (acme, globex):
        hiring = await make_hiring(org)
        recruiters[org] = hiring.recruiter_id
        interview = await insert_interview(admin_engine, hiring, status="completed")
        async with app_db.tenant(org) as session:
            session.add(asked(org, interview))
    async with app_db.tenant(acme) as session:
        (row,) = (await session.scalars(select(CandidateQuestion))).all()
        assert (row.organization_id, row.status, row.answer) == (acme, "open", None)
        row.status, row.answer = "answered", "Three days a week."
        row.handled_by, row.handled_at = recruiters[acme], NOW
    with pytest.raises(DBAPIError, match="permission denied"):
        async with app_db.tenant(acme) as session:
            await session.execute(text("DELETE FROM candidate_questions"))


@pytest.mark.parametrize(
    "changes",
    [
        {"text": "   "},
        {"status": "lost"},
        {"status": "closed"},  # handled, but nobody named
        {"status": "open", "handled": True},
        {"status": "answered", "handled": True},  # answered, but with nothing
        {"status": "answered", "handled": True, "answer": " "},
    ],
)
async def test_a_candidates_question_is_open_or_handled_by_someone(
    changes: dict[str, Any],
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    org = await make_organization("Acme")
    hiring = await make_hiring(org)
    interview = await insert_interview(admin_engine, hiring, status="completed")
    values = {k: v for k, v in changes.items() if k != "handled"}
    if changes.get("handled"):
        values |= {"handled_by": hiring.recruiter_id, "handled_at": NOW}
    with pytest.raises(IntegrityError, match="ck_candidate_questions"):
        async with app_db.tenant(org) as session:
            session.add(asked(org, interview, **values))


# Blind scoring by people


async def test_two_people_score_one_interview_on_their_own_sheets(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring: Any,
    make_user: Any,
) -> None:
    org, other = await make_organization("Acme"), await make_organization("Globex")
    hiring = await make_hiring(org)
    second = await make_user(org, roles=["interviewer"])
    interview = await insert_interview(admin_engine, hiring, status="evaluated")

    def sheet(reviewer: UUID) -> HumanScoreSheet:
        return HumanScoreSheet(
            organization_id=org,
            interview_id=interview,
            reviewer_id=reviewer,
            requested_by=hiring.recruiter_id,
        )

    async with app_db.tenant(org) as session:
        session.add_all([sheet(hiring.recruiter_id), sheet(second)])
    async with app_db.tenant(org) as session:
        rows = (await session.scalars(select(HumanScoreSheet))).all()
        assert {row.reviewer_id for row in rows} == {hiring.recruiter_id, second}
        assert all(row.submitted_at is None for row in rows)
        rows[0].submitted_at = NOW
    async with app_db.tenant(other) as session:
        assert (await session.scalars(select(HumanScoreSheet))).all() == []
    with pytest.raises(IntegrityError, match="uq_human_score_sheets"):
        async with app_db.tenant(org) as session:
            session.add(sheet(second))


# A held-back overall score


def evaluation(org: UUID, interview: UUID, **changes: Any) -> Evaluation:
    fields: dict[str, Any] = {
        "organization_id": org,
        "interview_id": interview,
        "sequence": 1,
        "status": "ready",
        "prompt_version": "p",
        "rubric_version": "r",
        "evaluation_version": "e",
    }
    return Evaluation(**{**fields, **changes})


async def test_a_held_back_overall_has_a_reason_and_no_number(
    app_db: Database,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring: Any,
) -> None:
    org = await make_organization("Acme")
    interview = await insert_interview(admin_engine, await make_hiring(org), status="evaluated")
    async with app_db.tenant(org) as session:
        row = evaluation(org, interview, withheld_reason=WITHHELD_REASONS[0])
        session.add(row)
        for reason in WITHHELD_REASONS:
            row.withheld_reason = reason
            await session.flush()
    # A number beside the reason would put the interview back into every list and average.
    with pytest.raises(IntegrityError, match="ck_evaluations_withheld"):
        async with app_db.tenant(org) as session:
            (await session.scalars(select(Evaluation))).one().overall_score = Decimal(8)
    with pytest.raises(IntegrityError, match="ck_evaluations_withheld_reason"):
        async with app_db.tenant(org) as session:
            (await session.scalars(select(Evaluation))).one().withheld_reason = "a feeling"


# The organisation's coding settings


async def test_the_organisation_keeps_its_coding_settings(
    app_db: Database, make_organization: MakeOrganization
) -> None:
    org = await make_organization("Acme")
    async with app_db.tenant(org) as session:
        session.add(OrganizationSettings(organization_id=org))
    async with app_db.tenant(org) as session:
        row = await session.get_one(OrganizationSettings, org)
        assert row.coding == {}
        row.coding = {"languages": ["java", "csharp"]}
    async with app_db.tenant(org) as session:
        assert (await session.get_one(OrganizationSettings, org)).coding["languages"] == [
            "java",
            "csharp",
        ]


# The migration itself


def _run(connection: Connection, direction: str) -> None:
    config = alembic_config()
    config.attributes["connection"] = connection
    if direction == "down":
        command.downgrade(config, "0045")
    else:
        command.upgrade(config, "head")


async def _state(conn: AsyncConnection, org: UUID, interview: UUID, reason: str | None) -> None:
    await conn.execute(
        text(
            "INSERT INTO interview_sessions (interview_id, organization_id, room, state, "
            "started_at, deadline_at) VALUES (:id, :org, :room, CAST(:state AS jsonb), :now, :now)"
        ),
        {
            "id": interview,
            "org": org,
            "room": f"iv-{interview}",
            "state": json.dumps({"ended_reason": reason}),
            "now": NOW,
        },
    )


async def test_the_migration_goes_down_and_up_and_fills_in_why_interviews_ended(
    admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring: Any
) -> None:
    org = await make_organization("Acme")
    cases = {
        # (status, what the engine stored) -> what the column says
        ("evaluated", "candidate_ended"): "candidate_ended",
        ("completed", "left_early"): "left_early",
        ("completed", "something old"): None,
        ("completed", None): None,
        ("abandoned", "abandoned"): "abandoned",
        ("in_progress", None): None,
    }
    expected: dict[UUID, str | None] = {}
    for (status, _), reason in cases.items():
        hiring = await make_hiring(org, candidate_email=f"{uuid7().hex}@example.test")
        expected[await insert_interview(admin_engine, hiring, status=status)] = reason
    async with admin_engine.connect() as conn:
        outer = await conn.begin()
        try:
            for interview, (_, stored) in zip(expected, cases, strict=True):
                await _state(conn, org, interview, stored)
            # A submission in a language the older schema doesn't know must survive the way down.
            coding = next(iter(expected))
            question = uuid7()
            await conn.execute(
                text(
                    "INSERT INTO interview_questions (id, organization_id, interview_id, position, "
                    "kind, stage, text, source, asked_at) VALUES (:id, :org, :iv, 1, 'coding', "
                    "'coding', 'Write it', 'generated', :now)"
                ),
                {"id": question, "org": org, "iv": coding, "now": NOW},
            )
            await conn.execute(
                text(
                    "INSERT INTO coding_submissions (id, organization_id, interview_id, "
                    "question_id, language, code, size, sha256, source) VALUES (:id, :org, :iv, "
                    ":q, 'go', 'package main', 12, :sha, 'submitted')"
                ),
                {"id": uuid7(), "org": org, "iv": coding, "q": question, "sha": "0" * 64},
            )
            await conn.run_sync(_run, "down")
            for table in ("candidate_questions", "human_score_sheets"):
                assert await conn.scalar(text("SELECT to_regclass(:t)"), {"t": table}) is None
            await conn.run_sync(_run, "up")
            found = await conn.execute(
                text("SELECT id, ended_reason FROM interviews WHERE organization_id = :org"),
                {"org": org},
            )
            assert dict(found.tuples().all()) == expected
            kept = text("SELECT count(*) FROM coding_submissions WHERE organization_id = :org")
            assert await conn.scalar(kept, {"org": org}) == 1
        finally:
            await outer.rollback()
