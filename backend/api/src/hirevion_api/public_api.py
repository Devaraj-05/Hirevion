"""The public REST API (D6-1 SP-20; PRD §76; ADR-0063; `docs/api/public-api.md`).

- **Authentication:** `Authorization: Bearer hv_…`, an organisation API key. A missing or dead
  key is 401 (`WWW-Authenticate: Bearer`); a key without the route's scope is 403
  `insufficient-scope`.
- **Rate limit:** `PUBLIC_RATE` per key per minute, with the `RateLimit` headers; 429 past it.
- **Data:** the key's organisation only (row-level security), read-only: jobs, applications,
  interviews and interview results.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import Depends, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy import select

from hirevion_api.deps import get_db
from hirevion_api.evaluation.schemas import WithheldReason
from hirevion_api.pagination import Page, PageParams, page_params, paginate
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce
from hirevion_api.routing import api_router
from hirevion_core.api_keys import KeyPrincipal, authenticate
from hirevion_core.hiring.scores import latest_evaluation, score_view
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.models import Application, Candidate, Interview, Job
from hirevion_core.ratelimit import RateRule

router = api_router(tags=["public"])

PUBLIC_RATE = RateRule("apikey", limit=600, period_seconds=60)
Params = Annotated[PageParams, Depends(page_params)]
Scope = Literal["jobs:read", "candidates:read", "interviews:read", "results:read"]


def key_with(scope: Scope) -> Callable[[Request, Response], Awaitable[KeyPrincipal]]:
    """A dependency: the calling key, if live and holding `scope`; rate-limited per key."""

    async def dependency(request: Request, response: Response) -> KeyPrincipal:
        header = request.headers.get("authorization", "")
        presented = header[7:].strip() if header[:7].lower() == "bearer " else ""
        principal = None
        if presented:
            async with get_db(request).tenant(PLATFORM_ORGANIZATION_ID) as session:
                principal = await authenticate(session, presented)
        if principal is None:
            raise ProblemError(
                401,
                "invalid-api-key",
                "Invalid API key",
                "Send a live organisation API key as `Authorization: Bearer hv_…`.",
                headers={"WWW-Authenticate": 'Bearer realm="hirevion"'},
            )
        await enforce(request, response, PUBLIC_RATE, f"key:{principal.key_id}")
        # Kept for problem answers (this 403, the route's 404s), which the handler adds them to.
        request.state.rate_headers = {
            k: v for k, v in response.headers.items() if k.lower().startswith("ratelimit")
        }
        if scope not in principal.scopes:
            raise ProblemError(
                403,
                "insufficient-scope",
                "Insufficient scope",
                f"This key lacks `{scope}`.",
            )
        request.state.api_key = principal
        return principal

    return dependency


def _tenant(request: Request, principal: KeyPrincipal) -> Any:
    return get_db(request).tenant(principal.organization_id)


class PublicJob(BaseModel):
    id: UUID
    number: int
    title: str
    status: str
    location: str | None
    work_model: str | None
    employment_type: str
    created_at: datetime
    updated_at: datetime


class PublicCandidate(BaseModel):
    id: UUID
    name: str
    email: str | None


class PublicApplication(BaseModel):
    id: UUID
    job_id: UUID
    candidate: PublicCandidate
    stage: str
    hiring_status: str
    rank: int | None
    source: str
    created_at: datetime
    updated_at: datetime


class PublicInterview(BaseModel):
    id: UUID
    number: int
    job_id: UUID
    application_id: UUID
    candidate_id: UUID
    status: str
    starts_at: datetime
    expires_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class SkillScore(BaseModel):
    skill: str
    score: float | None


class PublicResult(BaseModel):
    interview_id: UUID
    evaluation_id: UUID
    overall_score: float | None
    withheld_reason: WithheldReason | None = None
    """Why `overall_score` is null: too little of the interview was assessed to give one. It
    doesn't mean 0."""
    communication_score: float | None
    skills: list[SkillScore]
    completed_at: datetime | None


