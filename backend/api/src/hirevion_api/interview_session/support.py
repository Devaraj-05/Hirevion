"""Support tools (SP-23, ADR-0174): a candidate reports a technical problem from the desktop app
or the browser version, and the people who manage the interview see its technical history."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from hirevion_api.access.deps import own_tenant, scoped_interview
from hirevion_api.authz import Principal, requires
from hirevion_api.candidate_auth.deps import InterviewSession, where
from hirevion_api.deps import get_db
from hirevion_api.interview_session.routes import interview_clock
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce, rate_limited
from hirevion_api.routing import api_router
from hirevion_core.access.scope import resource_scope
from hirevion_core.interviews.lifecycle import By
from hirevion_core.models import Interview, ProblemReport, User
from hirevion_core.models.support import LOG_CHARACTERS
from hirevion_core.ratelimit import RateRule
from hirevion_core.support import diagnostics, reports

candidate_router = api_router(tags=["interview-session"])
team_router = api_router(tags=["interviews"])

Manages = Annotated[Principal, requires(reports.READS)]

SENT_BY_IP = RateRule("iv-problem-ip", 60, 600)
SENT_BY_INTERVIEW = RateRule("iv-problem", 5, 600)

Client = Literal["app", "browser"]
Area = Literal["interview", "checks", "app", "agent", "recording", "phone", "ai", "help", "report"]


class ProblemReportBody(BaseModel):
    agreed_to: str = Field(
        max_length=20, description="The version of the words the candidate agreed to."
    )
    client: Client
    app_version: str = Field(max_length=40)
    os: str = Field(max_length=200)
    note: str = Field(default="", max_length=reports.NOTE_MAX)
    log: str = Field(
        default="",
        max_length=LOG_CHARACTERS,
        description="The app's log exactly as the candidate saw it before agreeing.",
    )


class ProblemReportSent(BaseModel):
    reference: str
    """What the candidate can quote, on the phone or in an email."""
    kept_until: datetime


class TechnicalEntry(BaseModel):
    at: datetime
    until: datetime | None
    area: Area
    what: str
    details: dict[str, Any]


class TrackState(BaseModel):
    track: str
    status: str | None
    arrived: int
    waiting: int
    most_attempts: int
    gaps: int


class AiCallsState(BaseModel):
    purpose: str
    calls: int
    failed: int
    usual_ms: int
    slowest_ms: int


class ProblemReportView(BaseModel):
    id: UUID
    reference: str
    sent_at: datetime
    kept_until: datetime
    client: Client
    app_version: str
    os: str
    note: str
    log_characters: int
    shortened: bool
    closed_at: datetime | None
    closed_by: str | None
    """The name of the person who closed it."""


class DiagnosticsResponse(BaseModel):
    interview_id: UUID
    reference: str
    status: str
    started_at: datetime | None
    ended_at: datetime | None
    client: Client | None
    app_version: str | None
    os: str | None
    interruptions: int
    reconnects: int
    history: list[TechnicalEntry]
    shortened: bool
    tracks: list[TrackState]
    ai: list[AiCallsState]
    reports: list[ProblemReportView]


class ProblemLog(BaseModel):
    log: str


def _report(interview: Interview, row: ProblemReport, names: dict[UUID, str]) -> ProblemReportView:
    return ProblemReportView(
        id=row.id,
        reference=reports.reference_of(interview, row),
        sent_at=row.created_at,
        kept_until=reports.kept_until(row),
        client=row.client,  # type: ignore[arg-type]
        app_version=row.app_version,
        os=row.os,
        note=row.note,
        log_characters=len(row.log),
        shortened=row.shortened,
        closed_at=row.closed_at,
        closed_by=names.get(row.closed_by) if row.closed_by else None,
    )


@candidate_router.post(
    "/interviews/{interview_id}/problem-reports",
    status_code=201,
    dependencies=[Depends(rate_limited(SENT_BY_IP))],
)
async def report_a_problem(
    interview_id: UUID,
    body: ProblemReportBody,
    request: Request,
    response: Response,
    principal: InterviewSession,
) -> ProblemReportSent:
    """Sends a technical problem to the hiring team, with the app's log, once the candidate has
    seen it and agreed. It has no part in how the interview is judged."""
    await enforce(request, response, SENT_BY_INTERVIEW, str(interview_id))
    place = where(request)
    by = By("candidate", str(principal.account_id), place["ip"], place["user_agent"])
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await session.get(Interview, interview_id)
        if interview is None:
            raise ProblemError(404, "interview-not-found", "No such interview")
        sent = await reports.send(
            session, interview, **body.model_dump(), by=by, now=interview_clock(request)()
        )
        return ProblemReportSent(
            reference=reports.reference_of(interview, sent), kept_until=reports.kept_until(sent)
        )


@team_router.get("/interviews/{interview_id}/diagnostics")
async def interview_diagnostics(
    interview_id: UUID, request: Request, principal: Manages
) -> DiagnosticsResponse:
    """The interview's technical history: checks, connection, recording, phone camera, AI
    services and help, with the problems the candidate reported. Nothing about their answers."""
    async with own_tenant(request, principal) as session:
        interview = await scoped_interview(session, principal, interview_id, changes=True)
        found = await diagnostics.of_interview(session, interview, now=interview_clock(request)())
        closers = {row.closed_by for row in found.reports if row.closed_by}
        names = {
            user.id: user.name
            for user in await session.scalars(select(User).where(User.id.in_(closers)))
        }
        return DiagnosticsResponse(
            interview_id=found.interview_id,
            reference=found.reference,
            status=found.status,
            started_at=found.started_at,
            ended_at=found.ended_at,
            client=found.client,  # type: ignore[arg-type]
            app_version=found.app_version,
            os=found.os,
            interruptions=found.interruptions,
            reconnects=found.reconnects,
            history=[
                TechnicalEntry.model_validate(entry, from_attributes=True)
                for entry in found.history
            ],
            shortened=found.shortened,
            tracks=[
                TrackState.model_validate(track, from_attributes=True) for track in found.tracks
            ],
            ai=[AiCallsState.model_validate(calls, from_attributes=True) for calls in found.ai],
            reports=[_report(interview, row, names) for row in found.reports],
        )


@team_router.get("/interviews/{interview_id}/diagnostics/file", response_class=Response)
async def diagnostics_file(interview_id: UUID, request: Request, principal: Manages) -> Response:
    """The same as a file for Hirevion's support: without the candidate's name or what they
    wrote, with the logs they agreed to send. Downloading it is on record."""
    async with own_tenant(request, principal) as session:
        interview = await scoped_interview(session, principal, interview_id, changes=True)
        found = await diagnostics.of_interview(session, interview, now=interview_clock(request)())
        if found.reports:
            await reports.log_read(session, principal.actor(request), interview.id, found.reports)
        content = json.dumps(diagnostics.for_support(found), default=_written, indent=2)
        return Response(
            content,
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="{found.reference}-technical.json"',
                "Cache-Control": "no-store",
            },
        )


def _written(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"{type(value).__name__} has no place in the file")


@team_router.get("/problem-reports/{report_id}/log")
async def problem_log(
    report_id: UUID, request: Request, response: Response, principal: Manages
) -> ProblemLog:
    """The app's log as the candidate saw it. Who opened it is on record."""
    response.headers["Cache-Control"] = "no-store"
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        row, _ = await reports.get(session, report_id, scope)
        return ProblemLog(log=await reports.read_log(session, principal.actor(request), row))


@team_router.post("/problem-reports/{report_id}/close")
async def close_problem_report(
    report_id: UUID, request: Request, principal: Manages
) -> ProblemReportView:
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        row, interview = await reports.get(session, report_id, scope, lock=True)
        now = interview_clock(request)()
        await reports.close(session, principal.actor(request), row, now=now)
        closer = await session.get(User, row.closed_by)
        return _report(interview, row, {closer.id: closer.name} if closer else {})
