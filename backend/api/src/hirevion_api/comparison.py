"""Two to four candidates of a job side by side (audit Q84), on screen and as CSV. The candidates
are in the address, so the page can be shared; whoever opens it sees what their own permissions
and reach allow."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant
from hirevion_api.access.viewing import audit_view
from hirevion_api.authz import Principal, requires
from hirevion_api.csv_export import csv_response
from hirevion_api.jobs.routes import reference
from hirevion_api.problems import ProblemError
from hirevion_api.review.schemas import HiringStatus, Recommendation
from hirevion_api.routing import api_router
from hirevion_core.access.audit import record
from hirevion_core.access.scope import resource_scope
from hirevion_core.jobs import jobs
from hirevion_core.reports import comparison

router = api_router(tags=["candidates"])

ViewsCandidates = Annotated[Principal, requires("candidates.view")]
# An export carries personal data out of the system: a recent password first.
Exports = Annotated[Principal, requires("candidates.view", step_up=True)]
Chosen = Annotated[
    list[UUID],
    Query(
        alias="application",
        max_length=comparison.MOST * 2,
        description="Two to four applications of the job, in the order to show them.",
    ),
]


class _Read(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ComparedScore(_Read):
    state: Literal["scored", "withheld", "not_measured", "waiting", "not_held", "hidden"]
    """Why there is no `value`, when there isn't: never read a missing one as zero."""
    value: float | None
    changed: bool


class ComparedMustHave(_Read):
    key: str
    label: str
    status: Literal["pass", "fail", "needs_review"]
    quote: str | None
    confirmed: bool


class ComparedResumeSkill(_Read):
    name: str
    required: bool
    status: str
    months: int | None
    quote: str | None


class ComparedResume(_Read):
    score: int
    category: str | None
    coverage: float | None
    eligibility: Literal["pass", "fail", "needs_review"] | None
    relevant_months: int | None
    must_haves: list[ComparedMustHave]
    skills: list[ComparedResumeSkill]
    strengths: list[str]
    concerns: list[str]


class ComparedQuote(_Read):
    text: str
    at_ms: int | None
    about: str | None


class ComparedFinding(_Read):
    text: str
    at_ms: int | None


class ComparedInterviewSkill(_Read):
    name: str
    required: bool
    score: ComparedScore
    questions: int
    not_answered: int


class ComparedCoding(_Read):
    state: Literal["not_asked", "waiting", "scored", "no_code", "interrupted", "hidden"]
    points: float | None
    questions: int
    worth_a_look: int


class ComparedIntegrity(_Read):
    watched: bool
    noted: int
    confirmed: int
    set_aside: int
    to_review: int


class ComparedInterview(_Read):
    interview_id: UUID
    reference: str
    status: str
    completed_at: datetime | None
    overall: ComparedScore
    withheld_reason: str | None
    coverage: float | None
    communication: ComparedScore
    skills: list[ComparedInterviewSkill]
    coding: ComparedCoding
    strengths: list[ComparedFinding]
    concerns: list[ComparedFinding]
    quotes: list[ComparedQuote]
    integrity: ComparedIntegrity | None
    recorded: bool


class ComparedPersonScore(_Read):
    author: str
    recommendation: Recommendation
    ratings: dict[str, int]
    reason: str
    at: datetime


class ComparedNote(_Read):
    author: str
    text: str
    at: datetime


class ComparedCandidate(_Read):
    application_id: UUID
    candidate_id: UUID
    name: str
    applied_at: datetime
    stage: str
    decision: HiringStatus
    round_name: str | None
    resume: ComparedResume | None
    interview: ComparedInterview | None
    interviews: int
    people: list[ComparedPersonScore]
    notes: list[ComparedNote]
    people_hidden: bool


class ComparedJob(BaseModel):
    id: UUID
    reference: str
    title: str


class ComparisonResponse(BaseModel):
    job: ComparedJob
    candidates: list[ComparedCandidate]
    sees_interviews: bool
    sees_integrity: bool
    can_export: bool


async def _compared(
    session: AsyncSession, principal: Principal, job_id: UUID, chosen: list[UUID]
) -> comparison.Comparison:
    scope = await resource_scope(session, principal.user_id)
    job = await jobs.require_in_scope(session, job_id, scope)
    return await comparison.compare(
        session, job, chosen, scope, principal.permissions, reader=principal.user_id
    )


@router.get("/jobs/{job_id}/comparison")
async def compare_candidates(
    job_id: UUID, request: Request, principal: ViewsCandidates, application: Chosen
) -> ComparisonResponse:
    """Scores, must-haves, strengths, concerns, quotes, checks and people's views of two to four
    candidates of the job, in the order asked for. Nothing says which one is better."""
    async with own_tenant(request, principal) as session:
        found = await _compared(session, principal, job_id, application)
        for person in found.candidates:
            if person.interview is not None:
                await audit_view(
                    request, session, principal, "comparison", "candidate", person.candidate_id
                )
        return ComparisonResponse(
            job=ComparedJob(
                id=found.job.id, reference=reference(found.job.number), title=found.job.title
            ),
            candidates=[ComparedCandidate.model_validate(person) for person in found.candidates],
            sees_interviews=found.sees_interviews,
            sees_integrity=found.sees_integrity,
            can_export="reports.export" in principal.permissions,
        )


@router.get("/jobs/{job_id}/comparison/export", response_class=Response)
async def export_comparison(
    job_id: UUID,
    request: Request,
    principal: Exports,
    application: Chosen,
    names: Annotated[bool, Query(description="False: Candidate 1, Candidate 2.")] = True,
) -> Response:
    """The comparison as CSV; it also needs `reports.export` and a recent password, and is
    audited."""
    if "reports.export" not in principal.permissions:
        raise ProblemError(403, "forbidden", "You don't have permission to do this")
    async with own_tenant(request, principal) as session:
        found = await _compared(session, principal, job_id, application)
        header, rows = comparison.table(found, names=names)
        await record(
            session,
            principal.actor(request),
            "comparison.exported",
            "job",
            job_id,
            details={"applications": [str(p.application_id) for p in found.candidates]},
        )
        name = reference(found.job.number)
    return csv_response(f"{name}-comparison.csv", header, rows)
