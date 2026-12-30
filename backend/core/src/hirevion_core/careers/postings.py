"""Which jobs are on the careers page, and what the page says about them.

A recruiter puts a job there with one switch. It is shown while the switch is on, the job is open
and its last day to apply hasn't passed; all three are read each time, so closing the job closes
its page at once, with nothing to run or to forget. Only what a job advertisement says is given
out: never the criteria, the weights, the number of people who applied or who the recruiter is.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.access.scope import ResourceScope
from hirevion_core.careers.page import PublicPage
from hirevion_core.careers.questions import Question, check_questions, stored_questions
from hirevion_core.db.search import like_escape
from hirevion_core.jobs.jobs import require_in_scope
from hirevion_core.models import CareersPage, Department, Job, JobPosting, Organization

# The addresses one sitemap may hold are far more; no organisation has as many open jobs.
SITEMAP_MAX = 5_000


@dataclass(frozen=True, slots=True)
class Posting:
    """A job's place on the careers page, for the recruiter."""

    job_id: UUID
    published: bool
    closes_on: date | None
    show_salary: bool
    questions: list[Question]
    shown: bool
    """Whether anyone can see it now: the page and the switch are on, the job is open, and its
    last day hasn't passed."""
    page_slug: str | None
    """The careers page's address, when the page is on."""


@dataclass(frozen=True, slots=True)
class PostingFilters:
    query: str | None = None
    location: str | None = None
    employment_type: str | None = None
    department: str | None = None
    work_model: str | None = None


@dataclass(frozen=True, slots=True)
class PublicJob:
    id: UUID
    title: str
    location: str | None
    work_model: str | None
    employment_type: str
    department: str | None
    posted_at: datetime
    closes_on: date | None


@dataclass(frozen=True, slots=True)
class PublicSalary:
    minimum: float | None
    maximum: float | None
    currency: str


@dataclass(frozen=True, slots=True)
class PublicJobPage:
    job: PublicJob
    is_open: bool
    """False once it stopped taking applications: only its title is told then."""
    description: str
    responsibilities: list[str]
    qualifications: list[str]
    experience_min: float | None
    experience_max: float | None
    salary: PublicSalary | None
    questions: list[Question]


@dataclass(frozen=True, slots=True)
class Facets:
    """What the page's filters offer: only what some open job has."""

    locations: list[str]
    departments: list[str]
    employment_types: list[str]
    work_models: list[str]


def today_in(timezone: str, now: datetime | None = None) -> date:
    return (now or datetime.now(UTC)).astimezone(ZoneInfo(timezone)).date()


def _taking(today: date) -> ColumnElement[bool]:
    return or_(JobPosting.closes_on.is_(None), JobPosting.closes_on >= today)


# For recruiters


async def get_posting(session: AsyncSession, job_id: UUID, scope: ResourceScope) -> Posting:
    job = await require_in_scope(session, job_id, scope)
    row = await session.get(JobPosting, job_id)
    return await _view(session, job, row)


async def _view(session: AsyncSession, job: Job, row: JobPosting | None) -> Posting:
    page = await session.get(CareersPage, job.organization_id)
    organization = await session.get_one(Organization, job.organization_id)
    slug = page.slug if page is not None and page.enabled else None
    published = row is not None and row.published
    closes_on = row.closes_on if row is not None else None
    return Posting(
        job_id=job.id,
        published=published,
        closes_on=closes_on,
        show_salary=row is not None and row.show_salary,
        questions=stored_questions(row.questions) if row is not None else [],
        shown=published
        and slug is not None
        and job.status == "open"
        and (closes_on is None or closes_on >= today_in(organization.timezone)),
        page_slug=slug,
    )


async def save_posting(
    session: AsyncSession,
    actor: Actor,
    job_id: UUID,
    scope: ResourceScope,
    *,
    published: bool,
    closes_on: date | None,
    show_salary: bool,
    questions: Sequence[Question],
    now: datetime | None = None,
) -> Posting:
    """Puts the job on the careers page or takes it off, with its questions; audited."""
    moment = now or datetime.now(UTC)
    job = await require_in_scope(session, job_id, scope)
    organization = await session.get_one(Organization, job.organization_id)
    asked = check_questions(questions)
    row = await session.get(JobPosting, job_id, with_for_update=True)
    unchanged = row is not None and row.closes_on == closes_on
    if (
        closes_on is not None
        and not unchanged
        and closes_on < today_in(organization.timezone, moment)
    ):
        raise Invalid("date-passed", "Choose today or a later day", field="closes_on")
    if show_salary and job.salary_currency is None:
        raise Invalid(
            "no-salary", "Give the job a salary range and its currency first", field="show_salary"
        )
    if row is None:
        row = JobPosting(job_id=job_id, organization_id=job.organization_id)
        session.add(row)
    before = bool(row.published)
    row.published, row.closes_on, row.show_salary = published, closes_on, show_salary
    row.questions = [question.stored() for question in asked]
    row.updated_by = actor.user_id
    if published and row.published_at is None:
        row.published_at = moment
    await session.flush()
    await record(
        session,
        actor,
        "careers.job_changed",
        "job",
        job_id,
        details={
            "published": {"before": before, "after": published},
            "closes_on": closes_on.isoformat() if closes_on else None,
            "questions": len(asked),
        },
    )
    return await _view(session, job, row)


# For anyone


