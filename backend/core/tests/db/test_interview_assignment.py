"""Assigning, inviting, rescheduling and cancelling interviews, and the scheduler (SP-07a Tasks
3 to 5)."""

import asyncio
import json
import os
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import aiohttp
import pytest
from redis.asyncio import Redis
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.access.scope import ResourceScope, resource_scope
from hirevion_core.db.session import Database
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.sessions import hash_token
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7
from hirevion_core.interviews import assignment, scheduler, templates
from hirevion_core.interviews.assignment import Assignment, CodingChoice, InterviewFilters
from hirevion_core.interviews.templates import TemplateFields
from hirevion_core.mail.consumer import MailConsumer
from hirevion_core.mail.sealing import opened_context
from hirevion_core.mail.sender import SmtpSender
from hirevion_core.mail.settings import MailSettings, load_mail_settings
from hirevion_core.models import (
    Application,
    CandidateAccount,
    CandidateToken,
    Interview,
    InterviewEvent,
    Invitation,
    OutboxEvent,
)
from hirevion_core.outbox import OutboxRelay

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
SETTINGS = IdentitySettings(hibp_enabled=False)
NOW = datetime.now(UTC).replace(microsecond=0)
WINDOW = (NOW + timedelta(days=2), NOW + timedelta(days=3))
EVERYWHERE = ResourceScope(uuid7(), organization_wide=True, team_ids=frozenset())
CHOSEN_HASH = "a hash the candidate's own password left"


def actor_for(organization_id: UUID, user_id: UUID) -> Actor:
    return Actor(user_id, organization_id, frozenset(permissions_for(["recruiter"])))


async def assign(
    app_db: Database,
    hiring: Any,
    *,
    application_ids: list[UUID] | None = None,
    invite: bool = True,
    window: tuple[datetime, datetime] = WINDOW,
    **extra: Any,
) -> assignment.AssignResult:
    actor = actor_for(hiring.organization_id, hiring.recruiter_id)
    async with app_db.tenant(hiring.organization_id) as session:
        return await assignment.assign(
            session,
            actor,
            Assignment(
                application_ids=application_ids or [hiring.application_id],
                template_id=extra.pop("template_id", hiring.template_id),
                starts_at=window[0],
                expires_at=window[1],
                invite=invite,
                **extra,
            ),
            EVERYWHERE,
            settings=SETTINGS,
        )


async def test_an_assigned_interview_has_the_nine_fields_and_a_policy(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    result = await assign(app_db, hiring)
    assert result.skipped == []
    [created] = result.created
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, created.id)
        # PRD §24: id, candidate, job, template version, window, expiry, duration, status, policy.
        assert interview.number == 1
        assert interview.candidate_id == hiring.candidate_id
        assert interview.job_id == hiring.job_id
        assert (interview.template_id, interview.template_version) == (hiring.template_id, 1)
        assert (interview.starts_at, interview.expires_at) == WINDOW
        assert interview.duration_minutes == 45
        assert interview.status == "invited"
        policy = interview.policy
        assert policy["proctoring_level"] == "standard"
        assert "gaze" in policy["checks"] and "camera" in policy["mandatory_checks"]
        # One attempt (C8-9): one reconnect, within 2 minutes, from the same laptop.
        assert policy["resume"] == {
            "grace_seconds": 120,
            "max_interruptions": 1,
            "pause_timer": False,
            "same_device": True,
        }
        application = await session.get_one(Application, hiring.application_id)
        assert application.stage == "interview"
        events = (
            await session.scalars(
                select(InterviewEvent.action)
                .where(InterviewEvent.interview_id == interview.id)
                .order_by(InterviewEvent.created_at)
            )
        ).all()
        assert list(events) == ["created", "invited"]
        account = await session.scalar(select(CandidateAccount))
        assert account is not None and account.status == "invited"
        assert interview.candidate_account_id == account.id
        # The invitation carries a link that works once, never a password (ADR-0123). Only its
        # hash is kept, and the queued email holds it sealed.
        assert account.password_hash is None
        token = await _emailed_link(session, account.email)
        [stored] = (await session.scalars(select(CandidateToken))).all()
        assert stored.token_hash == hash_token(token) and stored.used_at is None
        assert timedelta(days=6) < stored.expires_at - stored.created_at <= timedelta(days=7)
        [sent] = (await session.scalars(select(Invitation))).all()
        assert sent.kind == "invitation"
        assert set(sent.contents) >= {
            "company",
            "job",
            "duration_minutes",
            "window",
            "desktop_instructions",
            "system_requirements",
            "privacy_notice",
            "support",
        }
        topics = (
            await session.scalars(
                select(OutboxEvent.topic).where(
                    OutboxEvent.organization_id == hiring.organization_id
                )
            )
        ).all()
        assert {"interview.created", "mail"} <= set(topics)


