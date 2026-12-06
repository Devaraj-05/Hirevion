"""The organisation's recruiters and what each has done (C8-28): the admin's Recruiters page.

A recruiter is a user holding the `recruiter` system role. Their figures count the work on the
jobs they own (`jobs.recruiter_id`): the jobs, the resumes uploaded to them, the applications
ranked, the interviews (not cancelled) and those held, and the people selected and rejected. A
job owned by anyone else (the admin's own) is in no recruiter's figures.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Select, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import NotFound
from hirevion_core.db.search import like_escape
from hirevion_core.jobs.jobs import HELD_INTERVIEWS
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
        )
        .select_from(Interview)
        .join(Job, Job.id == Interview.job_id)
        .where(owner.in_(user_ids))
        .group_by(owner)
    )
    keep(interviews.tuples().all(), ("interviews", "completed"))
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
