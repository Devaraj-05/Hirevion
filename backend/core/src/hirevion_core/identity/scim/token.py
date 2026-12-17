"""The organisation's SCIM token (ADR-0101): an API key (ADR-0063) with the `scim` scope.

- **Issuing** replaces the live token. The token can create, change and disable any of the
  organisation's accounts, and give the roles the group mapping names, so only someone who
  holds every organisation permission (an organisation admin) may issue it.
- **The API-keys page** can't issue the scope, but lists the token and can revoke it.
- **The Platform organisation** has no SCIM provisioning.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from hirevion_core import api_keys
from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Refused
from hirevion_core.identity import PLATFORM_ORGANIZATION_ID
from hirevion_core.identity.permissions import ASSIGNABLE_PERMISSIONS
from hirevion_core.models import ApiKey

SCIM_SCOPE = "scim"
KEY_NAME = "SCIM provisioning"


def _live(now: datetime) -> list[ColumnElement[bool]]:
    return [
        ApiKey.scopes.contains([SCIM_SCOPE]),
        ApiKey.revoked_at.is_(None),
        or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > now),
    ]


async def current_token(session: AsyncSession) -> ApiKey | None:
    """The organisation's live SCIM token, if any."""
    return await session.scalar(
        select(ApiKey).where(*_live(datetime.now(UTC))).order_by(ApiKey.created_at.desc()).limit(1)
    )


async def issue_token(session: AsyncSession, actor: Actor) -> api_keys.CreatedKey:
    if actor.organization_id == PLATFORM_ORGANIZATION_ID:
        raise Refused("scim-platform", "The Platform organisation has no SCIM provisioning")
    missing = sorted(set(ASSIGNABLE_PERMISSIONS) - actor.permissions)
    if missing:
        raise Refused(
            "escalation",
            "Only an organisation admin can issue the SCIM token",
            detail="It acts with every organisation permission.",
        )
    await _revoke(session, actor)
    created = await api_keys.create_key(
        session,
        actor,
        name=KEY_NAME,
        scopes=[SCIM_SCOPE],
        expires_at=None,
        allowed=(SCIM_SCOPE,),
    )
    await record(session, actor, "scim.token.issued", "api_key", created.row.id)
    return created


async def _revoke(session: AsyncSession, actor: Actor) -> int:
    rows = (await session.scalars(select(ApiKey).where(*_live(datetime.now(UTC))))).all()
    for row in rows:
        await api_keys.revoke_key(session, actor, row.id)
    return len(rows)


async def revoke_token(session: AsyncSession, actor: Actor) -> int:
    """Revokes the live SCIM token; how many were revoked (0 or 1)."""
    revoked = await _revoke(session, actor)
    if revoked:
        await record(session, actor, "scim.token.revoked", "organization", actor.organization_id)
    return revoked
