"""The organisation's recruiters and what each has done (C8-28): the admin's Recruiters page.

A recruiter is a user holding the `recruiter` system role. Their figures count the work on the
jobs they own (`jobs.recruiter_id`): the jobs, the resumes uploaded to them, the applications
ranked, the interviews (not cancelled), those held and those of them still waiting for a
decision, and the people selected and rejected. A job owned by anyone else (the admin's own) is
in no recruiter's figures.

`reassign_jobs` hands everything a recruiter looks after to someone else, for when they leave.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid, NotFound, Refused
from hirevion_core.db.search import like_escape
from hirevion_core.identity.grants import load_grants
from hirevion_core.interviews.lifecycle import AWAITING, STATUS_GROUPS
from hirevion_core.jobs.jobs import HELD_INTERVIEWS, bump, move_interviews
from hirevion_core.models import (
    Application,
    Document,
    Interview,
    Job,
    Role,
    User,
    UserRole,
    WebSession,
)

RECRUITER_ROLE = "recruiter"
MANAGE_JOBS = "jobs.create"
"""What changing a job takes: its recruiter included."""


@dataclass(frozen=True, slots=True)
class RecruiterFigures:
    jobs: int = 0
    open_jobs: int = 0
    resumes: int = 0
    ranked: int = 0
    interviews: int = 0
    """Interviews not cancelled."""
    completed: int = 0
    """Interviews held, whether or not their evaluation is ready."""
    awaiting_decision: int = 0
    """Those held whose candidate no one has decided yet, as the interviews page lists them."""
    selected: int = 0
    rejected: int = 0

    def __add__(self, other: RecruiterFigures) -> RecruiterFigures:
        return RecruiterFigures(
            *(getattr(self, one.name) + getattr(other, one.name) for one in fields(self))
        )


@dataclass(frozen=True, slots=True)
class Recruiter:
    user: User
    last_active_at: datetime | None
    """Their web app's latest activity, from their sessions; None if they never signed in."""
    figures: RecruiterFigures


@dataclass(frozen=True, slots=True)
class RecruiterFilters:
    status: str | None = None
    query: str | None = None


@dataclass(frozen=True, slots=True)
class RecruiterTotals:
    """Every recruiter's figures added up, with how many recruiters there are by status."""

    recruiters: int = 0
    by_status: dict[str, int] = field(default_factory=dict)
    figures: RecruiterFigures = RecruiterFigures()


def is_recruiter() -> ColumnElement[bool]:
    return exists(
        select(UserRole.user_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id == User.id, Role.key == RECRUITER_ROLE)
    )


def _undecided() -> ColumnElement[bool]:
    """An interview, joined with its application, that waits for somebody's decision: the
    interviews page's "awaiting" group."""
    return and_(
        Interview.status.in_(STATUS_GROUPS["awaiting"]), Application.hiring_status.in_(AWAITING)
    )


def awaiting_decision() -> ColumnElement[int]:
    """How many decisions wait on the recruiter's jobs, to order the recruiters by."""
    return (
        select(func.count())
        .select_from(Interview)
        .join(Job, Job.id == Interview.job_id)
        .join(Application, Application.id == Interview.application_id)
        .where(Job.recruiter_id == User.id, _undecided())
        .correlate(User)
        .scalar_subquery()
    )


def last_seen() -> ColumnElement[datetime]:
    """When the recruiter last used the web app (NULL if never), to order the recruiters by."""
    return (
        select(func.max(WebSession.last_seen_at))
        .where(WebSession.user_id == User.id)
        .correlate(User)
        .scalar_subquery()
    )


def recruiters_statement(filters: RecruiterFilters) -> Select[User]:
    """The recruiters matching `filters`; the caller orders and pages it."""
    statement = select(User).where(is_recruiter())
    if filters.status is not None:
        statement = statement.where(User.status == filters.status)
    if filters.query and filters.query.strip():
        pattern = f"%{like_escape(filters.query.strip())}%"
        statement = statement.where(
            or_(User.name.ilike(pattern, escape="\\"), User.email.ilike(pattern, escape="\\"))
        )
    return statement


