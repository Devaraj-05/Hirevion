"""The audit-log viewer (D5-4a SP-22; PRD §97; ADR-0059).

- **Reading:** one organisation's hash-chained log (the session's tenant: row-level security),
  newest first, filtered by action (exact, or a prefix ending in "."), actor, resource and time.
- **Who acted:** users by name where the tenant can see them; a platform action in an
  organisation's chain says so (`{"via": "platform"}`), since the tenant can't see the platform's
  users.
- **The chain check:** every entry recomputed from the first (`AuditService.verify_chain`);
  the first entry that doesn't match is reported.
- **Export:** a bounded window as rows for CSV, oldest first.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Invalid
from hirevion_core.audit import AuditService, ChainCheck
from hirevion_core.models import AuditLog, User

ACTION_MAX = 100
EXPORT_WINDOW = timedelta(days=366)
EXPORT_MAX_ROWS = 50_000
EXPORT_HEADER = (
    "seq",
    "occurred_at",
    "actor_type",
    "actor_id",
    "actor_name",
    "via_platform",
    "action",
    "resource_type",
    "resource_id",
    "ip",
    "user_agent",
    "details",
)


@dataclass(frozen=True, slots=True)
class AuditFilters:
    action: str | None = None
    actor_id: str | None = None
    resource_type: str | None = None
    resource_id: str | None = None
    since: datetime | None = None
    until: datetime | None = None

    def as_details(self) -> dict[str, str]:
        """The filters as they go into an audit entry (an export records what it took)."""
        return {
            key: value.isoformat() if isinstance(value, datetime) else value
            for key, value in (
                ("action", self.action),
                ("actor_id", self.actor_id),
                ("resource_type", self.resource_type),
                ("resource_id", self.resource_id),
                ("since", self.since),
                ("until", self.until),
            )
            if value is not None
        }


def statement(organization_id: UUID, filters: AuditFilters) -> Select[AuditLog]:
    """The organisation's entries matching `filters`, unordered."""
    query = select(AuditLog).where(AuditLog.organization_id == organization_id)
    if filters.action:
        if filters.action.endswith("."):
            query = query.where(AuditLog.action.startswith(filters.action, autoescape=True))
        else:
            query = query.where(AuditLog.action == filters.action)
    if filters.actor_id:
        query = query.where(AuditLog.actor_id == filters.actor_id)
    if filters.resource_type:
        query = query.where(AuditLog.resource_type == filters.resource_type)
    if filters.resource_id:
        query = query.where(AuditLog.resource_id == filters.resource_id)
    if filters.since is not None:
        query = query.where(AuditLog.occurred_at >= filters.since)
    if filters.until is not None:
        query = query.where(AuditLog.occurred_at < filters.until)
    return query


def check_filters(filters: AuditFilters) -> None:
    if filters.action is not None and len(filters.action) > ACTION_MAX:
        raise Invalid("action", "That action is too long", field="action")
    if filters.since is not None and filters.until is not None and filters.since >= filters.until:
        raise Invalid("window", "The start must be before the end", field="from")


def _user_id(row: AuditLog) -> UUID | None:
    if row.actor_type != "user" or not row.actor_id:
        return None
    try:
        return UUID(row.actor_id)
    except ValueError:
        return None


async def actor_names(session: AsyncSession, rows: Sequence[AuditLog]) -> dict[UUID, str]:
    """The names of the users who acted, among those the tenant can see."""
    ids = {user for row in rows if (user := _user_id(row)) is not None}
    if not ids:
        return {}
    found = await session.execute(select(User.id, User.name).where(User.id.in_(ids)))
    return {user_id: name for user_id, name in found.tuples()}


def describe(row: AuditLog, names: dict[UUID, str]) -> dict[str, Any]:
    user = _user_id(row)
    details = dict(row.details or {})
    return {
        "id": row.id,
        "seq": row.seq,
        "occurred_at": row.occurred_at,
        "actor_type": row.actor_type,
        "actor_id": row.actor_id,
        "actor_name": names.get(user) if user is not None else None,
        "via_platform": details.get("via") == "platform",
        "action": row.action,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "ip": None if row.ip is None else str(row.ip),
        "user_agent": row.user_agent,
        "details": details,
    }


async def describe_all(session: AsyncSession, rows: Sequence[AuditLog]) -> list[dict[str, Any]]:
    names = await actor_names(session, rows)
    return [describe(row, names) for row in rows]


async def verify(session: AsyncSession, organization_id: UUID) -> ChainCheck:
    return await AuditService().verify_chain(session, organization_id)


async def export_rows(
    session: AsyncSession, organization_id: UUID, filters: AuditFilters
) -> list[dict[str, Any]]:
    """A window of at most a year (both ends required), oldest first, at most
    `EXPORT_MAX_ROWS` entries; a larger result is refused rather than cut short."""
    if filters.since is None or filters.until is None:
        raise Invalid("window", "Give the start and end of the export", field="from")
    if filters.until - filters.since > EXPORT_WINDOW:
        raise Invalid("window", "Export at most a year at a time", field="from")
    check_filters(filters)
    rows = list(
        (
            await session.scalars(
                statement(organization_id, filters)
                .order_by(AuditLog.seq)
                .limit(EXPORT_MAX_ROWS + 1)
            )
        ).all()
    )
    if len(rows) > EXPORT_MAX_ROWS:
        raise Invalid("too-many", "Narrow the window: that's over 50,000 entries", field="from")
    return await describe_all(session, rows)
