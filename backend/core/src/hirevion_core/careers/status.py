"""How a person's applications stand, as the candidate portal tells them; and what they sent, as
the recruiter reads it.

The portal says where things are, never what anyone thinks: no score, no rank, no round, and no
decision. A decision is told by the person who made it, in a message (ADR-0121); once that message
has gone out, the portal points to it. Until then a decided application reads like any other that
is being looked at.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.models import (
    Application,
    CandidateAccount,
    CandidateMessage,
    CareersApplication,
    Interview,
    Job,
    MessageBatch,
)

ApplicationState = Literal["received", "in_review", "interview", "answered"]


@dataclass(frozen=True, slots=True)
class PortalApplication:
    id: UUID
    job_title: str
    applied_at: datetime
    updated_at: datetime
    """When they last sent something for it."""
    state: ApplicationState
    job_open: bool
    future_jobs: bool


async def portal_applications(
    session: AsyncSession, account: CandidateAccount
) -> list[PortalApplication]:
    """What the candidate sent from a careers page themselves, newest first."""
    sent = (
        select(
            CareersApplication.application_id.label("application_id"),
            func.min(CareersApplication.confirmed_at).label("first"),
            func.max(CareersApplication.confirmed_at).label("last"),
            func.bool_or(CareersApplication.future_jobs).label("future"),
        )
        .where(
            CareersApplication.candidate_id == account.candidate_id,
            CareersApplication.application_id.is_not(None),
        )
        .group_by(CareersApplication.application_id)
        .subquery()
    )
    told = exists().where(
        CandidateMessage.application_id == Application.id,
        CandidateMessage.batch_id == MessageBatch.id,
        CandidateMessage.status == "queued",
        MessageBatch.purpose.in_(("selected", "rejected")),
    )
    # Being invited is something they know: it is in their interviews.
    invited = exists().where(
        Interview.application_id == Application.id, Interview.status != "scheduled"
    )
    rows = await session.execute(
        select(Application, Job, sent.c.first, sent.c.last, sent.c.future, told, invited)
        .join(sent, sent.c.application_id == Application.id)
        .join(Job, Job.id == Application.job_id)
        .order_by(sent.c.last.desc(), Application.id.desc())
    )
    return [
        PortalApplication(
            id=application.id,
            job_title=job.title,
            applied_at=first,
            updated_at=last,
            state=_state(application, told=has_answer, invited=has_interview),
            job_open=job.status == "open",
            future_jobs=bool(future),
        )
        for application, job, first, last, future, has_answer, has_interview in rows.all()
    ]


def _state(application: Application, *, told: bool, invited: bool) -> ApplicationState:
    if told:
        return "answered"
    if invited:
        return "interview"
    return "received" if application.stage in ("uploaded", "parsed") else "in_review"


@dataclass(frozen=True, slots=True)
class SentForm:
    """One time a person sent the form for a job, for the recruiter."""

    id: UUID
    sent_at: datetime
    confirmed_at: datetime
    repeated: bool
    name: str
    email: str
    phone: str | None
    filename: str | None
    answers: list[dict[str, Any]]
    future_jobs: bool


async def sent_forms(session: AsyncSession, application_id: UUID) -> list[SentForm]:
    """What was sent for one application, newest first. The caller has checked that the reader
    may see the application."""
    rows = await session.scalars(
        select(CareersApplication)
        .where(CareersApplication.application_id == application_id)
        .order_by(CareersApplication.confirmed_at.desc(), CareersApplication.id.desc())
    )
    return [
        SentForm(
            id=row.id,
            sent_at=row.created_at,
            confirmed_at=row.confirmed_at or row.created_at,
            repeated=row.status == "repeated",
            name=row.name,
            email=row.email,
            phone=row.phone,
            filename=row.filename,
            answers=list(row.answers),
            future_jobs=row.future_jobs,
        )
        for row in rows.all()
    ]
