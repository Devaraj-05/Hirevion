"""SCIM users (ADR-0101): the organisation's accounts as RFC 7643 User resources.

- **Which accounts:** every recruiter-side account of the organisation (row-level security keeps
  others out), except those the provider deleted. One SCIM never touched reads from the account:
  its email as `userName`, its name, its status as `active`.
- **What is kept:** what the provider sent, in `scim_users`, so it reads back the same. The
  account follows it: its email is the primary email, else the work one, else the first, else a
  `userName` that is an email address; its name is `displayName`, else `name.formatted`, else
  the given and family names, else the email's local part.
- **Rules:** an email is unique on the platform and can't be in a domain another organisation
  verified; `userName` is unique in the organisation (409 `uniqueness`).
- **Lifecycle:** a new account is invited (no email is sent: the first SSO sign-in activates
  it) with the default role. `active: false` disables it: its sessions and emailed links end,
  and the organisation's last active admin is kept. `active: true` lets it back (active with a
  password or an SSO link, else invited). DELETE disables it, takes it out of its groups and
  hides it from SCIM; a later POST with its email revives it with the default role, and with
  none of the ways in it had: the person may have a new account at the provider, and the address
  may even be someone else's by then.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Text, and_, case, cast, delete, exists, func, literal, not_, or_, select
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import column

from hirevion_core.access.scope import default_scope
from hirevion_core.access.users import _guard_last_admin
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
from hirevion_core.identity.scim.roles import load_mapping
from hirevion_core.identity.scim.schema import (
    USER,
    USER_SCHEMA,
    list_response,
    project,
    writable,
)
from hirevion_core.identity.sessions import revoke_all_sessions
from hirevion_core.identity.tokens import revoke_tokens
from hirevion_core.models import (
    MfaRecoveryCode,
    Passkey,
    Role,
    ScimGroup,
    ScimGroupMember,
    ScimUser,
    SsoIdentity,
    User,
    UserRole,
)

_EMAIL = re.compile(
    r"[^@\s\"<>()\[\],;:]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
    r"[A-Za-z0-9-]{2,63}"
)
WRITABLE = ("externalId", "userName", "name", "displayName", "active", "emails")
VISIBLE = or_(ScimUser.user_id.is_(None), ScimUser.deleted_at.is_(None))


def _now() -> datetime:
    return datetime.now(UTC)


# Rendering


def _emails(user: User, scim: ScimUser | None) -> list[dict[str, Any]]:
    if scim is None:
        return [{"value": user.email, "type": "work", "primary": True}]
    stored = [dict(item) for item in scim.emails or []]
    email = user.email.casefold()
    if any(str(item.get("value", "")).casefold() == email for item in stored):
        return stored
    if not stored and scim.user_name.casefold() == email:
        return []
    # The account's email changed in Hirevion: it leads, as the primary.
    return [
        {"value": user.email, "type": "work", "primary": True},
        *({**item, "primary": False} if item.get("primary") else item for item in stored),
    ]


def render_user(
    user: User, scim: ScimUser | None, groups: Sequence[ScimGroup], base: str
) -> dict[str, Any]:
    document: dict[str, Any] = {"schemas": [USER_SCHEMA], "id": str(user.id)}
    if scim is not None and scim.external_id:
        document["externalId"] = scim.external_id
    document["userName"] = scim.user_name if scim is not None else user.email
    if scim is None:
        name: dict[str, str] = {"formatted": user.name}
        display: str | None = user.name
    else:
        name = {
            key: value
            for key, value in (
                ("formatted", scim.formatted),
                ("familyName", scim.family_name),
                ("givenName", scim.given_name),
            )
            if value
        }
        display = scim.display_name
    if name:
        document["name"] = name
    if display:
        document["displayName"] = display
    if scim is None or scim.active is not None:
        document["active"] = user.status != "disabled"
    emails = _emails(user, scim)
    if emails:
        document["emails"] = emails
    if groups:
        document["groups"] = [
            {
                "value": str(group.id),
                "$ref": f"{base}/Groups/{group.id}",
                "display": group.display_name,
                "type": "direct",
            }
            for group in sorted(groups, key=lambda group: str(group.id))
        ]
    modified = max(user.updated_at, scim.updated_at) if scim is not None else user.updated_at
    document["meta"] = {
        "resourceType": "User",
        "created": iso(user.created_at),
        "lastModified": iso(modified),
        "location": f"{base}/Users/{user.id}",
    }
    return document


async def _groups_of(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, list[ScimGroup]]:
    found: dict[UUID, list[ScimGroup]] = defaultdict(list)
    if not ids:
        return found
    for user_id, group in (
        await session.execute(
            select(ScimGroupMember.user_id, ScimGroup)
            .join(ScimGroup, ScimGroup.id == ScimGroupMember.group_id)
            .where(ScimGroupMember.user_id.in_(ids))
        )
    ).all():
        found[user_id].append(group)
    return found


def wants(attributes: list[AttrPath], excluded: list[AttrPath], name: str) -> bool:
    """Whether a response needs the attribute `name` (lower case)."""
    if attributes:
        return any(path.attribute == name for path in attributes)
    return not any(path.attribute == name and path.sub is None for path in excluded)


# Filters


_EMAIL_ELEMENT = (
    func.jsonb_array_elements(ScimUser.emails).table_valued(column("value", JSONB)).alias("email")
)
_EMAIL_FIELDS = {
    "value": sql.Field("string", _EMAIL_ELEMENT.c.value["value"].astext),
    "type": sql.Field("string", _EMAIL_ELEMENT.c.value["type"].astext),
    "display": sql.Field("string", _EMAIL_ELEMENT.c.value["display"].astext),
    "primary": sql.Field("boolean", _EMAIL_ELEMENT.c.value["primary"].as_boolean()),
}
_ACCOUNT_EMAIL_FIELDS = {
    "value": sql.Field("string", User.email),
    "type": sql.Field("string", literal("work")),
    "display": sql.Field("string", literal(None, Text)),
    "primary": sql.Field("boolean", literal(True)),
}
_GROUP_FIELDS = {
    "value": sql.Field("exact", cast(ScimGroup.id, Text)),
    "display": sql.Field("string", ScimGroup.display_name),
    "type": sql.Field("string", literal("direct")),
}


def _emails_condition(found: Filter) -> sql.Condition:
    stored = exists(
        select(literal(1))
        .select_from(_EMAIL_ELEMENT)
        .where(sql.element(found, _EMAIL_FIELDS, "emails"))
    )
    account = sql.element(found, _ACCOUNT_EMAIL_FIELDS, "emails")
    return or_(
        and_(ScimUser.user_id.is_not(None), stored),
        and_(ScimUser.user_id.is_(None), account),
    )


def _groups_condition(found: Filter) -> sql.Condition:
    return exists(
        select(literal(1))
        .select_from(ScimGroupMember)
        .join(ScimGroup, ScimGroup.id == ScimGroupMember.group_id)
        .where(ScimGroupMember.user_id == User.id, sql.element(found, _GROUP_FIELDS, "groups"))
    )


def user_condition(found: Filter) -> sql.Condition:
    if isinstance(found, And):
        return and_(user_condition(found.left), user_condition(found.right))
    if isinstance(found, Or):
        return or_(user_condition(found.left), user_condition(found.right))
    if isinstance(found, Not):
        return not_(user_condition(found.inner))
    if not USER.owns(found.path):
        raise sql.unsupported(f"{found.path.schema}:{found.path.attribute}")
    name = found.path.attribute
    if isinstance(found, ValuePath):
        if name == "emails":
            return _emails_condition(found.filter)
        if name == "groups":
            return _groups_condition(found.filter)
        raise sql.unsupported(name)
    sub = found.path.sub
    inner = Compare(AttrPath(sub or "value"), found.op, found.value)
    if name == "emails":
        return _emails_condition(inner)
    if name == "groups":
        return _groups_condition(inner)
    no_row = ScimUser.user_id.is_(None)
    match (name, sub):
        case ("id", None):
            return sql.string(found, User.id, exact=True)
        case ("externalid", None):
            return sql.string(found, ScimUser.external_id, exact=True)
        case ("username", None):
            return sql.string(found, func.coalesce(cast(ScimUser.user_name, Text), User.email))
        case ("displayname", None):
            return sql.string(found, func.coalesce(ScimUser.display_name, _when(no_row, User.name)))
        case ("name", "formatted"):
            return sql.string(found, func.coalesce(ScimUser.formatted, _when(no_row, User.name)))
        case ("name", "givenname"):
            return sql.string(found, ScimUser.given_name)
        case ("name", "familyname"):
            return sql.string(found, ScimUser.family_name)
        case ("active", None):
            return sql.boolean(
                found, User.status != "disabled", or_(no_row, ScimUser.active.is_not(None))
            )
        case ("meta", "created"):
            return sql.moment(found, User.created_at)
        case ("meta", "lastmodified"):
            return sql.moment(
                found,
                func.greatest(User.updated_at, func.coalesce(ScimUser.updated_at, User.updated_at)),
            )
        case ("meta", "resourcetype"):
            return sql.string(found, literal("User"), exact=True)
    raise sql.unsupported(f"{name}.{sub}" if sub else name)


def _when(condition: sql.Condition, value: Any) -> Any:
    return case((condition, value), else_=literal(None, Text))


# Reading


async def _load(session: AsyncSession, user_id: str) -> tuple[User, ScimUser | None]:
    try:
        wanted = UUID(user_id)
    except ValueError:
        raise not_found(f"No user {user_id}") from None
    row = (
        await session.execute(
            select(User, ScimUser)
            .outerjoin(ScimUser, ScimUser.user_id == User.id)
            .where(User.id == wanted)
        )
    ).first()
    if row is None or (row[1] is not None and row[1].deleted_at is not None):
        raise not_found(f"No user {user_id}")
    return row[0], row[1]


async def get_user(
    session: AsyncSession,
    context: ScimContext,
    user_id: str,
    *,
    attributes: list[AttrPath],
    excluded: list[AttrPath],
) -> dict[str, Any]:
    user, scim = await _load(session, user_id)
    groups = (await _groups_of(session, [user.id]))[user.id]
    return project(
        render_user(user, scim, groups, context.base),
        USER,
        attributes=attributes,
        excluded=excluded,
    )


async def list_users(
    session: AsyncSession,
    context: ScimContext,
    *,
    filter_text: str | None,
    start: int,
    count: int,
    attributes: list[AttrPath],
    excluded: list[AttrPath],
) -> dict[str, Any]:
    conditions: list[sql.Condition] = [VISIBLE]
    if filter_text:
        conditions.append(user_condition(parse_filter(filter_text)))
    query = (
        select(User, ScimUser).outerjoin(ScimUser, ScimUser.user_id == User.id).where(*conditions)
    )
    total = await session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        (
            await session.execute(
                query.order_by(User.created_at, User.id).offset(start - 1).limit(count)
            )
        ).all()
        if count
        else []
    )
    groups = (
        await _groups_of(session, [user.id for user, _ in rows])
        if wants(attributes, excluded, "groups")
        else {}
    )
    resources = [
        project(
            render_user(user, scim, groups.get(user.id, []), context.base),
            USER,
            attributes=attributes,
            excluded=excluded,
        )
        for user, scim in rows
    ]
    return list_response(resources, total=total, start=start)


# Writing


def _document(body: Any) -> dict[str, Any]:
    if not isinstance(body, Mapping):
        raise invalid_syntax("The body is a JSON object")
    return writable(USER, body)


def _account_email(document: Mapping[str, Any]) -> str:
    emails = document.get("emails") or []
    chosen = (
        next((item for item in emails if item.get("primary") is True), None)
        or next((item for item in emails if str(item.get("type", "")).lower() == "work"), None)
        or (emails[0] if emails else None)
    )
    user_name = document.get("userName")
    if not user_name:
        raise invalid_value("userName is required")
    value: str | None = (
        str(chosen["value"]) if chosen else (user_name if _EMAIL.fullmatch(user_name) else None)
    )
    if value is None:
        raise invalid_value("An email address is required: in emails, or as the userName")
    if not _EMAIL.fullmatch(value.strip()):
        raise invalid_value(f"{value!r} isn't an email address")
    return value.strip().lower()


def _account_name(document: Mapping[str, Any], email: str) -> str:
    name = document.get("name") or {}
    given = " ".join(part for part in (name.get("givenName"), name.get("familyName")) if part)
    for candidate in (document.get("displayName"), name.get("formatted"), given):
        if candidate and candidate.strip():
            return " ".join(candidate.split())[:200]
    return email.split("@", 1)[0][:200]


def _fill(scim: ScimUser, document: Mapping[str, Any]) -> None:
    name = document.get("name") or {}
    scim.user_name = document["userName"]
    scim.external_id = document.get("externalId")
    scim.formatted = name.get("formatted")
    scim.given_name = name.get("givenName")
    scim.family_name = name.get("familyName")
    scim.display_name = document.get("displayName")
    scim.active = document.get("active")
    scim.emails = list(document.get("emails") or [])
    scim.updated_at = _now()


async def _domain_allowed(session: AsyncSession, context: ScimContext, email: str) -> None:
    domain = email.rsplit("@", 1)[1]
    owner = await session.scalar(sql_text("SELECT scim_domain_owner(:domain)"), {"domain": domain})
    if owner is not None and owner != context.organization_id:
        raise invalid_value(f"Another organisation verified {domain}; its accounts are its own")


async def _email_owner(session: AsyncSession, email: str) -> tuple[UUID, UUID] | None:
    found = (
        await session.execute(
            sql_text("SELECT user_id, organization_id FROM auth_user_by_email(:email)"),
            {"email": email},
        )
    ).first()
    return None if found is None else (found.user_id, found.organization_id)


async def _user_name_free(session: AsyncSession, user_name: str, owner: UUID | None) -> None:
    query = (
        select(User.id)
        .outerjoin(ScimUser, ScimUser.user_id == User.id)
        .where(
            VISIBLE,
            func.lower(func.coalesce(cast(ScimUser.user_name, Text), User.email))
            == user_name.lower(),
        )
    )
    if owner is not None:
        query = query.where(User.id != owner)
    if await session.scalar(query.limit(1)) is not None:
        raise uniqueness(f"The userName {user_name!r} is taken in this organisation")


async def _flush(session: AsyncSession) -> None:
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as error:
        raise uniqueness("The userName or email address is taken") from error


async def _default_roles(session: AsyncSession) -> list[Role]:
    mapping = await load_mapping(session)
    if mapping.default is not None:
        role = await session.get(Role, mapping.default)
        if role is not None:
            return [role]
    return list((await session.scalars(select(Role).where(Role.key == "recruiter"))).all())


async def _set_active(
    session: AsyncSession, context: ScimContext, user: User, active: bool | None
) -> None:
    record = context.recorder(session)
    if active is False and user.status != "disabled":
        await _guard_last_admin(session, user)
        now = _now()
        user.status = "disabled"
        await revoke_all_sessions(session, user_id=user.id, except_session=None, now=now)
        await revoke_tokens(session, user_id=user.id, now=now)
        await session.flush()
        await record("user.disabled", "user", user.id, {"via": "scim"})
    elif active is True and user.status == "disabled":
        linked = await session.scalar(
            select(SsoIdentity.id).where(SsoIdentity.user_id == user.id).limit(1)
        )
        user.status = "active" if user.password_hash or linked else "invited"
        await session.flush()
        await record("user.enabled", "user", user.id, {"via": "scim"})


async def _forget_ways_in(session: AsyncSession, user: User) -> None:
    """An account that comes back starts as a new one does: no password, second step or passkey,
    and no link to a provider account, which would refuse the one they have now."""
    user.password_hash = user.password_changed_at = user.email_verified_at = None
    user.totp_secret = user.totp_enabled_at = user.totp_last_step = None
    for model in (SsoIdentity, Passkey, MfaRecoveryCode):
        await session.execute(delete(model).where(model.user_id == user.id))


async def create_user(session: AsyncSession, context: ScimContext, body: Any) -> dict[str, Any]:
    document = _document(body)
    email = _account_email(document)
    await _domain_allowed(session, context, email)
    owner = await _email_owner(session, email)
    revived: tuple[User, ScimUser] | None = None
    if owner is not None:
        user_id, organization_id = owner
        scim = (
            await session.get(ScimUser, user_id)
            if organization_id == context.organization_id
            else None
        )
        if scim is None or scim.deleted_at is None:
            raise uniqueness("An account with this email address already exists")
        revived = (await session.get_one(User, user_id), scim)
    await _user_name_free(session, document["userName"], owner[0] if owner else None)
    roles = await _default_roles(session)
    if revived is not None:
        user, scim = revived
        scim.deleted_at = None
        await _forget_ways_in(session, user)
        await session.execute(delete(UserRole).where(UserRole.user_id == user.id))
        user.access_scope = default_scope([role.key for role in roles])
    else:
        user = User(
            organization_id=context.organization_id,
            email=email,
            name=_account_name(document, email),
            status="invited",
            access_scope=default_scope([role.key for role in roles]),
        )
        try:
            async with session.begin_nested():
                session.add(user)
        except IntegrityError as error:
            raise uniqueness("An account with this email address already exists") from error
        scim = ScimUser(
            organization_id=context.organization_id,
            user_id=user.id,
            user_name=document["userName"],
        )
        session.add(scim)
    session.add_all(
        UserRole(organization_id=context.organization_id, user_id=user.id, role_id=role.id)
        for role in roles
    )
    user.name = _account_name(document, email)
    _fill(scim, document)
    await _flush(session)
    await _set_active(session, context, user, document.get("active", True) is not False)
    await context.recorder(session)(
        "user.provisioned",
        "user",
        user.id,
        {
            "via": "scim",
            "email": email,
            "role_ids": [str(role.id) for role in roles],
            "revived": revived is not None,
        },
    )
    await session.refresh(user)
    await session.refresh(scim)
    return render_user(user, scim, [], context.base)


async def _store(
    session: AsyncSession,
    context: ScimContext,
    user: User,
    scim: ScimUser | None,
    document: Mapping[str, Any],
) -> ScimUser:
    email = _account_email(document)
    changed: list[str] = []
    if email != user.email:
        await _domain_allowed(session, context, email)
        owner = await _email_owner(session, email)
        if owner is not None and owner[0] != user.id:
            raise uniqueness("Another account has this email address")
        user.email, user.email_verified_at = email, None
        changed.append("email")
    await _user_name_free(session, document["userName"], user.id)
    name = _account_name(document, email)
    if name != user.name:
        user.name = name
        changed.append("name")
    if scim is None:
        scim = ScimUser(
            organization_id=context.organization_id,
            user_id=user.id,
            user_name=document["userName"],
        )
        session.add(scim)
    _fill(scim, document)
    await _flush(session)
    await _set_active(session, context, user, document.get("active"))
    if changed:
        await context.recorder(session)(
            "user.updated", "user", user.id, {"via": "scim", "fields": sorted(changed)}
        )
    return scim


async def _rendered(
    session: AsyncSession, context: ScimContext, user: User, scim: ScimUser
) -> dict[str, Any]:
    await session.refresh(user)
    await session.refresh(scim)
    groups = (await _groups_of(session, [user.id]))[user.id]
    return render_user(user, scim, groups, context.base)


async def replace_user(
    session: AsyncSession, context: ScimContext, user_id: str, body: Any
) -> dict[str, Any]:
    user, scim = await _load(session, user_id)
    document = _document(body)
    scim = await _store(session, context, user, scim, document)
    return await _rendered(session, context, user, scim)


async def patch_user(
    session: AsyncSession, context: ScimContext, user_id: str, body: Any
) -> dict[str, Any]:
    user, scim = await _load(session, user_id)
    current = render_user(user, scim, [], context.base)
    document = patch_document(
        {key: value for key, value in current.items() if key in WRITABLE},
        body,
        USER,
        resource_id=str(user.id),
    )
    scim = await _store(session, context, user, scim, document)
    return await _rendered(session, context, user, scim)


async def delete_user(session: AsyncSession, context: ScimContext, user_id: str) -> None:
    user, scim = await _load(session, user_id)
    await _set_active(session, context, user, False)
    await session.execute(delete(ScimGroupMember).where(ScimGroupMember.user_id == user.id))
    if scim is None:
        scim = ScimUser(
            organization_id=context.organization_id,
            user_id=user.id,
            user_name=user.email,
            emails=[],
        )
        session.add(scim)
    scim.deleted_at = _now()
    await session.flush()
    await context.recorder(session)("user.deprovisioned", "user", user.id, {"via": "scim"})


async def visible_user_ids(session: AsyncSession, ids: Sequence[str]) -> dict[str, UUID]:
    """The ids among `ids` that name accounts SCIM sees, as given to their UUIDs."""
    parsed: dict[str, UUID] = {}
    for raw in ids:
        try:
            parsed[raw] = UUID(raw)
        except ValueError:
            continue
    if not parsed:
        return {}
    found = set(
        (
            await session.scalars(
                select(User.id)
                .outerjoin(ScimUser, ScimUser.user_id == User.id)
                .where(VISIBLE, User.id.in_(parsed.values()))
            )
        ).all()
    )
    return {raw: value for raw, value in parsed.items() if value in found}


__all__ = [
    "create_user",
    "delete_user",
    "get_user",
    "list_users",
    "patch_user",
    "render_user",
    "replace_user",
    "user_condition",
    "visible_user_ids",
]