async def test_editing_the_template_leaves_the_interview_on_its_pinned_version(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring)).created
    actor = actor_for(hiring.organization_id, hiring.recruiter_id)
    async with app_db.tenant(hiring.organization_id) as session:
        await templates.update_template(
            session, actor, hiring.template_id, TemplateFields(proctoring_level="strict")
        )
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, created.id)
        assert interview.template_version == 1
        assert interview.policy["proctoring_level"] == "standard"


async def test_bulk_assignment_reports_what_it_skipped(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    org = await make_organization("Acme")
    ok = await make_hiring(org)
    no_email = await make_hiring(org, template_id=ok.template_id, candidate_email=None)
    rejected = await make_hiring(org, template_id=ok.template_id, stage="rejected")
    taken = await make_hiring(org, template_id=ok.template_id)
    await assign(app_db, taken)
    missing = uuid7()
    result = await assign(
        app_db,
        ok,
        application_ids=[
            ok.application_id,
            no_email.application_id,
            rejected.application_id,
            taken.application_id,
            missing,
        ],
    )
    assert [interview.application_id for interview in result.created] == [ok.application_id]
    assert {(item.application_id, item.code) for item in result.skipped} == {
        (no_email.application_id, "no-email"),
        (rejected.application_id, "stage"),
        (taken.application_id, "already-assigned"),
        (missing, "application-not-found"),
    }


async def test_the_jobs_own_template_is_used_when_none_is_chosen(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring
) -> None:
    acme = await make_organization("Acme")
    hiring = await make_hiring(acme)
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET interview_template_id = :t WHERE id = :j"),
            {"t": hiring.template_id, "j": hiring.job_id},
        )
    [created] = (await assign(app_db, hiring, template_id=None)).created
    assert created.template_id == hiring.template_id


async def test_the_standard_template_is_made_once_from_the_defaults(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring
) -> None:
    """C8-25: with no template chosen and none on the job, the organisation's standard one,
    made on first use from the interview defaults: the job's own skills drive the questions."""
    acme = await make_organization("Acme")
    first = await make_hiring(acme)
    [made] = (await assign(app_db, first, template_id=None)).created
    second = await make_hiring(acme, recruiter_id=first.recruiter_id)
    [reused] = (await assign(app_db, second, template_id=None, duration_minutes=20)).created
    assert made.template_id == reused.template_id
    assert made.template_id not in (first.template_id, second.template_id)
    assert (made.duration_minutes, reused.duration_minutes) == (45, 20)
    assert made.policy["skills"] == [] and made.policy["proctoring_level"] == "standard"
    async with admin_engine.begin() as conn:
        stored = await conn.scalar(
            text(
                "SELECT standard_template_id FROM organization_settings WHERE organization_id = :o"
            ),
            {"o": acme},
        )
        named = await conn.scalar(
            text(
                "SELECT count(*) FROM interview_templates WHERE organization_id = :o AND name = :n"
            ),
            {"o": acme, "n": "Standard interview"},
        )
        audited = await conn.scalar(
            text(
                "SELECT count(*) FROM audit_logs WHERE organization_id = :o "
                "AND action = 'template.created'"
            ),
            {"o": acme},
        )
        # Archived since: the next scheduling makes a new one.
        await conn.execute(
            text("UPDATE interview_templates SET status = 'archived' WHERE id = :t"),
            {"t": made.template_id},
        )
    assert (stored, named, audited) == (made.template_id, 1, 1)
    third = await make_hiring(acme, recruiter_id=first.recruiter_id)
    [fresh] = (await assign(app_db, third, template_id=None)).created
    assert fresh.template_id != made.template_id
    async with admin_engine.begin() as conn:
        stored = await conn.scalar(
            text(
                "SELECT standard_template_id FROM organization_settings WHERE organization_id = :o"
            ),
            {"o": acme},
        )
    assert stored == fresh.template_id


