"""Who is calling over SCIM, and how its changes are audited (ADR-0101): the organisation's
token, never a person. Its changes are audited with actor type `scim` and the token's id."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.audit import AuditEntry, AuditService
from hirevion_core.identity.scim.roles import Recorder

_AUDIT = AuditService()


@dataclass(frozen=True, slots=True)
class ScimContext:
    organization_id: UUID
    key_id: UUID
    base: str
    """The service's absolute URL, for `meta.location` and `$ref`."""
    ip: str | None = None
    user_agent: str | None = None

    def recorder(self, session: AsyncSession) -> Recorder:
        async def record(
            action: str, resource_type: str, resource_id: UUID, details: Mapping[str, Any]
        ) -> None:
            await _AUDIT.append(
                session,
                self.organization_id,
                AuditEntry(
                    action=action,
                    resource_type=resource_type,
                    resource_id=str(resource_id),
                    actor_type="scim",
                    actor_id=str(self.key_id),
                    ip=self.ip,
                    user_agent=self.user_agent,
                    details=dict(details),
                ),
            )

        return record


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")
