"""`/api/v1/recruiters`: the admin's Recruiters page (C8-28). Every recruiter with the work on
the jobs they own, and handing those jobs to someone else; inviting, deactivating and
reactivating one use `/api/v1/users`."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, Query, Request
from pydantic import Field
from sqlalchemy import case, func

from hirevion_api.access.deps import own_tenant
from hirevion_api.access.schemas import (
    JobsReassigned,
    ReassignJobs,
    RecruiterResponse,
    RecruiterTotalsResponse,
)
from hirevion_api.authz import Principal, requires
from hirevion_api.pagination import Page, PageParams, SortKey, page_params, paginate_by
from hirevion_api.routing import api_router
from hirevion_core.access import recruiters
from hirevion_core.access.recruiters import Recruiter, RecruiterFilters
from hirevion_core.models import User

router = api_router(tags=["recruiters"])

ManagesUsers = Annotated[Principal, requires("admin.users.manage")]

RecruiterSort = Literal["name", "attention", "awaiting_decision", "last_active"]


def _order(sort: RecruiterSort) -> list[SortKey]:
    """The keys of an order; ties are in name order."""
    waiting = SortKey(recruiters.awaiting_decision(), descending=True)
    never = datetime(1970, 1, 1, tzinfo=UTC)
    first: dict[RecruiterSort, list[SortKey]] = {
        "name": [],
        "attention": [SortKey(case((User.status == "active", 0), else_=1)), waiting],
        "awaiting_decision": [waiting],
        "last_active": [SortKey(func.coalesce(recruiters.last_seen(), never), descending=True)],
    }
    return [*first[sort], SortKey(User.name), SortKey(User.id)]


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
    sort: Annotated[
        RecruiterSort,
        Query(
            description="`attention` puts active recruiters first, most decisions waiting first; "
            "`awaiting_decision` is most waiting first and `last_active` most recent first."
        ),
    ] = "name",
) -> RecruitersPage:
    """The organisation's recruiters, each with their figures, and everyone's totals."""
    async with own_tenant(request, principal) as session:
        rows, next_cursor = await paginate_by(
            session,
            recruiters.recruiters_statement(RecruiterFilters(status=status, query=q)),
            f"recruiters:{sort}",
            _order(sort),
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


@router.post("/recruiters/{user_id}/reassign-jobs")
async def reassign_jobs(
    user_id: UUID, body: ReassignJobs, request: Request, principal: ManagesUsers
) -> JobsReassigned:
    """Gives all their jobs, with the interviews and candidates on them, to someone else. Meant
    for before a recruiter is deactivated, and it works after, too."""
    async with own_tenant(request, principal) as session:
        moved = await recruiters.reassign_jobs(
            session, principal.actor(request), user_id, body.recruiter_id
        )
    return JobsReassigned(jobs=moved)