async def test_changed_defaults_reach_the_standard_interview(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    """C9: the settings page changes what is scheduled next, not only templates made later; an
    interview already scheduled keeps the rules it was given."""
    acme = await make_organization("Acme")
    first = await make_hiring(acme)
    [before] = (await assign(app_db, first, template_id=None)).created
    actor = actor_for(acme, first.recruiter_id)
    async with app_db.tenant(acme) as session:
        await templates.save_interview_defaults(
            session,
            actor,
            {"question_count": 6, "third_eye": "off", "use_jd": False, "coding": {"weight": 20}},
        )
    second = await make_hiring(acme, recruiter_id=first.recruiter_id)
    choice = CodingChoice(enabled=True, languages=("python",), minutes=20, difficulty="medium")
    [after] = (await assign(app_db, second, template_id=None, coding=choice)).created
    assert after.template_id == before.template_id
    assert (before.template_version, after.template_version) == (1, 2)
    assert (before.policy["question_count"], after.policy["question_count"]) == (10, 6)
    assert (before.policy["third_eye"], after.policy["third_eye"]) == ("optional", "off")
    assert after.policy["use_jd"] is True  # it has no skills of its own, so it reads the job
    assert after.policy["coding"]["weight"] == 20
    # The weight alone isn't the template's: no new version for it.
    async with app_db.tenant(acme) as session:
        await templates.save_interview_defaults(session, actor, {"coding": {"weight": 30}})
    third = await make_hiring(acme, recruiter_id=first.recruiter_id)
    [later] = (await assign(app_db, third, template_id=None, coding=choice)).created
    assert (later.template_version, later.policy["coding"]["weight"]) == (2, 30)


async def test_two_first_schedulings_at_once_make_one_standard_template(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring
) -> None:
    acme = await make_organization("Acme")
    first = await make_hiring(acme)
    second = await make_hiring(acme, recruiter_id=first.recruiter_id)
    results = await asyncio.gather(
        assign(app_db, first, template_id=None), assign(app_db, second, template_id=None)
    )
    assert len({result.created[0].template_id for result in results}) == 1
    async with admin_engine.begin() as conn:
        templates_made = await conn.scalar(
            text(
                "SELECT count(*) FROM interview_templates WHERE organization_id = :o "
                "AND name LIKE 'Standard interview%'"
            ),
            {"o": acme},
        )
    assert templates_made == 1


async def test_windows_are_checked(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    cases = {
        "invalid-window": (NOW + timedelta(days=2), NOW + timedelta(days=1)),
        "window-past": (NOW - timedelta(days=2), NOW - timedelta(days=1)),
        "window-too-short": (NOW + timedelta(hours=1), NOW + timedelta(hours=1, minutes=30)),
        "window-too-long": (NOW, NOW + timedelta(days=31)),
    }
    for code, window in cases.items():
        with pytest.raises(Invalid) as caught:
            await assign(app_db, hiring, window=window)
        assert caught.value.code == code


async def test_scheduling_without_inviting_then_inviting(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring, invite=False)).created
    actor = actor_for(hiring.organization_id, hiring.recruiter_id)
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, created.id)
        assert interview.status == "scheduled"
        assert (await session.get_one(Application, hiring.application_id)).stage == "shortlisted"
        await assignment.invite(session, actor, interview, settings=SETTINGS)
        assert interview.status == "invited"
        account = await session.get_one(CandidateAccount, interview.candidate_account_id)
        first = await _emailed_link(session, account.email)
        # Sending it again sends another link. Both work until one is used: the candidate may
        # open either email.
        await assignment.invite(session, actor, interview, settings=SETTINGS)
        assert await _emailed_link(session, account.email) != first
        links = (await session.scalars(select(CandidateToken))).all()
        assert [link.used_at for link in links] == [None, None]
        assert len((await session.scalars(select(Invitation))).all()) == 2


