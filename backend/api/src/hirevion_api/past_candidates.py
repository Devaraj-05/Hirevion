"""Past candidates for a new job (audit Q102; ADR-0144): the search and writing to them, and in the
portal the candidate's own say: being kept for future jobs, and the invitations they got."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from hirevion_api.access.deps import idempotency_scope, own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.deps import client_ip, get_db
from hirevion_api.idempotency import Idempotency, idempotency
from hirevion_api.jobs.routes import reference
from hirevion_api.portal.deps import CurrentCandidate
from hirevion_api.ratelimit import enforce
from hirevion_api.review.schemas import HiringStatus
from hirevion_api.routing import api_router
from hirevion_core.access.audit import record
from hirevion_core.access.scope import resource_scope
from hirevion_core.candidates import future_jobs, past
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.jobs import jobs
from hirevion_core.mail.settings import MailSettings
from hirevion_core.messages.fields import BODY_MAX, SUBJECT_MAX
from hirevion_core.models import CandidateAccount, PastCandidateContact
from hirevion_core.ratelimit import RateRule

router = api_router(tags=["candidates"])
portal_router = api_router(tags=["portal"])

Manages = Annotated[Principal, requires("candidates.manage")]
Idempotent = Annotated[Idempotency, Depends(idempotency)]
CHANGES_BY_ACCOUNT = RateRule("portal-future-jobs", 30, 3600, fail_closed=True)


class PastReason(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    skill: str
    required: bool
    status: Literal["match", "partial"]
    level: str | None
    months: int
    quote: str | None


class PastApplication(BaseModel):
    """What they applied for before, as a fact: it is no part of the match."""

    application_id: UUID
    job_id: UUID
    job_reference: str
    job_title: str
    decision: HiringStatus
    applied_at: datetime


class PastMatch(BaseModel):
    candidate_id: UUID
    name: str
    headline: str | None
    location: str | None
    score: int
    """As the ranking's: 70 means the same in both."""
    match_category: str
    judged: float | None
    """The share of what the job asks for that could be judged without the AI."""
    eligibility: Literal["pass", "fail", "needs_review"]
    gates: list[str]
    reasons: list[PastReason]
    missing: list[str]
    relevant_months: int | None
    last_contact: datetime | None
    kept_until: datetime
    earlier: list[PastApplication]
    contact: Literal["waiting", "accepted", "declined", "added"] | None
    can_email: bool
    can_invite: bool


class PastLetter(BaseModel):
    """The email, with the same fields as any message (`{{first_name}}`, `{{job}}`, …)."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    subject: str = Field(min_length=1, max_length=2 * SUBJECT_MAX)
    body: str = Field(min_length=1, max_length=2 * BODY_MAX)


class PastMatches(BaseModel):
    items: list[PastMatch]
    total: int
    """Everybody who agreed to be kept for future jobs and isn't in this one."""
    compared: int
    invite_letter: PastLetter
    add_letter: PastLetter


class PastContactRequest(PastLetter):
    candidate_id: UUID


class PastContactResponse(BaseModel):
    candidate_id: UUID
    application_id: UUID | None
    status: Literal["waiting", "accepted", "declined", "added"]


