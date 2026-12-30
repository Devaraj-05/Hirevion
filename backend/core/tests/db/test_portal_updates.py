"""What is new for a candidate in their portal (Q115; ADR-0152): read from what happened, theirs
alone, and new until they looked."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest

from hirevion_core.access.actor import Actor
from hirevion_core.access.scope import ResourceScope
from hirevion_core.candidate_access.accounts import ensure_account
from hirevion_core.candidate_portal import updates
from hirevion_core.db.session import Database
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.interviews import assignment
from hirevion_core.interviews.assignment import Assignment
from hirevion_core.mail.settings import MailSettings
from hirevion_core.messages import service as messages
from hirevion_core.models import Candidate, CandidateRequest, Interview

pytestmark = pytest.mark.db

MakeOrganization = Callable[[str], Awaitable[UUID]]
SETTINGS = IdentitySettings(hibp_enabled=False)


async def test_their_news_is_new_until_they_look(
    app_db: Database, make_organization: MakeOrganization, make_hiring: Any
) -> None:
    hiring = await make_hiring(await make_organization("Acme"))
    other = await make_hiring(hiring.organization_id, recruiter_id=hiring.recruiter_id)
    org, now = hiring.organization_id, datetime.now(UTC)
    actor = Actor(hiring.recruiter_id, org, frozenset(permissions_for(["recruiter"])))
    everywhere = ResourceScope(hiring.recruiter_id, organization_wide=True, team_ids=frozenset())
    async with app_db.tenant(org) as session:
        made = await assignment.assign(
            session,
            actor,
            Assignment(
                application_ids=[hiring.application_id],
                template_id=hiring.template_id,
                starts_at=now + timedelta(days=2),
                expires_at=now + timedelta(days=4),
            ),
            everywhere,
            settings=SETTINGS,
        )
        interview_id = made.created[0].id
    async with app_db.tenant(org) as session:
        candidate = await session.get_one(Candidate, hiring.candidate_id)
        account = await ensure_account(session, candidate, locale="en-IN")
        [invited] = await updates.updates(session, account, now=datetime.now(UTC))
        assert (invited.kind, invited.job_title, invited.interview_id, invited.new) == (
            "invited",
            "Backend Engineer",
            interview_id,
            True,
        )
        await updates.seen(session, account, invited.at, now=datetime.now(UTC))
        # Going back, or a time that hasn't come, changes nothing.
        await updates.seen(session, account, invited.at - timedelta(days=1), now=datetime.now(UTC))
    async with app_db.tenant(org) as session:
        account = await ensure_account(
            session, await session.get_one(Candidate, hiring.candidate_id), locale="en-IN"
        )
        [invited] = await updates.updates(session, account, now=datetime.now(UTC))
        assert not invited.new
        await assignment.cancel(
            session,
            actor,
            await session.get_one(Interview, interview_id),
            reason="Filled",
            settings=SETTINGS,
        )
        await messages.send(
            session,
            actor,
            everywhere,
            [hiring.application_id],
            messages.Draft("general", "About your visit", "Hello."),
            settings=SETTINGS,
            mail=MailSettings(),
        )
        session.add_all(
            CandidateRequest(
                organization_id=org,
                account_id=account.id,
                candidate_id=hiring.candidate_id,
                kind="support",
                status=status,
                handled_by=hiring.recruiter_id if at else None,
                handled_at=at,
                response="Done" if at else None,
            )
            for status, at in (("resolved", datetime.now(UTC)), ("open", None))
        )
        await session.flush()
        found = await updates.updates(session, account, now=datetime.now(UTC))
        assert {one.kind for one in found if one.new} == {"cancelled", "email", "request_answered"}
        assert len(found) == 4
        assert [one.at for one in found] == sorted((one.at for one in found), reverse=True)
        assert "About your visit" not in str(found) and "Filled" not in str(found)
        assert await updates.updates(session, account, now=now + timedelta(days=61)) == []
        stranger = await ensure_account(
            session, await session.get_one(Candidate, other.candidate_id), locale="en-IN"
        )
        assert await updates.updates(session, stranger, now=datetime.now(UTC)) == []