async def test_a_password_the_candidate_chose_is_kept(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring, invite=False)).created
    actor = actor_for(hiring.organization_id, hiring.recruiter_id)
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, created.id)
        await assignment.invite(session, actor, interview, settings=SETTINGS)
        account = await session.get_one(CandidateAccount, interview.candidate_account_id)
        # The candidate chose their own, behind the link.
        account.status = "active"
        account.password_hash, account.password_changed_at = CHOSEN_HASH, NOW
        await assignment.invite(session, actor, interview, settings=SETTINGS)
        assert account.password_hash == CHOSEN_HASH
        payload = await _last_mail(session, account.email)
        assert payload["context"]["account_action"] == "sign_in"
        assert opened_context(load_mail_settings(), payload)["account_link"].endswith(
            "/forgot-password"
        )


async def test_a_password_that_was_emailed_gives_way_to_an_own_one_at_the_next_invitation(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    """Accounts from the time invitations carried a password (ADR-0091): it still signs them in,
    and the next invitation asks for one of their own."""
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring, invite=False)).created
    actor = actor_for(hiring.organization_id, hiring.recruiter_id)
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, created.id)
        await assignment.invite(session, actor, interview, settings=SETTINGS)
        account = await session.get_one(CandidateAccount, interview.candidate_account_id)
        account.status, account.password_hash = "active", CHOSEN_HASH
        account.password_changed_at = None
        await assignment.invite(session, actor, interview, settings=SETTINGS)
        assert await _emailed_link(session, account.email)
        assert (account.status, account.password_hash) == ("active", CHOSEN_HASH)


async def _last_mail(session: Any, to: str) -> dict[str, Any]:
    payloads = (
        await session.scalars(
            select(OutboxEvent.payload)
            .where(OutboxEvent.topic == "mail")
            # Emails queued in one transaction share created_at; the ids are time-ordered.
            .order_by(OutboxEvent.created_at.desc(), OutboxEvent.id.desc())
        )
    ).all()
    return next(dict(payload) for payload in payloads if payload["to"] == to)


async def _emailed_link(session: Any, to: str) -> str:
    """The link in the newest email to `to`: sealed in the outbox, so it's opened here as the
    mail consumer opens it."""
    payload = await _last_mail(session, to)
    assert payload["context"]["account_action"] == "set_password"
    assert payload["context"]["account_link"].startswith("sealed:v1:")
    return str(opened_context(load_mail_settings(), payload)["account_link"]).rsplit("/", 1)[1]


async def test_rescheduling_moves_the_window_and_tells_the_candidate(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring)).created
    actor = actor_for(hiring.organization_id, hiring.recruiter_id)
    later = (NOW + timedelta(days=5), NOW + timedelta(days=6))
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, created.id)
        await assignment.reschedule(
            session, actor, interview, *later, reason="Clashes with exams", settings=SETTINGS
        )
        assert (interview.starts_at, interview.expires_at) == later
        assert interview.reschedule_count == 1 and interview.status == "invited"
        kinds = (
            await session.scalars(select(Invitation.kind).order_by(Invitation.created_at))
        ).all()
        assert list(kinds) == ["invitation", "reschedule"]


async def test_an_expired_interview_can_be_rescheduled_into_a_new_window(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring)).created
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET status = 'expired' WHERE id = :id"), {"id": created.id}
        )
    actor = actor_for(hiring.organization_id, hiring.recruiter_id)
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, created.id)
        await assignment.reschedule(
            session, actor, interview, *WINDOW, reason=None, settings=SETTINGS
        )
        assert interview.status == "invited"


