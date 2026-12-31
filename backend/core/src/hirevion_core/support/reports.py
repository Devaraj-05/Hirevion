"""A candidate's report of a technical problem (SP-23, ADR-0174).

The app shows the candidate the very text it would send, with personal data already removed; they
agree, and it is sent. The server removes personal data once more, keeps the end of what is too
long, and gives them a reference to quote. The interview's hiring team is told and reads it.

It is support, not part of the interview: nothing here reaches a score, a report or the
proctoring. A report goes after `KEPT_DAYS`, or with its interview.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.access.scope import ResourceScope
from hirevion_core.audit import AuditEntry, AuditService
from hirevion_core.interviews import assignment
from hirevion_core.interviews.lifecycle import By, reference
from hirevion_core.logging import redact
from hirevion_core.models import Interview, ProblemReport
from hirevion_core.models.support import KEPT_DAYS
from hirevion_core.models.support import LOG_CHARACTERS as LOG_MAX
from hirevion_core.notifications.events import problem_reported

READS = "interviews.manage"
WORDS_VERSION = "1"
"""The words the candidate agrees to (`help.problem.agree` in the app's texts). A change to what
they say needs a new number in both places."""
NOTE_MAX = 1000
REPORTS_MAX = 20
"""What one interview keeps: more is somebody's script, not somebody's problem."""
_REFUSED = {code: None for code in range(32) if chr(code) not in "\n\t"}

_audit = AuditService()


def _clean(text: str) -> str:
    """Without control characters (Postgres refuses NUL) and without personal data."""
    return redact(text.translate(_REFUSED)).strip()


def reference_of(interview: Interview, report: ProblemReport) -> str:
    """What the candidate quotes: IV-0042-1."""
    return f"{reference(interview.number)}-{report.number}"


def kept_until(report: ProblemReport) -> datetime:
    return report.created_at + timedelta(days=KEPT_DAYS)


async def send(
    session: AsyncSession,
    interview: Interview,
    *,
    note: str,
    log: str,
    client: str,
    app_version: str,
    os: str,
    agreed_to: str,
    by: By,
    now: datetime,
) -> ProblemReport:
    if agreed_to != WORDS_VERSION:
        raise Invalid(
            "not-agreed", "Nothing is sent unless the candidate agrees", field="agreed_to"
        )
    if len(note.strip()) > NOTE_MAX:
        raise Invalid("note-too-long", f"Write at most {NOTE_MAX} characters", field="note")
    note, log = _clean(note), _clean(log)
    if not note and not log:
        raise Invalid("nothing-to-send", "Say what happened, or send the app's log", field="note")
    # One at a time per interview, so that two never get the same number.
    await session.refresh(interview, with_for_update=True)
    count, last = (
        await session.execute(
            select(func.count(), func.max(ProblemReport.number)).where(
                ProblemReport.interview_id == interview.id
            )
        )
    ).one()
    if count >= REPORTS_MAX:
        raise Conflict("too-many-reports", "This interview has enough reports already")
    report = ProblemReport(
        organization_id=interview.organization_id,
        interview_id=interview.id,
        created_at=now,
        number=(last or 0) + 1,
        interview_status=interview.status,
        client=client,
        app_version=_clean(app_version),
        os=_clean(os),
        note=note,
        # The end is what matters: that is when it went wrong.
        log=log[-LOG_MAX:],
        shortened=len(log) > LOG_MAX,
        agreed_to=agreed_to,
    )
    session.add(report)
    await session.flush()
    await _audit.append(
        session,
        interview.organization_id,
        AuditEntry(
            action="problem_report.sent",
            resource_type="interview",
            resource_id=str(interview.id),
            actor_type=by.type,
            actor_id=by.id,
            ip=by.ip,
            user_agent=by.user_agent,
            details={
                "report_id": str(report.id),
                "agreed_to": agreed_to,
                "characters": len(report.log),
            },
        ),
    )
    await problem_reported(session, interview, report.id, now=now)
    return report


async def of_interview(session: AsyncSession, interview_id: UUID) -> Sequence[ProblemReport]:
    """An interview's reports, newest first."""
    return (
        await session.scalars(
            select(ProblemReport)
            .where(ProblemReport.interview_id == interview_id)
            .order_by(ProblemReport.number.desc())
        )
    ).all()


async def get(
    session: AsyncSession, report_id: UUID, scope: ResourceScope, *, lock: bool = False
) -> tuple[ProblemReport, Interview]:
    """The report and its interview, for someone who reaches that interview."""
    report = await session.get(ProblemReport, report_id, with_for_update=lock or None)
    if report is None:
        raise NotFound("problem-report-not-found", "No such problem report")
    try:
        interview = await assignment.get_interview(session, report.interview_id, scope)
    except NotFound as error:
        raise NotFound("problem-report-not-found", "No such problem report") from error
    return report, interview


async def read_log(session: AsyncSession, actor: Actor, report: ProblemReport) -> str:
    """The app's log. Who read it is on record."""
    await log_read(session, actor, report.interview_id, [report])
    return report.log


async def log_read(
    session: AsyncSession, actor: Actor, interview_id: UUID, reports: Sequence[ProblemReport]
) -> None:
    await record(
        session,
        actor,
        "problem_report.log_viewed",
        "interview",
        interview_id,
        details={"report_ids": [str(report.id) for report in reports]},
    )


async def close(
    session: AsyncSession, actor: Actor, report: ProblemReport, *, now: datetime
) -> None:
    """Dealt with. Closing it again changes nothing."""
    if report.closed_at is not None:
        return
    report.closed_at, report.closed_by = now, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "problem_report.closed",
        "interview",
        report.interview_id,
        details={"report_id": str(report.id)},
    )