@router.get("/jobs/{job_id}/past-candidates")
async def find_past_candidates(
    job_id: UUID,
    request: Request,
    principal: Manages,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> PastMatches:
    """People who applied to the organisation before, agreed to be kept for future jobs, and fit
    this one best. Those who didn't agree, or whose time is over, aren't counted either."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        job = await jobs.require_in_scope(session, job_id, scope)
        found = await past.find(session, principal.organization_id, scope, job, limit=limit)
        await record(
            session,
            principal.actor(request),
            "past_candidates.searched",
            "job",
            job_id,
            details={"shown": len(found.people)},
        )
        return PastMatches(
            items=[_match(match) for match in found.people],
            total=found.total,
            compared=found.compared,
            invite_letter=PastLetter.model_validate(past.LETTERS["invited"]),
            add_letter=PastLetter.model_validate(past.LETTERS["added"]),
        )


def _match(match: past.Match) -> PastMatch:
    return PastMatch(
        candidate_id=match.candidate.id,
        name=match.candidate.name,
        headline=match.candidate.headline,
        location=match.candidate.location,
        score=match.score,
        match_category=match.match_category,
        judged=match.judged,
        eligibility=match.eligibility,  # type: ignore[arg-type]
        gates=match.gates,
        reasons=[PastReason.model_validate(reason) for reason in match.reasons],
        missing=match.missing,
        relevant_months=match.relevant_months,
        last_contact=match.last_contact,
        kept_until=match.kept_until,
        earlier=[
            PastApplication(
                application_id=row.application_id,
                job_id=row.job_id,
                job_reference=reference(row.job_number),
                job_title=row.job_title,
                decision=row.hiring_status,  # type: ignore[arg-type]
                applied_at=row.applied_at,
            )
            for row in match.earlier
        ],
        contact=match.contact,
        can_email=match.can_email,
        can_invite=match.can_email and match.has_account,
    )


def _settings(request: Request) -> tuple[IdentitySettings, MailSettings]:
    return request.app.state.identity, request.app.state.mail


@router.post("/jobs/{job_id}/past-candidates/invite")
async def invite_past_candidate(
    job_id: UUID,
    body: PastContactRequest,
    request: Request,
    principal: Manages,
    idempotent: Idempotent,
) -> PastContactResponse:
    """Sends the email and asks them, in the portal, whether they want to apply. There is no
    application until they say yes."""
    identity, mail = _settings(request)
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        job = await jobs.require_in_scope(session, job_id, scope)

        async def create() -> PastContactResponse:
            row = await past.invite(
                session,
                principal.actor(request),
                job,
                body.candidate_id,
                past.Letter(body.subject, body.body),
                settings=identity,
                mail=mail,
            )
            return _contact(row)

        return await idempotent.run(
            session, principal.organization_id, idempotency_scope(principal), create
        )


@router.post("/jobs/{job_id}/past-candidates/add")
async def add_past_candidate(
    job_id: UUID,
    body: PastContactRequest,
    request: Request,
    principal: Manages,
    idempotent: Idempotent,
) -> PastContactResponse:
    """Makes their application for this job, from "past candidates", and sends the email that says
    so. Neither happens without the other."""
    identity, mail = _settings(request)
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        job = await jobs.require_in_scope(session, job_id, scope)

        async def create() -> PastContactResponse:
            row = await past.add(
                session,
                principal.actor(request),
                scope,
                job,
                body.candidate_id,
                past.Letter(body.subject, body.body),
                settings=identity,
                mail=mail,
            )
            return _contact(row)

        return await idempotent.run(
            session, principal.organization_id, idempotency_scope(principal), create
        )


def _contact(row: PastCandidateContact) -> PastContactResponse:
    return PastContactResponse(
        candidate_id=row.candidate_id,
        application_id=row.application_id,
        status=row.status,  # type: ignore[arg-type]
    )


# The candidate's side


class FutureJobInvitation(BaseModel):
    id: UUID
    job_title: str
    location: str | None
    asked_at: datetime


class FutureJobsResponse(BaseModel):
    kept: bool
    given_at: datetime | None
    keep_until: datetime | None
    wording: str
    """What they agreed to, or would agree to now."""
    notice_version: str
    invitations: list[FutureJobInvitation]


class FutureJobsAgreement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notice_version: str = Field(max_length=100)
    """Of the words they read: refused when those have changed."""


class FutureJobsReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accept: bool


async def _state(request: Request, context: CurrentCandidate) -> FutureJobsResponse:
    now = datetime.now(UTC)
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        row = await future_jobs.standing(
            session, account.organization_id, account.candidate_id, now
        )
        words, _ = await future_jobs.wording(session, account.organization_id, account.locale, now)
        asked = await past.invitations(session, account) if row is not None else []
        return FutureJobsResponse(
            kept=row is not None,
            given_at=row.given_at if row else None,
            keep_until=row.keep_until if row else None,
            wording=row.wording if row else words,
            notice_version=future_jobs.NOTICE_VERSION,
            invitations=[
                FutureJobInvitation(
                    id=item.contact.id,
                    job_title=item.job.title,
                    location=item.job.location,
                    asked_at=item.contact.created_at,
                )
                for item in asked
            ],
        )


@portal_router.get("/portal/future-jobs")
async def get_portal_future_jobs(request: Request, context: CurrentCandidate) -> FutureJobsResponse:
    """Whether the candidate agreed to be kept for future jobs, and the jobs they were asked
    about."""
    return await _state(request, context)


@portal_router.put("/portal/future-jobs")
async def agree_to_future_jobs(
    body: FutureJobsAgreement, request: Request, response: Response, context: CurrentCandidate
) -> FutureJobsResponse:
    """The candidate agrees, or agrees again for a further period."""
    await enforce(request, response, CHANGES_BY_ACCOUNT, str(context.account_id))
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await future_jobs.agree(
            session,
            account,
            notice_version=body.notice_version,
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    return await _state(request, context)


@portal_router.delete("/portal/future-jobs")
async def take_back_future_jobs(
    request: Request, response: Response, context: CurrentCandidate
) -> FutureJobsResponse:
    """The candidate takes it back: they are out of the search at once, and open invitations are
    closed."""
    await enforce(request, response, CHANGES_BY_ACCOUNT, str(context.account_id))
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await future_jobs.take_back(
            session,
            account,
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    return await _state(request, context)


@portal_router.post("/portal/future-jobs/invitations/{invitation_id}/reply")
async def reply_to_invitation(
    invitation_id: UUID,
    body: FutureJobsReply,
    request: Request,
    response: Response,
    context: CurrentCandidate,
) -> FutureJobsResponse:
    """Yes applies with the resume the company has; no closes the invitation."""
    await enforce(request, response, CHANGES_BY_ACCOUNT, str(context.account_id))
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await past.reply(
            session,
            account,
            invitation_id,
            body.accept,
            ip=client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    return await _state(request, context)