async def test_cancelling_needs_a_reason_and_returns_the_candidate_to_the_shortlist(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring)).created
    actor = actor_for(hiring.organization_id, hiring.recruiter_id)
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, created.id)
        with pytest.raises(Invalid):
            await assignment.cancel(session, actor, interview, reason="  ", settings=SETTINGS)
        await assignment.cancel(session, actor, interview, reason="Role filled", settings=SETTINGS)
        assert interview.status == "cancelled" and interview.ended_at is not None
        assert (await session.get_one(Application, hiring.application_id)).stage == "shortlisted"
        kinds = (await session.scalars(select(Invitation.kind))).all()
        assert "cancellation" in kinds
        with pytest.raises(Conflict):
            await assignment.cancel(session, actor, interview, reason="Again", settings=SETTINGS)
    # The candidate can be given a new interview for the job now.
    assert len((await assign(app_db, hiring)).created) == 1


async def test_reviewers_and_what_the_interviewer_role_sees(
    app_db: Database, make_organization: MakeOrganization, make_hiring, make_user
) -> None:
    org = await make_organization("Acme")
    reviewer = await make_user(org, roles=["interviewer"])
    other = await make_user(org, roles=["interviewer"])
    hiring = await make_hiring(org)
    [created] = (await assign(app_db, hiring, reviewer_ids=[reviewer])).created
    async with app_db.tenant(org) as session:
        scope = await resource_scope(session, reviewer)
        theirs = await session.scalars(
            assignment.interviews_statement(scope, InterviewFilters(), reviewer_only=reviewer)
        )
        assert [row.id for row in theirs] == [created.id]
        nobody = await session.scalars(
            assignment.interviews_statement(scope, InterviewFilters(), reviewer_only=other)
        )
        assert list(nobody) == []
        actor = actor_for(org, hiring.recruiter_id)
        interview = await session.get_one(Interview, created.id)
        assert await assignment.set_reviewers(session, actor, interview, [other]) == [other]
        detail = await assignment.describe(session, interview)
        assert [user.id for user in detail.reviewers] == [other]
        with pytest.raises(Invalid):
            await assignment.set_reviewers(session, actor, interview, [uuid7()])


async def test_the_list_filters_by_tab_and_search(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    org = await make_organization("Acme")
    first = await make_hiring(org, candidate_name="Meera Iyer")
    second = await make_hiring(org, template_id=first.template_id, candidate_name="Kabir Shah")
    await assign(app_db, first)
    await assign(app_db, second, invite=False)
    async with app_db.tenant(org) as session:

        async def names(filters: InterviewFilters) -> set[int]:
            rows = await session.scalars(assignment.interviews_statement(EVERYWHERE, filters))
            return {row.number for row in rows}

        assert await names(InterviewFilters(status_group="upcoming")) == {1, 2}
        assert await names(InterviewFilters(status_group="live")) == set()
        assert await names(InterviewFilters(query="kabir")) == {2}
        assert await names(InterviewFilters(query="IV-0001")) == {1}
        assert await names(InterviewFilters(status="scheduled")) == {2}


# The scheduler


async def make_due(admin_engine: AsyncEngine, interview_id: UUID, **values: datetime) -> None:
    sets = ", ".join(f"{name} = :{name}" for name in values)
    async with admin_engine.begin() as conn:
        await conn.execute(
            text(f"UPDATE interviews SET {sets} WHERE id = :id"),  # noqa: S608 (test columns)
            {"id": interview_id, **values},
        )


async def test_the_scheduler_expires_closed_windows(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring)).created
    await make_due(
        admin_engine,
        created.id,
        starts_at=NOW - timedelta(days=3),
        expires_at=NOW - timedelta(minutes=5),
    )
    report = await scheduler.run_due(app_db, SETTINGS, now=NOW)
    assert report.expired >= 1
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, created.id)
        assert interview.status == "expired"


