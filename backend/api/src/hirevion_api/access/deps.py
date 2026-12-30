"""Shared pieces of the administration routes."""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from uuid import UUID

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.authz import Principal
from hirevion_api.deps import get_db
from hirevion_core.access.errors import NotFound
from hirevion_core.access.scope import resource_scope
from hirevion_core.interviews import assignment
from hirevion_core.models import Interview


def own_tenant(request: Request, principal: Principal) -> AbstractAsyncContextManager[AsyncSession]:
    """A transaction in the principal's own organisation."""
    return get_db(request).tenant(principal.organization_id)


async def scoped_interview(
    session: AsyncSession, principal: Principal, interview_id: UUID, *, changes: bool = False
) -> Interview:
    """The interview, if the caller's resource scope reaches it (a reviewer sees only the ones
    assigned to them); `interview-not-found` otherwise. A reviewer of someone else's interview
    reads it and gives their own scores and notes. `changes` is for a route that settles
    anything else about it: there, being a reviewer opens nothing (ADR-0165)."""
    scope = await resource_scope(session, principal.user_id)
    reviewer_only = principal.reviewer_only
    return await assignment.get_interview(
        session,
        interview_id,
        scope,
        reviewer_only=False if changes and reviewer_only is None else reviewer_only,
    )


async def may_change_interview(
    session: AsyncSession, principal: Principal, interview_id: UUID
) -> bool:
    """Whether the caller manages this interview, and doesn't only review it."""
    if "interviews.manage" not in principal.permissions:
        return False
    try:
        await scoped_interview(session, principal, interview_id, changes=True)
    except NotFound:
        return False
    return True


def idempotency_scope(principal: Principal) -> str:
    """Whose retries an `Idempotency-Key` is matched against."""
    return f"user:{principal.user_id}"
