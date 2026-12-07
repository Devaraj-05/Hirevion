"""An organisation's sign-in security settings (D4-1 SP-19, ADR-0086).

`organization_settings.security` holds `{"mfa": "optional" | "admins" | "everyone"}`: who must
use two-step sign-in. Unset means `admins`. Changes are audited with what they replaced.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.identity.mfa import MfaPolicy, mfa_policy
from hirevion_core.models import OrganizationSettings
from hirevion_core.proctoring.admin import locked_settings


async def get_security(session: AsyncSession, organization_id: UUID) -> MfaPolicy:
    row = await session.get(OrganizationSettings, organization_id)
    return mfa_policy(row.security if row is not None else None)


async def set_security(session: AsyncSession, actor: Actor, *, mfa: MfaPolicy) -> MfaPolicy:
    """Sets who must use two-step sign-in; audited as `organization.security.updated`."""
    row = await locked_settings(session, actor.organization_id)
    before = mfa_policy(row.security)
    row.security, row.updated_by = {**(row.security or {}), "mfa": mfa}, actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "organization.security.updated",
        "organization",
        actor.organization_id,
        details={"before": {"mfa": before}, "after": {"mfa": mfa}},
    )
    return mfa


__all__ = ["get_security", "set_security"]