async def test_the_scheduler_reminds_once_before_the_window_opens_and_closes(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring)).created
    await make_due(
        admin_engine,
        created.id,
        invited_at=NOW - timedelta(days=3),
        starts_at=NOW + timedelta(hours=2),
        expires_at=NOW + timedelta(days=3),
    )
    # Two workers at once: only one reminder goes.
    first, second = await asyncio.gather(
        scheduler.run_due(app_db, SETTINGS, now=NOW), scheduler.run_due(app_db, SETTINGS, now=NOW)
    )
    assert first.start_reminders + second.start_reminders == 1
    assert (await scheduler.run_due(app_db, SETTINGS, now=NOW)).start_reminders == 0
    # The window is open, closes within a day and hasn't been started.
    await make_due(
        admin_engine,
        created.id,
        starts_at=NOW - timedelta(days=2),
        expires_at=NOW + timedelta(hours=5),
    )
    assert (await scheduler.run_due(app_db, SETTINGS, now=NOW)).expiry_reminders == 1
    async with app_db.tenant(hiring.organization_id) as session:
        reminders = (
            await session.scalars(select(Invitation).where(Invitation.kind == "reminder"))
        ).all()
        assert sorted(item.contents["reminder"] for item in reminders) == ["closes", "opens"]


# The email itself


async def test_the_invitation_reaches_mailpit_with_all_eight_contents(
    app_db: Database,
    relay_db: Database,
    valkey: Redis,
    admin_engine: AsyncEngine,
    make_organization: MakeOrganization,
    make_hiring,
) -> None:
    org = await make_organization("Acme")
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE organizations SET support_email = 'help@acme.example.test' WHERE id = :o"),
            {"o": org},
        )
    email = f"invite-{uuid7().hex[-12:]}@example.test"
    hiring = await make_hiring(org, candidate_email=email)
    await assign(app_db, hiring)
    relay = OutboxRelay(relay_db, valkey)
    while await relay.run_once():
        pass
    port = int(os.environ.get("MAILPIT_SMTP_PORT", "1025"))
    consumer = MailConsumer(valkey, SmtpSender(MailSettings(smtp_host="127.0.0.1", smtp_port=port)))
    # Earlier tests queued mail too; send until the stream is drained.
    while await consumer.run_once():
        pass
    message = await _mailpit_message(email)
    body = " ".join(message["Text"].split())
    for expected in (
        "Acme",
        "Backend Engineer",
        "45 minutes",
        "Window:",
        "/download",
        "System requirements",
        "records your screen, camera, microphone and phone camera",
        "/notices",
        "help@acme.example.test",
        f"Your username is this email address: {email}",
        f"sign in with your email address ({email}) and your password",
    ):
        assert expected in body, expected
    # The link itself, opened from its seal only to write this email.
    assert re.search(r"Choose your password here: https://\S+/invitation/[\w-]{40,}", body)
    assert "sealed:" not in body


async def _mailpit_message(to: str) -> dict[str, Any]:
    api = os.environ.get("MAILPIT_API", "http://127.0.0.1:8025/api/v1")
    async with aiohttp.ClientSession() as http:
        for _ in range(50):
            async with http.get(f"{api}/search", params={"query": f'to:"{to}"'}) as response:
                found = (await response.json())["messages"]
            if found:
                async with http.get(f"{api}/message/{found[0]['ID']}") as response:
                    return dict(json.loads(await response.text()))
            await asyncio.sleep(0.1)
    raise AssertionError(f"no email reached {to}")


# Review fixes


async def test_an_expired_interview_cant_be_revived_beside_a_newer_one(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [old] = (await assign(app_db, hiring)).created
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET status = 'expired' WHERE id = :id"), {"id": old.id}
        )
    assert len((await assign(app_db, hiring)).created) == 1
    actor = actor_for(hiring.organization_id, hiring.recruiter_id)
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, old.id)
        with pytest.raises(Conflict) as caught:
            await assignment.reschedule(
                session, actor, interview, *WINDOW, reason=None, settings=SETTINGS
            )
        assert caught.value.code == "already-assigned"


