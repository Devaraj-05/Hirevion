"""Live help (ADR-0116): the candidate's side, called by the desktop with its interview-session
token, and the hiring team's, called by the web app.

The team's list is asked for every few seconds by every open page, so it is one indexed query."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.candidate_auth.deps import InterviewSession, where
from hirevion_api.deps import get_db
from hirevion_api.interview_session.routes import conductor, interview_clock
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce, rate_limited
from hirevion_api.routing import api_router
from hirevion_core.access.errors import Conflict
from hirevion_core.access.scope import resource_scope
from hirevion_core.branding import brand
from hirevion_core.interview_session import live_help
from hirevion_core.interviews import assignment
from hirevion_core.interviews.lifecycle import By, reference
from hirevion_core.models import Candidate, HelpRequest, Interview, Job, Organization
from hirevion_core.ratelimit import RateRule

log = logging.getLogger(__name__)
candidate_router = api_router(tags=["interview-session"])
team_router = api_router(tags=["interviews"])

Manages = Annotated[Principal, requires(live_help.HELPS)]

HELP_BY_IP = RateRule("iv-help-ip", 600, 60)
ASKS_BY_INTERVIEW = RateRule("iv-help-ask", 6, 600)
WRITES_BY_INTERVIEW = RateRule("iv-help-write", 20, 300)
READS_BY_INTERVIEW = RateRule("iv-help-read", 60, 60)
REPLIES_BY_USER = RateRule("help-reply", 60, 60)

Reason = Literal["sound", "camera", "computer", "interview", "other"]
HelpStatus = Literal["waiting", "seen", "answered", "closed"]


class HelpAsk(BaseModel):
    reason: Reason
    note: str | None = Field(default=None, max_length=live_help.TEXT_MAX)
    pause: bool = True
    """Whether a running interview should wait."""


class HelpText(BaseModel):
    text: str = Field(min_length=1, max_length=live_help.TEXT_MAX)


class HelpWords(BaseModel):
    id: UUID
    sender: Literal["candidate", "team"]
    author: str | None
    """The name of the person of the hiring team who wrote it."""
    text: str
    sent_at: datetime


class CandidateHelp(BaseModel):
    id: UUID
    status: HelpStatus
    reason: Reason
    created_at: datetime
    messages: list[HelpWords]
    overdue: bool
    """Nobody has answered in time: show who else to write to."""
    waiting_until: datetime | None
    """The interview waits, its clock stopped, until then at most."""


class CandidateHelpResponse(BaseModel):
    help: CandidateHelp | None
    company: str
    support_email: str | None
    waiting_until: datetime | None


class WaitingHelp(BaseModel):
    id: UUID
    interview_id: UUID
    interview_reference: str
    candidate_name: str
    job_title: str
    reason: Reason
    created_at: datetime
    seen: bool
    waiting_until: datetime | None


class WaitingHelpList(BaseModel):
    items: list[WaitingHelp]


class TeamHelp(BaseModel):
    id: UUID
    interview_id: UUID
    interview_reference: str
    candidate_name: str
    job_id: UUID
    job_title: str
    interview_status: str
    """The interview's status now."""
    asked_when: Literal["before", "during", "after"]
    status: HelpStatus
    reason: Reason
    created_at: datetime
    closed_at: datetime | None
    closed_by: Literal["candidate", "team"] | None
    messages: list[HelpWords]
    waiting_until: datetime | None


def _words(found: live_help.Conversation) -> list[HelpWords]:
    return [
        HelpWords(
            id=message.row.id,
            sender=message.row.sender,  # type: ignore[arg-type]
            author=message.author,
            text=message.row.text,
            sent_at=message.row.created_at,
        )
        for message in found.messages
    ]


# The candidate.


async def _interview(session: AsyncSession, interview_id: UUID) -> Interview:
    interview = await session.get(Interview, interview_id)
    if interview is None:
        raise ProblemError(404, "interview-not-found", "No such interview")
    return interview


async def _candidate_answer(
    session: AsyncSession, interview: Interview, now: datetime
) -> CandidateHelpResponse:
    found = await live_help.candidate_view(session, interview)
    organization = await session.get_one(Organization, interview.organization_id)
    waiting = found.waiting_until if found is not None else None
    return CandidateHelpResponse(
        help=CandidateHelp(
            id=found.request.id,
            status=found.status,
            reason=found.request.reason,  # type: ignore[arg-type]
            created_at=found.request.created_at,
            messages=_words(found),
            overdue=live_help.overdue(found.request, now, live_help.load_help_settings()),
            waiting_until=waiting,
        )
        if found is not None
        else None,
        company=(await brand(session, organization.id)).name,
        support_email=organization.support_email,
        waiting_until=waiting,
    )


