"""What is new for a candidate, in their portal (Q115; ADR-0152): the same news their emails bring,
for whoever missed one.

Nothing is stored for it but until when they looked: each line is read from what happened itself,
so it can't say more, or anything else, than the page it leads to. A line never says what was
decided or answered."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.models import (
    Application,
    CandidateAccount,
    CandidateMessage,
    CandidateRequest,
    CandidateUpdateMark,
    HelpRequest,
    Interview,
    Invitation,
    Job,
)
from hirevion_core.reports import visible

UpdateKind = Literal[
    "invited",
    "reminded",
    "changed",
    "booked",
    "cancelled",
    "email",
    "help_answered",
    "request_answered",
    "report",
]
LASTS = timedelta(days=60)
AT_MOST = 20
_ABOUT: dict[str, UpdateKind] = {
    "invitation": "invited",
    "reminder": "reminded",
    "reschedule": "changed",
    "cancellation": "cancelled",
    "booking": "booked",
}


@dataclass(frozen=True, slots=True)
class Update:
    kind: UpdateKind
    at: datetime
    job_title: str | None
    interview_id: UUID | None
    new: bool


def _of_invitation(kind: str, contents: dict[str, Any]) -> UpdateKind:
    if kind == "booking" and contents.get("change") == "cancelled":
        return "cancelled"
    return _ABOUT.get(kind, "changed")


async def updates(
    session: AsyncSession, account: CandidateAccount, *, now: datetime
) -> list[Update]:
    """The latest first. `new` is what came since they last looked."""
    mark = await session.get(CandidateUpdateMark, account.id)
    since, who = now - LASTS, account.candidate_id
    found: list[tuple[UpdateKind, datetime, str | None, UUID | None]] = []

    for kind, contents, at, interview_id, title in await session.execute(
        select(
            Invitation.kind,
            Invitation.contents,
            Invitation.created_at,
            Invitation.interview_id,
            Job.title,
        )
        .join(Interview, Interview.id == Invitation.interview_id)
        .join(Job, Job.id == Interview.job_id)
        .where(Interview.candidate_id == who, Invitation.created_at > since)
        .order_by(Invitation.created_at.desc())
        .limit(AT_MOST)
    ):
        found.append((_of_invitation(kind, contents), at, title, interview_id))

    sent_at = func.coalesce(CandidateMessage.send_at, CandidateMessage.created_at)
    for at, title in await session.execute(
        select(sent_at, Job.title)
        .join(Application, Application.id == CandidateMessage.application_id)
        .join(Job, Job.id == Application.job_id)
        .where(
            CandidateMessage.candidate_id == who,
            CandidateMessage.status == "queued",
            sent_at > since,
        )
        .order_by(sent_at.desc())
        .limit(AT_MOST)
    ):
        found.append(("email", at, title, None))

    for at, interview_id, title in await session.execute(
        select(HelpRequest.answered_at, HelpRequest.interview_id, Job.title)
        .join(Interview, Interview.id == HelpRequest.interview_id)
        .join(Job, Job.id == Interview.job_id)
        .where(Interview.candidate_id == who, HelpRequest.answered_at > since)
        .order_by(HelpRequest.answered_at.desc())
        .limit(AT_MOST)
    ):
        if at is not None:
            found.append(("help_answered", at, title, interview_id))

    for at in await session.scalars(
        select(CandidateRequest.handled_at)
        .where(
            CandidateRequest.account_id == account.id,
            CandidateRequest.status.in_(("resolved", "declined")),
            CandidateRequest.handled_at > since,
        )
        .order_by(CandidateRequest.handled_at.desc())
        .limit(AT_MOST)
    ):
        if at is not None:
            found.append(("request_answered", at, None, None))

    for interview, job, report in await visible.released_reports(session, who):
        if report.approved_at is not None and report.approved_at > since:
            found.append(("report", report.approved_at, job.title, interview.id))

    found.sort(key=lambda one: one[1], reverse=True)
    return [
        Update(kind, at, title, interview_id, new=mark is None or at > mark.seen_at)
        for kind, at, title, interview_id in found[:AT_MOST]
    ]


async def seen(
    session: AsyncSession, account: CandidateAccount, until: datetime, *, now: datetime
) -> None:
    """They looked at what came until then. It only moves forward, and never past now."""
    at = min(until, now)
    statement = insert(CandidateUpdateMark).values(
        organization_id=account.organization_id, account_id=account.id, seen_at=at
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[CandidateUpdateMark.account_id],
            set_={"seen_at": func.greatest(CandidateUpdateMark.seen_at, at)},
        )
    )
