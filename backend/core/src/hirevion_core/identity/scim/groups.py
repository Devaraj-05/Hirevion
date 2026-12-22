"""SCIM groups (ADR-0101): the provider's groups of the organisation's accounts.

- **A group** has a `displayName`, unique in the organisation without regard to case (409
  `uniqueness`), an optional `externalId`, and members: accounts SCIM sees, in the order they
  were added. A member that isn't one is a 400 `invalidValue`; groups can't be members.
- **Roles:** when a group the role mapping names (by its name or its `externalId`) changes, the
  members it gained or lost get their roles again (`roles.sync_roles`); when its name changes
  whether or how it is mapped, all its members do; deleting it does too.
- **Members are changed by difference,** so a PATCH that adds one member to a large group
  writes one row.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import Text, and_, cast, delete, exists, func, literal, not_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.identity.scim import sql
from hirevion_core.identity.scim.context import ScimContext, iso
from hirevion_core.identity.scim.errors import (
    invalid_syntax,
    invalid_value,
    not_found,
    uniqueness,
)
from hirevion_core.identity.scim.filters import (
    And,
    AttrPath,
    Compare,
    Filter,
    Not,
    Or,
    ValuePath,
    parse_filter,
)
from hirevion_core.identity.scim.patch import patch_document
from hirevion_core.identity.scim.roles import load_mapping, sync_roles
from hirevion_core.identity.scim.schema import (
    GROUP,
    GROUP_SCHEMA,
    list_response,
    project,
    writable,
)
from hirevion_core.identity.scim.users import visible_user_ids, wants
from hirevion_core.models import ScimGroup, ScimGroupMember, User

Member = tuple[UUID, str]


def render_group(group: ScimGroup, members: Sequence[Member] | None, base: str) -> dict[str, Any]:
    document: dict[str, Any] = {"schemas": [GROUP_SCHEMA], "id": str(group.id)}
    if group.external_id:
        document["externalId"] = group.external_id
    document["displayName"] = group.display_name
    if members:
        document["members"] = [
            {
                "value": str(user_id),
                "$ref": f"{base}/Users/{user_id}",
                "display": name,
                "type": "User",
            }
            for user_id, name in members
        ]
    document["meta"] = {
        "resourceType": "Group",
        "created": iso(group.created_at),
        "lastModified": iso(group.updated_at),
        "location": f"{base}/Groups/{group.id}",
    }
    return document


async def _members_of(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, list[Member]]:
    found: dict[UUID, list[Member]] = defaultdict(list)
    if not ids:
        return found
    for group_id, user_id, name in (
        await session.execute(
            select(ScimGroupMember.group_id, User.id, User.name)
            .join(User, User.id == ScimGroupMember.user_id)
            .where(ScimGroupMember.group_id.in_(ids))
            .order_by(ScimGroupMember.seq)
        )
    ).all():
        found[group_id].append((user_id, name))
    return found


# Filters

_MEMBER_FIELDS = {
    "value": sql.Field("exact", cast(ScimGroupMember.user_id, Text)),
    "display": sql.Field("string", User.name),
    "type": sql.Field("string", literal("User")),
}


def _members_condition(found: Filter) -> sql.Condition:
    return exists(
        select(literal(1))
        .select_from(ScimGroupMember)
        .join(User, User.id == ScimGroupMember.user_id)
        .where(
            ScimGroupMember.group_id == ScimGroup.id,
            sql.element(found, _MEMBER_FIELDS, "members"),
        )
    )


def group_condition(found: Filter) -> sql.Condition:
    if isinstance(found, And):
        return and_(group_condition(found.left), group_condition(found.right))
    if isinstance(found, Or):
        return or_(group_condition(found.left), group_condition(found.right))
    if isinstance(found, Not):
        return not_(group_condition(found.inner))
    if not GROUP.owns(found.path):
        raise sql.unsupported(f"{found.path.schema}:{found.path.attribute}")
    name = found.path.attribute
    if isinstance(found, ValuePath):
        if name == "members":
            return _members_condition(found.filter)
        raise sql.unsupported(name)
    sub = found.path.sub
    if name == "members":
        return _members_condition(Compare(AttrPath(sub or "value"), found.op, found.value))
    match (name, sub):
        case ("id", None):
            return sql.string(found, ScimGroup.id, exact=True)
        case ("externalid", None):
            return sql.string(found, ScimGroup.external_id, exact=True)
        case ("displayname", None):
            return sql.string(found, ScimGroup.display_name)
        case ("meta", "created"):
            return sql.moment(found, ScimGroup.created_at)
        case ("meta", "lastmodified"):
            return sql.moment(found, ScimGroup.updated_at)
        case ("meta", "resourcetype"):
            return sql.string(found, literal("Group"), exact=True)
    raise sql.unsupported(f"{name}.{sub}" if sub else name)


# Reading


async def _load(session: AsyncSession, group_id: str) -> ScimGroup:
    try:
        wanted = UUID(group_id)
    except ValueError:
        raise not_found(f"No group {group_id}") from None
    group = await session.get(ScimGroup, wanted)
    if group is None:
        raise not_found(f"No group {group_id}")
    return group


async def get_group(
    session: AsyncSession,
    context: ScimContext,
    group_id: str,
    *,
    attributes: list[AttrPath],
    excluded: list[AttrPath],
) -> dict[str, Any]:
    group = await _load(session, group_id)
    members = (
        (await _members_of(session, [group.id]))[group.id]
        if wants(attributes, excluded, "members")
        else None
    )
    return project(
        render_group(group, members, context.base), GROUP, attributes=attributes, excluded=excluded
    )


async def list_groups(
    session: AsyncSession,
    context: ScimContext,
    *,
    filter_text: str | None,
    start: int,
    count: int,
    attributes: list[AttrPath],
    excluded: list[AttrPath],
) -> dict[str, Any]:
    query = select(ScimGroup)
    if filter_text:
        query = query.where(group_condition(parse_filter(filter_text)))
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    groups = (
        list(
            (
                await session.scalars(
                    query.order_by(ScimGroup.created_at, ScimGroup.id)
                    .offset(start - 1)
                    .limit(count)
                )
            ).all()
        )
        if count
        else []
    )
    members = (
        await _members_of(session, [group.id for group in groups])
        if wants(attributes, excluded, "members")
        else {}
    )
    resources = [
        project(
            render_group(group, members.get(group.id, []), context.base),
            GROUP,
            attributes=attributes,
            excluded=excluded,
        )
        for group in groups
    ]
    return list_response(resources, total=total, start=start)


# Writing


def _document(body: Any) -> dict[str, Any]:
    if not isinstance(body, Mapping):
        raise invalid_syntax("The body is a JSON object")
    document = writable(GROUP, body)
    if not document.get("displayName"):
        raise invalid_value("displayName is required")
    return document


async def _wanted_members(session: AsyncSession, document: Mapping[str, Any]) -> list[UUID]:
    entries = document.get("members") or []
    for entry in entries:
        kind = entry.get("type")
        if kind is not None and str(kind).lower() != "user":
            raise invalid_value("Only accounts can be members; groups can't")
    values = [str(entry["value"]) for entry in entries]
    known = await visible_user_ids(session, values)
    unknown = [value for value in values if value not in known]
    if unknown:
        raise invalid_value(f"No account {unknown[0]} to add as a member")
    ordered: list[UUID] = []
    for value in values:
        if known[value] not in ordered:
            ordered.append(known[value])
    return ordered


async def _name_free(session: AsyncSession, name: str, group_id: UUID | None) -> None:
    query = select(ScimGroup.id).where(ScimGroup.display_name == name)
    if group_id is not None:
        query = query.where(ScimGroup.id != group_id)
    if await session.scalar(query.limit(1)) is not None:
        raise uniqueness(f"A group named {name!r} already exists")


async def _flush(session: AsyncSession) -> None:
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as error:
        raise uniqueness("A group with this name already exists") from error


def _add(group: ScimGroup, user_ids: Sequence[UUID]) -> list[ScimGroupMember]:
    return [
        ScimGroupMember(organization_id=group.organization_id, group_id=group.id, user_id=user_id)
        for user_id in user_ids
    ]


async def create_group(session: AsyncSession, context: ScimContext, body: Any) -> dict[str, Any]:
    document = _document(body)
    await _name_free(session, document["displayName"], None)
    members = await _wanted_members(session, document)
    group = ScimGroup(
        organization_id=context.organization_id,
        display_name=document["displayName"],
        external_id=document.get("externalId"),
    )
    session.add(group)
    await _flush(session)
    session.add_all(_add(group, members))
    await session.flush()
    record = context.recorder(session)
    mapping = await load_mapping(session)
    if mapping.roles_of(group.display_name, group.external_id):
        await sync_roles(session, members, record, mapping)
    await record(
        "scim.group.created",
        "scim_group",
        group.id,
        {"display_name": group.display_name, "members": len(members)},
    )
    await session.refresh(group)
    return render_group(group, (await _members_of(session, [group.id]))[group.id], context.base)


async def _store(
    session: AsyncSession, context: ScimContext, group: ScimGroup, document: Mapping[str, Any]
) -> dict[str, Any]:
    mapping = await load_mapping(session)
    was_mapped = mapping.roles_of(group.display_name, group.external_id)
    before = [user_id for user_id, _ in (await _members_of(session, [group.id]))[group.id]]
    wanted = await _wanted_members(session, document)
    changed: list[str] = []
    if document["displayName"] != group.display_name:
        await _name_free(session, document["displayName"], group.id)
        group.display_name = document["displayName"]
        changed.append("displayName")
    if document.get("externalId") != group.external_id:
        group.external_id = document.get("externalId")
        changed.append("externalId")
    added = [user_id for user_id in wanted if user_id not in before]
    removed = [user_id for user_id in before if user_id not in wanted]
    if set(wanted) == set(before) and wanted != before:
        # Only the order changed: write the members again in the new order.
        await session.execute(delete(ScimGroupMember).where(ScimGroupMember.group_id == group.id))
        await session.flush()
        session.add_all(_add(group, wanted))
    else:
        if removed:
            await session.execute(
                delete(ScimGroupMember).where(
                    ScimGroupMember.group_id == group.id, ScimGroupMember.user_id.in_(removed)
                )
            )
        session.add_all(_add(group, added))
    if added or removed:
        changed.append("members")
    if changed:
        group.updated_at = func.now()
    await _flush(session)
    now_mapped = mapping.roles_of(group.display_name, group.external_id)
    record = context.recorder(session)
    if was_mapped != now_mapped:
        await sync_roles(session, set(before) | set(wanted), record, mapping)
    elif now_mapped:
        await sync_roles(session, set(added) | set(removed), record, mapping)
    if changed:
        await record(
            "scim.group.updated",
            "scim_group",
            group.id,
            {"fields": changed, "added": len(added), "removed": len(removed)},
        )
    await session.refresh(group)
    return render_group(group, (await _members_of(session, [group.id]))[group.id], context.base)


async def replace_group(
    session: AsyncSession, context: ScimContext, group_id: str, body: Any
) -> dict[str, Any]:
    group = await _load(session, group_id)
    return await _store(session, context, group, _document(body))


async def patch_group(
    session: AsyncSession, context: ScimContext, group_id: str, body: Any
) -> dict[str, Any]:
    group = await _load(session, group_id)
    members = (await _members_of(session, [group.id]))[group.id]
    current: dict[str, Any] = {"displayName": group.display_name}
    if group.external_id:
        current["externalId"] = group.external_id
    if members:
        current["members"] = [{"value": str(user_id)} for user_id, _ in members]
    document = patch_document(current, body, GROUP, resource_id=str(group.id))
    if not document.get("displayName"):
        raise invalid_value("displayName is required")
    return await _store(session, context, group, document)


async def delete_group(session: AsyncSession, context: ScimContext, group_id: str) -> None:
    group = await _load(session, group_id)
    members = [user_id for user_id, _ in (await _members_of(session, [group.id]))[group.id]]
    mapping = await load_mapping(session)
    mapped = mapping.roles_of(group.display_name, group.external_id)
    name = group.display_name
    await session.delete(group)
    await session.flush()
    record = context.recorder(session)
    if mapped:
        await sync_roles(session, members, record, mapping)
    await record("scim.group.deleted", "scim_group", group.id, {"display_name": name})
