"""The resource scope (ADR-0014): which of an organisation's work a user reaches.

A user is either organisation-wide (the default), limited to work owned by one of their teams
or by themselves (`users.access_scope = 'teams'`), or limited to their own work alone (`'own'`,
C8-23: a recruiter sees only their own jobs). Archived teams don't count. Jobs and candidates
(SP-04) and interviews (SP-07) filter their queries with `scope_clause`; their own assignment
rules (a hiring manager's jobs, an interviewer's interviews) narrow it further. An interview
belongs to its job: whoever reaches the job reaches its interviews. A reviewer reaches the
interviews they review, wherever the job is (ADR-0165).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, exists, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from hirevion_core.models import Interview, InterviewReviewer, Job, Team, TeamMember, User

# Who works only on their own jobs unless the inviter says otherwise (the owner, 2026-12-05:
# "a recruiter sees only their own jobs"; recruiters may be agency recruiters or hiring managers).
OWN_WORK_ROLES = frozenset({"recruiter", "hiring_manager"})
WHOLE_ORGANIZATION_ROLES = frozenset({"org_admin", "super_admin"})


def default_scope(role_keys: Sequence[str | None]) -> str:
    """`own` for a recruiter or a hiring manager who isn't also an admin; otherwise the whole
    organisation (an interviewer sees only the interviews they review anyway)."""
    keys = {key for key in role_keys if key}
    if keys & OWN_WORK_ROLES and not keys & WHOLE_ORGANIZATION_ROLES:
        return "own"
    return "organization"


@dataclass(frozen=True, slots=True)
class ResourceScope:
    user_id: UUID
    organization_wide: bool
    team_ids: frozenset[UUID]


async def resource_scope(session: AsyncSession, user_id: UUID) -> ResourceScope:
    access_scope = await session.scalar(select(User.access_scope).where(User.id == user_id))
    if access_scope == "own":
        return ResourceScope(user_id, organization_wide=False, team_ids=frozenset())
    if access_scope != "teams":
        return ResourceScope(user_id, organization_wide=True, team_ids=frozenset())
    team_ids = await session.scalars(
        select(TeamMember.team_id)
        .join(Team, Team.id == TeamMember.team_id)
        .where(TeamMember.user_id == user_id, Team.archived_at.is_(None))
    )
    return ResourceScope(user_id, organization_wide=False, team_ids=frozenset(team_ids.all()))


def scope_clause(
    scope: ResourceScope,
    *,
    team_column: ColumnElement[Any] | InstrumentedAttribute[Any],
    owner_column: ColumnElement[Any] | InstrumentedAttribute[Any],
    assigned_column: ColumnElement[Any] | InstrumentedAttribute[Any] | None = None,
) -> ColumnElement[bool]:
    """A WHERE clause keeping only the rows `scope` reaches; `team_column` is the owning team
    and `owner_column` the owning user of each row. Whoever a row is assigned to
    (`assigned_column`) reaches it too, whatever their scope."""
    if scope.organization_wide:
        return true()
    reached = owner_column == scope.user_id
    if assigned_column is not None:
        reached = reached | (assigned_column == scope.user_id)
    if not scope.team_ids:
        return reached
    return team_column.in_(scope.team_ids) | reached


def job_scope_clause(scope: ResourceScope) -> ColumnElement[bool]:
    """The jobs `scope` reaches: their teams', their own as the recruiter, and the ones they are
    the hiring manager of (PRD: "assigned jobs")."""
    return scope_clause(
        scope,
        team_column=Job.team_id,
        owner_column=Job.recruiter_id,
        assigned_column=Job.hiring_manager_id,
    )


def reviewed_clause(user_id: UUID) -> ColumnElement[bool]:
    """The interviews `user_id` was made a reviewer of, whatever their scope: somebody who may
    change the interview asked them. It opens the interview itself, never its job or candidate."""
    return exists(
        select(InterviewReviewer.user_id).where(
            InterviewReviewer.interview_id == Interview.id,
            InterviewReviewer.user_id == user_id,
        )
    )


def interview_scope_clause(scope: ResourceScope) -> ColumnElement[bool]:
    """The interviews `scope` reaches: those of the jobs it reaches, and those it owns through
    the interview's own team and recruiter (copied from the job when it was scheduled)."""
    if scope.organization_wide:
        return true()
    own = scope_clause(scope, team_column=Interview.team_id, owner_column=Interview.recruiter_id)
    return own | Interview.job_id.in_(select(Job.id).where(job_scope_clause(scope)))
