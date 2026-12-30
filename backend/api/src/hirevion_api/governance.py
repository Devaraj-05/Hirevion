"""Retention, legal holds and data-subject requests (D5-1 SP-22; PRD §83, §84; ADR-0056).

- The retention policy: `admin.retention.manage`; every change is audited.
- Legal holds on a candidate or an interview: `admin.retention.manage`; placed and released with
  a reason, both audited.
- A candidate's complete data as JSON: `candidates.requests.manage` (who answers data-access
  requests); audited.
- Erasure: `admin.retention.manage` with a confirmed password (step-up); refused under a hold.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import Depends, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant
from hirevion_api.authz import Principal, requires
from hirevion_api.deps import get_storage
from hirevion_api.routing import api_router
from hirevion_core.access.errors import NotFound
from hirevion_core.access.scope import resource_scope
from hirevion_core.candidates.candidates import CandidateFilters, candidates_statement
from hirevion_core.governance import dsr, holds, retention
from hirevion_core.interviews.lifecycle import reference
from hirevion_core.models import Candidate, LegalHold

router = api_router(tags=["governance"])

ManagesRetention = Annotated[Principal, requires("admin.retention.manage")]
ErasesData = Annotated[Principal, requires("admin.retention.manage", step_up=True)]
AnswersRequests = Annotated[Principal, requires("candidates.requests.manage")]


class RetentionPolicy(BaseModel):
    """Days each PRD §84 class is kept. Audit logs are never deleted before their days, and
    can't be set under a year."""

    screen_recordings: int = Field(ge=1, le=3650)
    camera_recordings: int = Field(ge=1, le=3650)
    third_eye_recordings: int = Field(ge=1, le=3650)
    proctor_events: int = Field(ge=1, le=3650)
    interview_reports: int = Field(ge=1, le=3650)
    help_messages: int = Field(default=180, ge=1, le=3650)
    """What candidates wrote when they asked a person for help (ADR-0116)."""
    future_jobs: int = Field(default=365, ge=1, le=3650)
    """How long somebody who agreed to be kept for future jobs can be found for one (ADR-0144)."""
    identity_photos: int = Field(default=7, ge=1, le=30)
    """The photos that show who took an interview, from the comparison (ADR-0162)."""
    audit_logs: int = Field(ge=365, le=3650)


class HoldBody(BaseModel):
    subject_type: Literal["candidate", "interview"]
    subject_id: UUID
    reason: str = Field(min_length=1, max_length=1000)


class ReleaseBody(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class Hold(BaseModel):
    id: UUID
    subject_type: str
    subject_id: UUID
    candidate_name: str | None = None
    """Whom it is about; null once a released hold's candidate has been erased."""
    interview_reference: str | None = None
    """IV-0042, for a hold on one interview."""
    reason: str
    placed_by: UUID | None
    created_at: datetime
    released_by: UUID | None
    released_at: datetime | None
    release_reason: str | None


class Erased(BaseModel):
    candidate_id: UUID
    applications: int
    interviews: int
    files: int


async def _holds(session: AsyncSession, rows: Sequence[LegalHold]) -> list[Hold]:
    about = await holds.subjects(session, rows)
    out = []
    for row in rows:
        hold = Hold.model_validate(row, from_attributes=True)
        if subject := about.get(row.id):
            hold.candidate_name = subject.candidate_name
            if subject.interview_number is not None:
                hold.interview_reference = reference(subject.interview_number)
        out.append(hold)
    return out


async def _hold(session: AsyncSession, row: LegalHold) -> Hold:
    return (await _holds(session, [row]))[0]


@router.get("/organization/retention")
async def get_retention(request: Request, principal: ManagesRetention) -> RetentionPolicy:
    async with own_tenant(request, principal) as session:
        return RetentionPolicy(**await retention.get_policy(session, principal.organization_id))


@router.put("/organization/retention")
async def put_retention(
    body: RetentionPolicy, request: Request, principal: ManagesRetention
) -> RetentionPolicy:
    """Sets every class's days; the change is audited with the values before and after."""
    async with own_tenant(request, principal) as session:
        stored = await retention.set_policy(session, principal.actor(request), body.model_dump())
    return RetentionPolicy(**stored)


@router.get("/legal-holds")
async def list_holds(
    request: Request, principal: ManagesRetention, released: bool = False
) -> list[Hold]:
    """Active holds, newest first; `released=true` lists the released ones too."""
    async with own_tenant(request, principal) as session:
        return await _holds(session, await holds.listing(session, include_released=released))


@router.post("/legal-holds", status_code=201)
async def place_hold(body: HoldBody, request: Request, principal: ManagesRetention) -> Hold:
    async with own_tenant(request, principal) as session:
        hold = await holds.place(
            session,
            principal.actor(request),
            subject_type=body.subject_type,
            subject_id=body.subject_id,
            reason=body.reason,
        )
        return await _hold(session, hold)


@router.post("/legal-holds/{hold_id}/release")
async def release_hold(
    hold_id: UUID, body: ReleaseBody, request: Request, principal: ManagesRetention
) -> Hold:
    async with own_tenant(request, principal) as session:
        hold = await holds.release(
            session, principal.actor(request), hold_id, reason=body.reason, now=datetime.now(UTC)
        )
        return await _hold(session, hold)


@router.get("/candidates/{candidate_id}/data-export", response_class=Response)
async def export_candidate_data(
    candidate_id: UUID, request: Request, principal: AnswersRequests
) -> Response:
    """Everything held about the candidate as one JSON file (a data-access request), for a
    candidate the reader's scope reaches (a recruiter limited to their own jobs answers for the
    candidates who applied to them)."""
    async with own_tenant(request, principal) as session:
        scope = await resource_scope(session, principal.user_id)
        reachable = candidates_statement(scope, CandidateFilters()).where(
            Candidate.id == candidate_id
        )
        if await session.scalar(reachable.with_only_columns(Candidate.id)) is None:
            raise NotFound("candidate-not-found", "No such candidate")
        bundle = await dsr.export_bundle(
            session, principal.actor(request), candidate_id, now=datetime.now(UTC)
        )
    return Response(
        json.dumps(bundle, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="candidate-{candidate_id}-data.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/candidates/{candidate_id}/erase")
async def erase_candidate(
    candidate_id: UUID,
    request: Request,
    principal: ErasesData,
    storage: Annotated[Any, Depends(get_storage)],
) -> Erased:
    """Deletes the candidate and all their data and files; refused (409 `legal-hold`) while a
    hold covers them. Can't be undone."""
    async with own_tenant(request, principal) as session:
        erased = await dsr.erase(
            session, principal.actor(request), candidate_id, blobs=cast(dsr.Blobs, storage)
        )
    return Erased(
        candidate_id=erased.candidate_id,
        applications=erased.applications,
        interviews=erased.interviews,
        files=erased.files,
    )
