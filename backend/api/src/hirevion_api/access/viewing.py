"""Looking at what the AI made of an interview: each look is audited (PRD §97), and someone who is
scoring the interview blind can't look yet (ADR-0107)."""

from __future__ import annotations

from uuid import UUID

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.authz import Principal
from hirevion_api.deps import get_redis
from hirevion_core.access import audit
from hirevion_core.evaluation.sheets import refuse_while_scoring

AUDIT_QUIET = 300


async def audit_view(
    request: Request,
    session: AsyncSession,
    principal: Principal,
    kind: str,
    resource_type: str,
    resource_id: UUID,
) -> None:
    """Audits a look at a report; a page that reloads is recorded once every five minutes."""
    key = f"hv:rp:audit:report.viewed:{principal.user_id}:{kind}:{resource_id}"
    if not await get_redis(request).set(key, "1", nx=True, ex=AUDIT_QUIET):
        return
    await audit.record(
        session,
        principal.actor(request),
        "report.viewed",
        resource_type,
        resource_id,
        details={"kind": kind},
    )


async def may_see_scores(session: AsyncSession, principal: Principal, *interviews: UUID) -> None:
    """Refuses (409 `scoring-open`) while the reader's own blind scoring of one is open."""
    await refuse_while_scoring(session, principal.user_id, *interviews)