@router.get("/public/jobs")
async def public_jobs(
    request: Request,
    principal: Annotated[KeyPrincipal, Depends(key_with("jobs:read"))],
    params: Params,
    status: Annotated[str | None, Query(max_length=20)] = None,
) -> Page[PublicJob]:
    """The organisation's jobs, newest first."""
    query = select(Job)
    if status:
        query = query.where(Job.status == status)
    async with _tenant(request, principal) as session:
        rows, cursor = await paginate(
            session, query, [Job.created_at, Job.id], params, descending=True
        )
    return Page(
        items=[PublicJob.model_validate(row, from_attributes=True) for row in rows],
        next_cursor=cursor,
    )


@router.get("/public/jobs/{job_id}/applications")
async def public_applications(
    job_id: UUID,
    request: Request,
    principal: Annotated[KeyPrincipal, Depends(key_with("candidates:read"))],
    params: Params,
) -> Page[PublicApplication]:
    """A job's applications with their candidate, newest first."""
    async with _tenant(request, principal) as session:
        if await session.get(Job, job_id) is None:
            raise ProblemError(404, "job-not-found", "No such job")
        rows, cursor = await paginate(
            session,
            select(Application).where(Application.job_id == job_id),
            [Application.created_at, Application.id],
            params,
            descending=True,
        )
        ids = {row.candidate_id for row in rows}
        people = {
            c.id: c
            for c in (await session.scalars(select(Candidate).where(Candidate.id.in_(ids)))).all()
        }
    items = [
        PublicApplication(
            id=row.id,
            job_id=row.job_id,
            candidate=PublicCandidate(
                id=row.candidate_id,
                name=people[row.candidate_id].name,
                email=people[row.candidate_id].email,
            ),
            stage=row.stage,
            hiring_status=row.hiring_status,
            rank=row.rank,
            source=row.source,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
        for row in rows
        if row.candidate_id in people
    ]
    return Page(items=items, next_cursor=cursor)


@router.get("/public/interviews")
async def public_interviews(
    request: Request,
    principal: Annotated[KeyPrincipal, Depends(key_with("interviews:read"))],
    params: Params,
    job_id: UUID | None = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
) -> Page[PublicInterview]:
    """The organisation's interviews, newest first."""
    query = select(Interview)
    if job_id is not None:
        query = query.where(Interview.job_id == job_id)
    if status:
        query = query.where(Interview.status == status)
    async with _tenant(request, principal) as session:
        rows, cursor = await paginate(
            session, query, [Interview.created_at, Interview.id], params, descending=True
        )
    return Page(
        items=[PublicInterview.model_validate(row, from_attributes=True) for row in rows],
        next_cursor=cursor,
    )


@router.get("/public/interviews/{interview_id}/result")
async def public_result(
    interview_id: UUID,
    request: Request,
    principal: Annotated[KeyPrincipal, Depends(key_with("results:read"))],
) -> PublicResult:
    """The interview's own evaluation once ready, with the people's score changes laid over it,
    as the portal and reports show it; 404 `result-not-ready` until then."""
    async with _tenant(request, principal) as session:
        interview = await session.get(Interview, interview_id)
        if interview is None:
            raise ProblemError(404, "interview-not-found", "No such interview")
        evaluation = await latest_evaluation(session, interview_id)
        if evaluation is None:
            raise ProblemError(
                404, "result-not-ready", "No result yet", "The evaluation isn't done."
            )
        view = await score_view(session, interview, evaluation=evaluation)
    return PublicResult(
        interview_id=interview_id,
        evaluation_id=view.evaluation_id,
        overall_score=view.overall.value,
        withheld_reason=view.withheld_reason,  # type: ignore[arg-type]
        communication_score=view.communication.value,
        skills=[SkillScore(skill=name, score=score.value) for name, score in view.skills.items()],
        completed_at=evaluation.completed_at,
    )
