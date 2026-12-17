"""An organisation's sign-in security settings (D4-1 and D4-5 SP-19, ADR-0086, ADR-0102).

`organization_settings.security` holds:

- `mfa`: `"optional" | "admins" | "everyone"`, who must use two-step sign-in (unset: `admins`);
- `sso_only`: whether members must sign in through the organisation's identity provider (unset:
  no). It covers everyone but the holders of the organisation's admin role, who keep their
  password and passkeys so a broken provider can't lock the organisation out. For the others,
  password and passkey sign-in, step-up and set-up, and password resets are refused.

Turning `sso_only` on needs an enabled SSO connection; the Platform organisation can't. Changes
are audited with what they replaced.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access import admin_role_key
from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Refused
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.grants import load_grants
from hirevion_core.identity.mfa import MfaPolicy, mfa_policy
from hirevion_core.models import OrganizationSettings, SsoConnection, User
from hirevion_core.proctoring.admin import locked_settings


@dataclass(frozen=True, slots=True)
class SecurityPolicy:
    mfa: MfaPolicy
    sso_only: bool = False


def _policy(security: dict[str, object] | None) -> SecurityPolicy:
    return SecurityPolicy(mfa_policy(security), (security or {}).get("sso_only") is True)


async def get_security(session: AsyncSession, organization_id: UUID) -> SecurityPolicy:
    row = await session.get(OrganizationSettings, organization_id)
    return _policy(row.security if row is not None else None)


async def set_security(
    session: AsyncSession, actor: Actor, *, mfa: MfaPolicy, sso_only: bool | None = None
) -> SecurityPolicy:
    """Sets who must use two-step sign-in and whether members must use SSO (unchanged when
    None); audited as `organization.security.updated`."""
    row = await locked_settings(session, actor.organization_id)
    before = _policy(row.security)
    wanted = before.sso_only if sso_only is None else sso_only
    if wanted and not before.sso_only:
        if actor.organization_id == PLATFORM_ORGANIZATION_ID:
            raise Refused("sso-platform", "The Platform organisation has no single sign-on")
        connected = await session.scalar(select(SsoConnection.id).where(SsoConnection.enabled))
        if connected is None:
            raise Conflict(
                "sso-not-configured",
                "Connect single sign-on before requiring it",
                detail="Add and enable the organisation's SSO connection first.",
            )
    row.security = {**(row.security or {}), "mfa": mfa, "sso_only": wanted}
    row.updated_by = actor.user_id
    await session.flush()
    after = _policy(row.security)
    await record(
        session,
        actor,
        "organization.security.updated",
        "organization",
        actor.organization_id,
        details={"before": asdict(before), "after": asdict(after)},
    )
    return after


async def sso_only_applies(session: AsyncSession, user: User) -> bool:
    """Whether `user` may sign in only through the organisation's identity provider."""
    settings = await session.get(OrganizationSettings, user.organization_id)
    if settings is None or not _policy(settings.security).sso_only:
        return False
    grants = await load_grants(session, user.id)
    return admin_role_key(user.organization_id) not in grants.role_keys


__all__ = ["SecurityPolicy", "get_security", "set_security", "sso_only_applies"]