def shown_jobs(page: PublicPage, now: datetime | None = None) -> Select[JobPosting]:
    """The postings the page shows. Its organisation is the session's tenant."""
    return (
        select(JobPosting)
        .join(Job, Job.id == JobPosting.job_id)
        .outerjoin(Department, Department.id == Job.department_id)
        .where(JobPosting.published, Job.status == "open", _taking(today_in(page.timezone, now)))
    )


def filtered(statement: Select[JobPosting], filters: PostingFilters) -> Select[JobPosting]:
    if query := (filters.query or "").strip():
        # Each word somewhere in the title, the place or the department.
        for word in query.split()[:8]:
            pattern = f"%{like_escape(word)}%"
            statement = statement.where(
                or_(
                    Job.title.ilike(pattern, escape="\\"),
                    Job.location.ilike(pattern, escape="\\"),
                    Department.name.ilike(pattern, escape="\\"),
                )
            )
    if filters.location:
        statement = statement.where(Job.location == filters.location)
    if filters.department:
        statement = statement.where(Department.name == filters.department)
    if filters.employment_type:
        statement = statement.where(Job.employment_type == filters.employment_type)
    if filters.work_model:
        statement = statement.where(Job.work_model == filters.work_model)
    return statement


def _posted(row: JobPosting) -> datetime:
    return row.published_at or row.created_at


async def public_jobs(session: AsyncSession, rows: Sequence[JobPosting]) -> list[PublicJob]:
    """The postings as the page lists them, in the order given."""
    if not rows:
        return []
    found = {
        job.id: (job, department)
        for job, department in (
            await session.execute(
                select(Job, Department.name)
                .outerjoin(Department, Department.id == Job.department_id)
                .where(Job.id.in_([row.job_id for row in rows]))
            )
        ).all()
    }
    return [_public(*found[row.job_id], row) for row in rows if row.job_id in found]


def _public(job: Job, department: str | None, row: JobPosting) -> PublicJob:
    return PublicJob(
        id=job.id,
        title=job.title,
        location=job.location,
        work_model=job.work_model,
        employment_type=job.employment_type,
        department=department,
        posted_at=_posted(row),
        closes_on=row.closes_on,
    )


async def facets(session: AsyncSession, page: PublicPage, now: datetime | None = None) -> Facets:
    shown = shown_jobs(page, now)

    async def values(column: ColumnElement[str]) -> list[str]:
        found = await session.scalars(
            shown.with_only_columns(column).where(column.is_not(None)).distinct()
        )
        return sorted(found.all(), key=str.casefold)

    return Facets(
        locations=await values(func.nullif(Job.location, "")),
        departments=await values(func.cast(Department.name, Job.title.type)),
        employment_types=await values(func.nullif(Job.employment_type, "")),
        work_models=await values(func.nullif(Job.work_model, "")),
    )


async def sitemap(
    session: AsyncSession, page: PublicPage, now: datetime | None = None
) -> list[tuple[UUID, datetime]]:
    """Every job the page shows, with when its page last changed."""
    rows = await session.execute(
        shown_jobs(page, now)
        .with_only_columns(JobPosting.job_id, func.greatest(JobPosting.updated_at, Job.updated_at))
        .order_by(JobPosting.published_at.desc(), JobPosting.job_id.desc())
        .limit(SITEMAP_MAX)
    )
    return [(job_id, changed) for job_id, changed in rows.all()]


async def open_job(
    session: AsyncSession, page: PublicPage, job_id: UUID, now: datetime | None = None
) -> tuple[Job, JobPosting] | None:
    """The job, when its form takes applications now."""
    row = (
        await session.execute(
            select(Job, JobPosting)
            .join(JobPosting, JobPosting.job_id == Job.id)
            .where(
                Job.id == job_id,
                JobPosting.published,
                Job.status == "open",
                _taking(today_in(page.timezone, now)),
            )
        )
    ).first()
    return (row[0], row[1]) if row is not None else None


async def job_page(
    session: AsyncSession, page: PublicPage, job_id: UUID, now: datetime | None = None
) -> PublicJobPage:
    """One job's page. A job that was shown and closed since still has a page, which says only
    that; one that was never shown, was taken off, or is still a draft doesn't exist."""
    found = (
        await session.execute(
            select(Job, JobPosting, Department.name)
            .join(JobPosting, JobPosting.job_id == Job.id)
            .outerjoin(Department, Department.id == Job.department_id)
            .where(Job.id == job_id, JobPosting.published, Job.status != "draft")
        )
    ).first()
    if found is None:
        raise NotFound("job-not-found", "No such job")
    job, row, department = found
    taking = job.status == "open" and (
        row.closes_on is None or row.closes_on >= today_in(page.timezone, now)
    )
    public = _public(job, department, row)
    if not taking:
        return PublicJobPage(public, False, "", [], [], None, None, None, [])
    salary = None
    if row.show_salary and job.salary_currency and (job.salary_min or job.salary_max):
        salary = PublicSalary(
            float(job.salary_min) if job.salary_min is not None else None,
            float(job.salary_max) if job.salary_max is not None else None,
            job.salary_currency,
        )
    return PublicJobPage(
        job=public,
        is_open=True,
        description=job.description,
        responsibilities=list(job.responsibilities),
        qualifications=list(job.qualifications),
        experience_min=float(job.experience_min) if job.experience_min is not None else None,
        experience_max=float(job.experience_max) if job.experience_max is not None else None,
        salary=salary,
        questions=stored_questions(row.questions),
    )
