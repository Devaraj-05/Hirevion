"""Figures that take long to count and that many people open, kept for a minute (audit Q153;
ADR-0137).

A copy is only ever given to somebody who would have got the very same figures: its key holds the
organisation, what the reader may see, their scope and every filter. It is also bound to the last
change anybody made in the organisation, as the audit log numbers them, so what a person does shows
at once. What the workers do by themselves (a screening that ends) shows within `LIVES`.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping
from dataclasses import asdict
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.scope import ResourceScope
from hirevion_core.dashboard import DashboardFilters
from hirevion_core.models import AuditLog

log = logging.getLogger(__name__)

LIVES = 60
"""Seconds a copy is kept."""
SHAPE = 1
"""Part of the key: raise it when the figures change their meaning or their form."""
LOOKING = ("%viewed", "%exported", "%downloaded", "%searched", "%opened", "auth.%")
"""Entries of the audit log that say somebody looked, not that something changed."""
NOT_COUNTED = ("candidate.note_added",)
"""Changes that no figure counts. Notes are written all day, and would empty the store each time."""


async def last_change(session: AsyncSession, organization_id: UUID) -> int:
    """The number of the last change in the organisation; read it before the figures, so that a
    change made while they are counted makes the copy stale rather than wrong."""
    newest = await session.scalar(
        select(AuditLog.seq)
        .where(
            AuditLog.organization_id == organization_id,
            ~or_(*(AuditLog.action.like(pattern) for pattern in LOOKING)),
            AuditLog.action.not_in(NOT_COUNTED),
        )
        .order_by(AuditLog.seq.desc())
        .limit(1)
    )
    return newest or 0


def reader_of(scope: ResourceScope, reviewer_only: UUID | None) -> dict[str, Any]:
    """Whose figures these are. Everyone who sees the whole organisation shares one copy; anybody
    else has their own, with the teams they are in now."""
    if scope.organization_wide and reviewer_only is None:
        return {"everything": True}
    return {
        "user": str(scope.user_id),
        "everything": scope.organization_wide,
        "teams": sorted(str(team) for team in scope.team_ids),
        "reviews_as": str(reviewer_only) if reviewer_only else None,
    }


def key_of(
    name: str,
    organization_id: UUID,
    change: int,
    *,
    reader: Mapping[str, Any],
    filters: DashboardFilters,
    limits: Mapping[str, Any],
) -> str:
    asked = json.dumps(
        {"reader": reader, "filters": asdict(filters), "limits": dict(limits)},
        sort_keys=True,
        default=str,
    )
    digest = hashlib.sha256(asked.encode()).hexdigest()
    return f"analytics:{SHAPE}:{organization_id}:{name}:{change}:{digest}"


async def kept(redis: Redis, key: str) -> bytes | None:
    """The copy, or None. Without the store the figures are counted, as they were before it."""
    try:
        found = await redis.get(key)
    except RedisError:
        log.warning("The analytics cache can't be read; counting instead")
        return None
    return found.encode() if isinstance(found, str) else found  # as the client was made


async def keep(redis: Redis, key: str, figures: bytes) -> None:
    try:
        await redis.set(key, figures, ex=LIVES)
    except RedisError:
        log.warning("The analytics cache can't be written")
