"""`/api/v1/recruiters`: the admin's Recruiters page (C8-28). Every recruiter with the work on
the jobs they own; inviting, deactivating and reactivating one use `/api/v1/users`."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Query, Request
from pydantic import Field

from hirevion_api.access.deps import own_tenant
from hirevion_api.access.schemas import RecruiterResponse, RecruiterTotalsResponse
from hirevion_api.authz import Principal, requires
from hirevion_api.pagination import Page, PageParams, page_params, paginate
from hirevion_api.routing import api_router
from hirevion_core.access import recruiters
from hirevion_core.access.recruiters import Recruiter, RecruiterFilters
from hirevion_core.models import User

router = api_router(tags=["recruiters"])

ManagesUsers = Annotated[Principal, requires("admin.users.manage")]


class RecruitersPage(Page[RecruiterResponse]):
    totals: RecruiterTotalsResponse = Field(
        description="Every recruiter of the organisation, whatever the filters."
    )


def recruiter_response(recruiter: Recruiter) -> RecruiterResponse:
    user = recruiter.user
    return RecruiterResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        status=user.status,  # type: ignore[arg-type]
        last_active_at=recruiter.last_active_at,
        **asdict(recruiter.figures),
    )


@router.get("/recruiters")
async def list_recruiters(
    request: Request,
    principal: ManagesUsers,
    page: Annotated[PageParams, Depends(page_params)],
    status: Literal["invited", "active", "disabled"] | None = None,
    q: Annotated[str | None, Query(max_length=200, description="Part of a name or email.")] = None,
) -> RecruitersPage:
    """The organisation's recruiters by name, each with their figures, and everyone's totals."""
    async with own_tenant(request, principal) as session:
        rows, next_cursor = await paginate(
            session,
            recruiters.recruiters_statement(RecruiterFilters(status=status, query=q)),
            [User.name, User.id],
            page,
        )
        listed = await recruiters.describe(session, rows)
        summed = await recruiters.totals(session)
    return RecruitersPage(
        items=[recruiter_response(one) for one in listed],
        next_cursor=next_cursor,
        totals=RecruiterTotalsResponse(
            recruiters=summed.recruiters,
            active=summed.by_status.get("active", 0),
            invited=summed.by_status.get("invited", 0),
            disabled=summed.by_status.get("disabled", 0),
            **asdict(summed.figures),
        ),
    )


@router.get("/recruiters/{user_id}")
async def get_recruiter(
    user_id: UUID, request: Request, principal: ManagesUsers
) -> RecruiterResponse:
    """One recruiter with their figures; 404 for anyone who isn't one."""
    async with own_tenant(request, principal) as session:
        return recruiter_response(await recruiters.get_recruiter(session, user_id))
