"""Roles from the provider's groups (ADR-0101).

- **The mapping** is the SSO connection's (ADR-0087): a value to a role. A SCIM group matches a
  key by its `displayName` (without regard to case) or its `externalId` (Entra ID's object id,
  which its tokens carry too). The default role is the connection's, else Recruiter.
- **A sync** gives each account the roles of its mapped groups, or the default role when it is
  in none. It runs for the members of a mapped group that changed (members, name, deletion), and
  for everyone in a group the old or the new mapping names when the mapping changes, so a role
  never outlives the mapping that gave it. Accounts never in a mapped group keep the roles given
  in Hirevion.
- **The last admin rule** holds: a sync that would leave the organisation without an active
  admin is refused (409).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access import admin_role_key
from hirevion_core.access.users import _guard_last_admin
from hirevion_core.models import Role, ScimGroup, ScimGroupMember, SsoConnection, User, UserRole

Recorder = Callable[[str, str, UUID, Mapping[str, Any]], Awaitable[None]]
"""Audits a change: action, resource type, resource id, details."""


@dataclass(frozen=True, slots=True)
class RoleMapping:
    roles: dict[str, UUID]
    default: UUID | None = None

    def roles_of(self, display_name: str, external_id: str | None) -> set[UUID]:
        name = display_name.casefold()
        return {
            role
            for key, role in self.roles.items()
            if key.casefold() == name or (external_id is not None and key == external_id)
        }


def mapping_from(values: Mapping[str, Any] | None, default: UUID | None) -> RoleMapping:
    return RoleMapping({str(key): UUID(str(role)) for key, role in (values or {}).items()}, default)


async def load_mapping(session: AsyncSession) -> RoleMapping:
    connection = await session.scalar(select(SsoConnection).limit(1))
    if connection is None:
        return RoleMapping({})
    return mapping_from(connection.role_mapping, connection.default_role_id)


async def members_of_mapped_groups(session: AsyncSession, keys: Iterable[str]) -> set[UUID]:
    """The members of every group a mapping key matches."""
    wanted = {key for key in keys if key}
    if not wanted:
        return set()
    folded = [key.casefold() for key in wanted]
    rows = await session.scalars(
        select(ScimGroupMember.user_id)
        .join(ScimGroup, ScimGroup.id == ScimGroupMember.group_id)
        .where(
            or_(
                ScimGroup.display_name.in_(folded),
                ScimGroup.external_id.in_(sorted(wanted)),
            )
        )
    )
    return set(rows.all())


async def sync_roles(
    session: AsyncSession,
    user_ids: Iterable[UUID],
    record: Recorder,
    mapping: RoleMapping | None = None,
) -> None:
    """The callers pass the members of groups that are, or were, mapped: those left in no mapped
    group (even under an empty mapping) get the default role, so no role outlives its group."""
    ids = set(user_ids)
    if not ids:
        return
    mapping = mapping if mapping is not None else await load_mapping(session)
    groups: dict[UUID, list[ScimGroup]] = defaultdict(list)
    for user_id, group in (
        await session.execute(
            select(ScimGroupMember.user_id, ScimGroup)
            .join(ScimGroup, ScimGroup.id == ScimGroupMember.group_id)
            .where(ScimGroupMember.user_id.in_(ids))
        )
    ).all():
        groups[user_id].append(group)
    roles = {role.id: role for role in (await session.scalars(select(Role))).all()}
    defaults = (
        {mapping.default}
        if mapping.default in roles
        else {role.id for role in roles.values() if role.key == "recruiter"}
    )
    held: dict[UUID, set[UUID]] = defaultdict(set)
    for user_id, role_id in (
        await session.execute(
            select(UserRole.user_id, UserRole.role_id).where(UserRole.user_id.in_(ids))
        )
    ).all():
        held[user_id].add(role_id)
    users = (await session.scalars(select(User).where(User.id.in_(ids)).order_by(User.id))).all()
    for user in users:
        mapped = set().union(
            *(mapping.roles_of(g.display_name, g.external_id) for g in groups[user.id])
        )
        wanted = (mapped & roles.keys()) or defaults
        current = held[user.id]
        if wanted == current:
            continue
        admin = admin_role_key(user.organization_id)
        if (
            user.status == "active"
            and any(roles[r].key == admin for r in current if r in roles)
            and not any(roles[r].key == admin for r in wanted)
        ):
            await _guard_last_admin(session, user)
        await session.execute(delete(UserRole).where(UserRole.user_id == user.id))
        session.add_all(
            UserRole(organization_id=user.organization_id, user_id=user.id, role_id=role_id)
            for role_id in sorted(wanted)
        )
        await session.flush()
        await record(
            "user.roles.changed",
            "user",
            user.id,
            {
                "via": "scim",
                "before": [_role(roles, r) for r in sorted(current)],
                "after": [_role(roles, r) for r in sorted(wanted)],
            },
        )


def _role(roles: Mapping[UUID, Role], role_id: UUID) -> dict[str, str]:
    role = roles.get(role_id)
    return {"id": str(role_id), "name": role.name if role else ""}