async def figures(session: AsyncSession, user_ids: Sequence[UUID]) -> dict[UUID, RecruiterFigures]:
    """`RecruiterFigures` for each of `user_ids`, in four grouped queries."""
    if not user_ids:
        return {}
    owner = Job.recruiter_id
    found: dict[UUID, dict[str, int]] = {user_id: {} for user_id in user_ids}

    def keep(rows: Sequence[tuple[Any, ...]], names: Sequence[str]) -> None:
        for user_id, *values in rows:
            found[user_id].update(zip(names, (int(value or 0) for value in values), strict=True))

    jobs = await session.execute(
        select(owner, func.count(), func.count().filter(Job.status == "open"))
        .where(owner.in_(user_ids))
        .group_by(owner)
    )
    keep(jobs.tuples().all(), ("jobs", "open_jobs"))
    resumes = await session.execute(
        select(owner, func.count())
        .select_from(Document)
        .join(Job, Job.id == Document.job_id)
        .where(owner.in_(user_ids), Document.kind == "resume")
        .group_by(owner)
    )
    keep(resumes.tuples().all(), ("resumes",))
    applications = await session.execute(
        select(
            owner,
            func.count().filter(Application.screening_result_id.is_not(None)),
            func.count().filter(Application.hiring_status == "selected"),
            func.count().filter(Application.hiring_status == "rejected"),
        )
        .select_from(Application)
        .join(Job, Job.id == Application.job_id)
        .where(owner.in_(user_ids))
        .group_by(owner)
    )
    keep(applications.tuples().all(), ("ranked", "selected", "rejected"))
    interviews = await session.execute(
        select(
            owner,
            func.count().filter(Interview.status != "cancelled"),
            func.count().filter(Interview.status.in_(HELD_INTERVIEWS)),
            func.count().filter(_undecided()),
        )
        .select_from(Interview)
        .join(Job, Job.id == Interview.job_id)
        .join(Application, Application.id == Interview.application_id)
        .where(owner.in_(user_ids))
        .group_by(owner)
    )
    keep(interviews.tuples().all(), ("interviews", "completed", "awaiting_decision"))
    return {user_id: RecruiterFigures(**counts) for user_id, counts in found.items()}


async def last_active(session: AsyncSession, user_ids: Sequence[UUID]) -> dict[UUID, datetime]:
    if not user_ids:
        return {}
    rows = await session.execute(
        select(WebSession.user_id, func.max(WebSession.last_seen_at))
        .where(WebSession.user_id.in_(user_ids))
        .group_by(WebSession.user_id)
    )
    return {user_id: seen for user_id, seen in rows.tuples().all() if seen is not None}


async def describe(session: AsyncSession, users: Sequence[User]) -> list[Recruiter]:
    """The recruiters with their figures and latest activity, in the order given."""
    ids = [user.id for user in users]
    counts = await figures(session, ids)
    seen = await last_active(session, ids)
    return [
        Recruiter(user, seen.get(user.id), counts.get(user.id, RecruiterFigures()))
        for user in users
    ]


async def totals(session: AsyncSession) -> RecruiterTotals:
    """The organisation's recruiters counted by status, with all their figures added up."""
    rows = (await session.execute(select(User.id, User.status).where(is_recruiter()))).all()
    by_status: dict[str, int] = {}
    for _, status in rows:
        by_status[status] = by_status.get(status, 0) + 1
    summed = sum((await figures(session, [row[0] for row in rows])).values(), RecruiterFigures())
    return RecruiterTotals(recruiters=len(rows), by_status=by_status, figures=summed)


async def get_recruiter(session: AsyncSession, user_id: UUID) -> Recruiter:
    user = await session.scalar(select(User).where(User.id == user_id, is_recruiter()))
    if user is None:
        raise NotFound("recruiter-not-found", "No such recruiter")
    return (await describe(session, [user]))[0]


async def _new_owner(session: AsyncSession, user_id: UUID, current: UUID) -> UUID:
    """Who takes the jobs: somebody else here who has signed up and may run a job, since the
    work would otherwise wait for a person who can't see it or act on it."""
    user = await session.get(User, user_id)
    if (
        user is None
        or user.id == current
        or user.status != "active"
        or MANAGE_JOBS not in (await load_grants(session, user.id)).permissions
    ):
        raise Invalid(
            "invalid-recruiter",
            "Choose an active person who can manage jobs",
            field="recruiter_id",
        )
    return user.id


async def reassign_jobs(session: AsyncSession, actor: Actor, user_id: UUID, to: UUID) -> int:
    """Gives every job of a recruiter to someone else, whatever the job's status, and returns
    how many. The interviews on them and the candidates that name the recruiter go along, so
    the new owner is told about them and finds them under their own name. Each job writes a
    version and an audit entry, as when only its own recruiter is changed."""
    if MANAGE_JOBS not in actor.permissions:
        raise Refused("jobs-forbidden", "You need permission to manage jobs to reassign them")
    recruiter = (await get_recruiter(session, user_id)).user
    owner = await _new_owner(session, to, recruiter.id)
    # Locked in one order, so two reassignments at once take turns instead of deadlocking.
    jobs = (
        await session.scalars(
            select(Job).where(Job.recruiter_id == recruiter.id).order_by(Job.id).with_for_update()
        )
    ).all()
    if not jobs:
        return 0
    for job in jobs:
        job.recruiter_id = owner
        await bump(session, actor, job, "edited")
        await record(
            session,
            actor,
            "job.updated",
            "job",
            job.id,
            details={"fields": ["recruiter_id"], "reassigned_from": str(recruiter.id)},
        )
    moved = [job.id for job in jobs]
    await move_interviews(session, moved, recruiter.id, owner)
    await session.execute(
        update(Application)
        .where(Application.job_id.in_(moved), Application.recruiter_id == recruiter.id)
        .values(recruiter_id=owner)
        .execution_options(synchronize_session=False)
    )
    await record(
        session,
        actor,
        "recruiter.jobs_reassigned",
        "user",
        recruiter.id,
        details={"to": str(owner), "jobs": len(moved)},
    )
    return len(moved)
