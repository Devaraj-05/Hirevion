"""What happens, as notifications: who should know about each thing.

Most of it is what the webhooks announce too (`webhooks.events.announce` calls `happened`), so an
event is told to people and to systems in one place. The rest is called where it happens."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.models import (
    Application,
    CandidateRequest,
    Interview,
    InterviewReviewer,
    Job,
    Role,
    User,
    UserRole,
    WebSession,
)
from hirevion_core.notifications.service import About, notify

log = logging.getLogger(__name__)

ADMINS_TOLD = 3
DECIDE_AFTER = timedelta(days=3)
"""A finished interview without a decision is mentioned after this long, and then once a week."""
DECIDE_AGAIN = timedelta(days=7)
ANSWER_WITHIN = timedelta(days=30)
"""The time a request about somebody's data is answered in; the reminder comes ten days before."""
REMIND_BEFORE = timedelta(days=10)
DATA_REQUESTS = (
    "data_access",
    "data_correction",
    "data_erasure",
    "grievance",
    "nomination",
    "consent_withdrawal",
)
ONCE = timedelta(days=365)
"""A data request is mentioned once."""
KNOWN_BROWSERS = 200


async def administrators(session: AsyncSession) -> list[UUID]:
    """Some of the organisation's administrators, those who have been here longest."""
    rows = await session.execute(
        select(User.id, User.created_at)
        .join(UserRole, UserRole.user_id == User.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(Role.key == "org_admin", User.status == "active")
        .group_by(User.id, User.created_at)
        .order_by(User.created_at)
        .limit(ADMINS_TOLD)
    )
    return [row[0] for row in rows]


def _id(data: Mapping[str, Any], name: str) -> UUID | None:
    """None for what isn't an id: telling people must never stop the event itself."""
    try:
        return UUID(str(data.get(name)))
    except ValueError:
        return None


async def happened(
    session: AsyncSession,
    organization_id: UUID,
    event: str,
    data: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> None:
    """One of `webhooks.events.EVENTS` has happened. Most of them nobody needs to be told of."""
    job_id = _id(data, "job_id")
    if event == "screening.completed" and job_id is not None:
        job = await session.get(Job, job_id)
        if job is not None:
            await notify(
                session,
                organization_id,
                "resumes_screened",
                (job.recruiter_id, job.hiring_manager_id),
                About(job_id=job.id),
                group=str(job.id),
                now=now,
            )
        return
    interview_id = _id(data, "interview_id")
    if event not in _INTERVIEW or interview_id is None:
        return
    interview = await session.get(Interview, interview_id)
    if interview is None:
        return
    job = await session.get_one(Job, interview.job_id)
    about = About(job_id=interview.job_id, interview_id=interview.id)
    kind, group, by = _INTERVIEW[event], str(interview.job_id), None
    people = [interview.recruiter_id, interview.created_by, job.hiring_manager_id]
    if event == "interview.scheduled":
        if interview.booked_at is not None:
            # A candidate has just chosen a time: each one is worth its own line.
            kind, group = "interview_booked", str(interview.id)
        else:
            by = interview.created_by
    elif event == "report.ready":
        people += (
            await session.scalars(
                select(InterviewReviewer.user_id).where(
                    InterviewReviewer.interview_id == interview.id
                )
            )
        ).all()
    if event in ("interview.abandoned", "interview.expired"):
        about = About(about.job_id, about.interview_id, None, {"how": event.split(".")[1]})
    if not any(people):
        people = list(await administrators(session))
    await notify(session, organization_id, kind, people, about, group=group, by=by, now=now)


_INTERVIEW = {
    "interview.scheduled": "interview_scheduled",
    "interview.completed": "interview_completed",
    "interview.abandoned": "interview_missed",
    "interview.expired": "interview_missed",
    "report.ready": "evaluation_ready",
}


async def help_requested(
    session: AsyncSession, interview: Interview, people: Sequence[UUID], help_id: UUID
) -> set[UUID]:
    """Who of `people` gets the email about it now."""
    return await notify(
        session,
        interview.organization_id,
        "help_requested",
        people,
        About(interview.job_id, interview.id, None, {"help_id": str(help_id)}),
        group=str(help_id),
        own_email=True,
    )


async def problem_reported(
    session: AsyncSession, interview: Interview, report_id: UUID, *, now: datetime
) -> set[UUID]:
    """A candidate sent a report of a technical problem (ADR-0174). What they wrote stays there."""
    people = [i for i in (interview.recruiter_id, interview.created_by) if i]
    return await notify(
        session,
        interview.organization_id,
        "problem_reported",
        people or await administrators(session),
        About(interview.job_id, interview.id, None, {"report_id": str(report_id)}),
        group=str(interview.id),
        now=now,
    )


async def no_time_suits(
    session: AsyncSession, interview: Interview, people: Sequence[UUID]
) -> set[UUID]:
    return await notify(
        session,
        interview.organization_id,
        "no_time_suits",
        people,
        About(interview.job_id, interview.id),
        group=str(interview.id),
        own_email=True,
    )


async def _recruiters_of(session: AsyncSession, candidate_id: UUID) -> list[tuple[UUID, UUID]]:
    """The recruiters of the candidate's applications, each with the latest of them."""
    rows = await session.execute(
        select(Job.recruiter_id, Application.id)
        .join(Application, Application.job_id == Job.id)
        .where(Application.candidate_id == candidate_id, Job.recruiter_id.is_not(None))
        .order_by(Application.created_at.desc())
    )
    found: dict[UUID, UUID] = {}
    for recruiter_id, application_id in rows:
        if recruiter_id is not None:
            found.setdefault(recruiter_id, application_id)
    return list(found.items())


async def email_bounced(
    session: AsyncSession, organization_id: UUID, candidate_id: UUID, *, now: datetime
) -> None:
    """An address that takes no email: whoever recruits its owner puts it right."""
    for recruiter_id, application_id in await _recruiters_of(session, candidate_id):
        application = await session.get_one(Application, application_id)
        await notify(
            session,
            organization_id,
            "email_bounced",
            [recruiter_id],
            About(
                job_id=application.job_id,
                candidate_id=candidate_id,
                data={"application_id": str(application_id)},
            ),
            group=str(candidate_id),
            count=1,
            now=now,
        )


async def connection_failing(
    session: AsyncSession,
    organization_id: UUID,
    what: str,
    connection_id: UUID,
    name: str,
    people: Sequence[UUID] | None = None,
    *,
    own_email: bool = False,
    by: UUID | None = None,
) -> set[UUID]:
    """A webhook was turned off, or an integration's sync failed."""
    return await notify(
        session,
        organization_id,
        "connection_failing",
        await administrators(session) if people is None else people,
        About(data={"what": what, "name": name[:80]}),
        group=f"{what}:{connection_id}",
        own_email=own_email,
        by=by,
    )


async def budget_warning(
    session: AsyncSession, organization_id: UUID, percent: int, people: Sequence[UUID]
) -> set[UUID]:
    return await notify(
        session,
        organization_id,
        "budget_warning",
        people,
        About(data={"percent": percent}),
        group="ai",
        count=1,
        own_email=True,
    )


async def request_received(session: AsyncSession, row: CandidateRequest) -> None:
    """A candidate asked for something in the portal."""
    people: list[UUID | None] = []
    job_id = None
    if row.interview_id is not None:
        interview = await session.get_one(Interview, row.interview_id)
        people, job_id = [interview.recruiter_id, interview.created_by], interview.job_id
    if not any(people):
        people = [person for person, _ in await _recruiters_of(session, row.candidate_id)]
    if row.kind in DATA_REQUESTS or not any(people):
        people += await administrators(session)
    await notify(
        session,
        row.organization_id,
        "request_received",
        people,
        About(job_id, row.interview_id, row.candidate_id, {"request": row.kind}),
        group=str(row.id),
    )


# Signing in

_BROWSERS = (
    ("Edg/", "Edge"),
    ("OPR/", "Opera"),
    ("Firefox/", "Firefox"),
    ("Chrome/", "Chrome"),
    ("CriOS/", "Chrome"),
    ("Safari/", "Safari"),
)
_SYSTEMS = (
    ("Windows", "Windows"),
    ("Android", "Android"),
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Mac OS X", "Mac"),
    ("CrOS", "ChromeOS"),
    ("Linux", "Linux"),
)


def device(user_agent: str | None) -> tuple[str, str]:
    """The browser and the system, without versions: an update doesn't make a new device."""
    said = user_agent or ""
    browser = next((name for mark, name in _BROWSERS if mark in said), "")
    return browser, next((name for mark, name in _SYSTEMS if mark in said), "")


async def signed_in(session: AsyncSession, row: WebSession, *, now: datetime) -> None:
    """Tells someone about a sign-in from a browser and system they haven't used lately. The very
    first one is theirs."""
    before = (
        await session.scalars(
            select(WebSession.user_agent)
            .where(WebSession.user_id == row.user_id, WebSession.id != row.id)
            .order_by(WebSession.created_at.desc())
            .limit(KNOWN_BROWSERS)
        )
    ).all()
    here = device(row.user_agent)
    if not before or here in {device(one) for one in before}:
        return
    await notify(
        session,
        row.organization_id,
        "new_sign_in",
        [row.user_id],
        About(data={"browser": here[0], "system": here[1]}),
        group=str(row.id),
        now=now,
    )


# What nothing happens for: looked for every hour (`worker`)


async def look_for_waiting(session: AsyncSession, organization_id: UUID, now: datetime) -> None:
    """Finished interviews nobody has decided about, and data requests whose time runs out."""
    waiting = await session.execute(
        select(Application.job_id, func.count(Application.id.distinct()))
        .join(Interview, Interview.application_id == Application.id)
        .where(
            Application.hiring_status == "interview_completed",
            Interview.status == "evaluated",
            Interview.completed_at < now - DECIDE_AFTER,
        )
        .group_by(Application.job_id)
    )
    for job_id, count in waiting.all():
        job = await session.get_one(Job, job_id)
        if job.status not in ("open", "paused"):
            continue
        people = [job.recruiter_id, job.hiring_manager_id]
        await notify(
            session,
            organization_id,
            "decision_needed",
            people if any(people) else await administrators(session),
            About(job_id=job_id),
            group=str(job_id),
            count=count,
            not_since=now - DECIDE_AGAIN,
            now=now,
        )
    soon = await session.scalars(
        select(CandidateRequest).where(
            CandidateRequest.status.in_(("open", "in_progress")),
            CandidateRequest.kind.in_(DATA_REQUESTS),
            CandidateRequest.created_at < now - (ANSWER_WITHIN - REMIND_BEFORE),
        )
    )
    for request in soon.all():
        people = [person for person, _ in await _recruiters_of(session, request.candidate_id)]
        await notify(
            session,
            organization_id,
            "request_due",
            [*people, *await administrators(session)],
            About(
                candidate_id=request.candidate_id,
                data={
                    "request": request.kind,
                    "due": (request.created_at + ANSWER_WITHIN).date().isoformat(),
                },
            ),
            group=str(request.id),
            count=1,
            not_since=now - ONCE,
            now=now,
        )