async def test_a_never_invited_expired_interview_gets_its_first_invitation(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring, invite=False)).created
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE interviews SET status = 'expired' WHERE id = :id"), {"id": created.id}
        )
    actor = actor_for(hiring.organization_id, hiring.recruiter_id)
    async with app_db.tenant(hiring.organization_id) as session:
        interview = await session.get_one(Interview, created.id)
        await assignment.reschedule(
            session, actor, interview, *WINDOW, reason=None, settings=SETTINGS
        )
        kinds = (await session.scalars(select(Invitation.kind))).all()
        assert list(kinds) == ["invitation"]
        assert (await session.get_one(Application, hiring.application_id)).stage == "interview"


async def test_expiry_returns_the_candidate_to_the_shortlist(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    [created] = (await assign(app_db, hiring)).created
    await make_due(
        admin_engine,
        created.id,
        starts_at=NOW - timedelta(days=3),
        expires_at=NOW - timedelta(minutes=5),
    )
    await scheduler.run_due(app_db, SETTINGS, now=NOW)
    async with app_db.tenant(hiring.organization_id) as session:
        assert (await session.get_one(Application, hiring.application_id)).stage == "shortlisted"


async def test_a_removed_email_doesnt_block_cancelling_or_the_scheduler(
    app_db: Database, admin_engine: AsyncEngine, make_organization: MakeOrganization, make_hiring
) -> None:
    org = await make_organization("Acme")
    first, second = await make_hiring(org), await make_hiring(org)
    [one] = (await assign(app_db, first)).created
    [two] = (await assign(app_db, second)).created
    async with admin_engine.begin() as conn:
        await conn.execute(
            text("UPDATE candidates SET email = NULL WHERE id IN (:a, :b)"),
            {"a": first.candidate_id, "b": second.candidate_id},
        )
    actor = actor_for(org, first.recruiter_id)
    async with app_db.tenant(org) as session:
        interview = await session.get_one(Interview, one.id)
        await assignment.cancel(session, actor, interview, reason="Withdrawn", settings=SETTINGS)
        assert interview.status == "cancelled"
    await make_due(
        admin_engine,
        two.id,
        invited_at=NOW - timedelta(days=3),
        starts_at=NOW + timedelta(hours=2),
        expires_at=NOW + timedelta(days=3),
    )
    report = await scheduler.run_due(app_db, SETTINGS, now=NOW)
    assert report.start_reminders == 0
    # Recorded once, so the scheduler doesn't retry it every minute.
    assert (await scheduler.run_due(app_db, SETTINGS, now=NOW)).total == 0
    async with app_db.tenant(org) as session:
        actions = (
            await session.scalars(
                select(InterviewEvent.action).where(InterviewEvent.interview_id == two.id)
            )
        ).all()
        assert "reminder.skipped" in actions


async def test_the_recruiter_decides_the_coding_question_when_scheduling(
    app_db: Database, make_organization: MakeOrganization, make_hiring
) -> None:
    """C8-11 (owner, 2026-11-22): "asking the coding question will be decide by the recruiter at
    interview scheduling time"."""
    org = await make_organization("Acme")
    chosen = await make_hiring(org)
    result = await assign(
        app_db,
        chosen,
        coding=CodingChoice(
            enabled=True, languages=("python", "sql"), minutes=15, difficulty="hard"
        ),
    )
    [created] = result.created
    templated = await make_hiring(org)
    [plain] = (await assign(app_db, templated)).created
    async with app_db.tenant(org) as session:
        with_coding = await session.get_one(Interview, created.id)
        as_template = await session.get_one(Interview, plain.id)
    assert with_coding.policy["coding"] == {
        "enabled": True,
        "languages": ["python", "sql"],
        "minutes": 15,
        "difficulty": "hard",
        "weight": 0,  # nobody said how much it counts (Q77)
        "source": "scheduling",
    }
    assert as_template.policy["coding"]["source"] == "template"
    # The coding question must leave time for the other questions.
    third = await make_hiring(org)
    too_long = await assign(
        app_db, third, coding=CodingChoice(enabled=True, languages=("python",), minutes=40)
    )
    assert [s.code for s in too_long.skipped] == ["coding-too-long"]
    assert "coding-too-long" in assignment.INPUT_CODES
