"""What is new for the candidate, on the portal's first page (Q115; ADR-0152)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import Request
from pydantic import AwareDatetime, BaseModel, Field

from hirevion_api.deps import get_db
from hirevion_api.portal.deps import CurrentCandidate
from hirevion_api.routing import api_router
from hirevion_core.candidate_portal import updates
from hirevion_core.candidate_portal.updates import UpdateKind
from hirevion_core.models import CandidateAccount

router = api_router(tags=["portal"])


class PortalUpdate(BaseModel):
    kind: UpdateKind
    at: datetime
    job_title: str | None
    interview_id: UUID | None
    new: bool = Field(description="It came since the candidate last looked.")


class PortalUpdatesSeen(BaseModel):
    until: AwareDatetime = Field(description="The time of the latest one shown.")


@router.get("/portal/updates")
async def list_portal_updates(request: Request, context: CurrentCandidate) -> list[PortalUpdate]:
    """Their last sixty days, the latest first, twenty at most."""
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        found = await updates.updates(session, account, now=datetime.now(UTC))
    return [PortalUpdate.model_validate(one, from_attributes=True) for one in found]


@router.post("/portal/updates/seen", status_code=204)
async def see_portal_updates(
    body: PortalUpdatesSeen, request: Request, context: CurrentCandidate
) -> None:
    async with get_db(request).tenant(context.organization_id) as session:
        account = await session.get_one(CandidateAccount, context.account_id)
        await updates.seen(session, account, body.until, now=datetime.now(UTC))