def _candidate(request: Request, principal: InterviewSession) -> By:
    place = where(request)
    return By("candidate", str(principal.account_id), place["ip"], place["user_agent"])


@candidate_router.post(
    "/interviews/{interview_id}/help",
    status_code=201,
    dependencies=[Depends(rate_limited(HELP_BY_IP))],
)
async def ask_for_help(
    interview_id: UUID,
    body: HelpAsk,
    request: Request,
    response: Response,
    principal: InterviewSession,
) -> CandidateHelpResponse:
    """Asks a person of the hiring team for help. They are told at once, and a running interview
    waits, its clock stopped, for as long as it may."""
    await enforce(request, response, ASKS_BY_INTERVIEW, str(interview_id))
    by, now = _candidate(request, principal), interview_clock(request)()
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _interview(session, interview_id)
        asked, _ = await live_help.ask(
            session,
            interview,
            reason=body.reason,
            note=body.note,
            by=by,
            settings=request.app.state.identity,
            now=now,
        )
        asked_id, running = asked.id, interview.status == "in_progress"
    # The team is told whether or not the interview can wait.
    waits = False
    if body.pause and running:
        try:
            waits = await conductor(request).wait_for_help(
                principal.organization_id, interview_id, by=by
            )
        except Conflict as error:
            log.warning("Interview %s couldn't wait for help: %s", interview_id, error.code)
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _interview(session, interview_id)
        if waits:
            await live_help.waited(session, asked_id)
        return await _candidate_answer(session, interview, now)


@candidate_router.get(
    "/interviews/{interview_id}/help", dependencies=[Depends(rate_limited(HELP_BY_IP))]
)
async def read_help(
    interview_id: UUID, request: Request, response: Response, principal: InterviewSession
) -> CandidateHelpResponse:
    """The candidate's latest request, whether someone has seen it, and what they wrote."""
    await enforce(request, response, READS_BY_INTERVIEW, str(interview_id))
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _interview(session, interview_id)
        return await _candidate_answer(session, interview, interview_clock(request)())


@candidate_router.post(
    "/interviews/{interview_id}/help/messages",
    status_code=201,
    dependencies=[Depends(rate_limited(HELP_BY_IP))],
)
async def write_to_the_team(
    interview_id: UUID,
    body: HelpText,
    request: Request,
    response: Response,
    principal: InterviewSession,
) -> CandidateHelpResponse:
    await enforce(request, response, WRITES_BY_INTERVIEW, str(interview_id))
    now = interview_clock(request)()
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _interview(session, interview_id)
        await live_help.candidate_writes(session, interview, body.text, now=now)
        return await _candidate_answer(session, interview, now)


@candidate_router.post(
    "/interviews/{interview_id}/help/close", dependencies=[Depends(rate_limited(HELP_BY_IP))]
)
async def no_more_help(
    interview_id: UUID, request: Request, principal: InterviewSession
) -> CandidateHelpResponse:
    """The candidate doesn't need help any more; a waiting interview carries on."""
    by, now = _candidate(request, principal), interview_clock(request)()
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _interview(session, interview_id)
        await live_help.candidate_closes(session, interview, by=by, now=now)
    await conductor(request).carry_on(principal.organization_id, interview_id, by=by)
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _interview(session, interview_id)
        return await _candidate_answer(session, interview, now)


@candidate_router.post(
    "/interviews/{interview_id}/help/continue", dependencies=[Depends(rate_limited(HELP_BY_IP))]
)
async def carry_on(
    interview_id: UUID, request: Request, principal: InterviewSession
) -> CandidateHelpResponse:
    """The candidate is ready to go on; the conversation stays open."""
    by = _candidate(request, principal)
    await conductor(request).carry_on(principal.organization_id, interview_id, by=by)
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _interview(session, interview_id)
        return await _candidate_answer(session, interview, interview_clock(request)())


# The hiring team.


async def _team_help(
    session: AsyncSession, interview: Interview, asked: HelpRequest | None = None
) -> list[TeamHelp]:
    """The one request, or every one of the interview's, newest first."""
    found = (
        await live_help.of_interview(session, interview)
        if asked is None
        else [await live_help.conversation(session, asked)]
    )
    candidate = await session.get_one(Candidate, interview.candidate_id)
    job = await session.get_one(Job, interview.job_id)
    return [_team_view(interview, candidate, job, one) for one in found]


def _team_view(
    interview: Interview, candidate: Candidate, job: Job, found: live_help.Conversation
) -> TeamHelp:
    asked = found.request
    return TeamHelp(
        id=asked.id,
        interview_id=interview.id,
        interview_reference=reference(interview.number),
        candidate_name=candidate.name,
        job_id=job.id,
        job_title=job.title,
        interview_status=interview.status,
        asked_when=live_help.asked_when(asked),
        status=found.status,
        reason=asked.reason,  # type: ignore[arg-type]
        created_at=asked.created_at,
        closed_at=asked.closed_at,
        closed_by=asked.closed_by,  # type: ignore[arg-type]
        messages=_words(found),
        waiting_until=found.waiting_until,
    )


@team_router.get("/help-requests/waiting")
async def waiting_for_help(request: Request, principal: Manages) -> WaitingHelpList:
    """Candidates who wait for a person, of the interviews this user may manage, oldest first."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        rows = await live_help.waiting_requests(session, scope, now=interview_clock(request)())
    return WaitingHelpList(
        items=[
            WaitingHelp(
                id=row.request.id,
                interview_id=row.interview.id,
                interview_reference=reference(row.interview.number),
                candidate_name=row.candidate,
                job_title=row.job,
                reason=row.request.reason,  # type: ignore[arg-type]
                created_at=row.request.created_at,
                seen=row.request.seen_at is not None,
                waiting_until=row.waiting_until,
            )
            for row in rows
        ]
    )


@team_router.get("/interviews/{interview_id}/help-requests")
async def interview_help_requests(
    interview_id: UUID, request: Request, principal: Manages
) -> list[TeamHelp]:
    """Every time the candidate asked for help about this interview, newest first."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        interview = await assignment.get_interview(session, interview_id, scope)
        return await _team_help(session, interview)


@team_router.get("/help-requests/{request_id}")
async def get_help_request(request_id: UUID, request: Request, principal: Manages) -> TeamHelp:
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        asked, interview = await live_help.get_request(session, request_id, scope)
        return (await _team_help(session, interview, asked))[0]


@team_router.post("/help-requests/{request_id}/seen")
async def see_help_request(request_id: UUID, request: Request, principal: Manages) -> TeamHelp:
    """Tells the candidate that someone is looking at it."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        asked, interview = await live_help.get_request(session, request_id, scope, lock=True)
        await live_help.see(
            session, principal.actor(request), asked, now=interview_clock(request)()
        )
        return (await _team_help(session, interview, asked))[0]


@team_router.post("/help-requests/{request_id}/messages", status_code=201)
async def reply_to_help_request(
    request_id: UUID, body: HelpText, request: Request, response: Response, principal: Manages
) -> TeamHelp:
    await enforce(request, response, REPLIES_BY_USER, str(principal.user_id))
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        asked, interview = await live_help.get_request(session, request_id, scope, lock=True)
        await live_help.reply(
            session, principal.actor(request), asked, body.text, now=interview_clock(request)()
        )
        return (await _team_help(session, interview, asked))[0]


@team_router.post("/help-requests/{request_id}/more-time")
async def give_more_time(request_id: UUID, request: Request, principal: Manages) -> TeamHelp:
    """The waiting interview waits five minutes longer, up to half an hour in all."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        asked, interview = await live_help.get_request(session, request_id, scope)
        interview_id = interview.id
        if asked.closed_at is not None:
            raise ProblemError(409, "help-closed", "This request is closed")
    added = await conductor(request).wait_longer(
        principal.organization_id, interview_id, by=By.user(principal.actor(request))
    )
    if not added:
        raise ProblemError(
            409, "help-no-more-time", "The interview isn't waiting, or can't wait any longer"
        )
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        asked, interview = await live_help.get_request(session, request_id, scope)
        return (await _team_help(session, interview, asked))[0]


@team_router.post("/help-requests/{request_id}/close")
async def close_help_request(request_id: UUID, request: Request, principal: Manages) -> TeamHelp:
    """It is dealt with. The candidate decides when their interview carries on."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        asked, interview = await live_help.get_request(session, request_id, scope, lock=True)
        await live_help.close(
            session, principal.actor(request), interview, asked, now=interview_clock(request)()
        )
        return (await _team_help(session, interview, asked))[0]
