"""An organisation's single sign-on set-up (D4-2 SP-19, ADR-0087): its connection to an OpenID
provider and the email domains it has proved it owns. Changes are audited; secrets never are.

- **The connection** (one per organisation): Entra ID, pinned to one tenant, or any OpenID
  provider. Saving it reads the provider's discovery document, so a typo fails at once. The
  client secret is sealed with AES-256-GCM under `HV_SSO_KEY`, with the connection's id as
  associated data; leaving it out of a later save keeps the stored one.
- **Roles for new accounts:** a claim's values map to this organisation's roles, with a default
  role (Recruiter unless set). The mapping can't grant permissions the admin saving it lacks.
- **Domains** are verified by a DNS TXT record `hirevion-verification=<token>` at
  `_hirevion.<domain>`. A domain is verified by one organisation at most.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound, Refused, Unavailable
from hirevion_core.identity.oidc import OidcClient, OidcError, entra_issuer
from hirevion_core.identity.permissions import permissions_for
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.ids import uuid7
from hirevion_core.models import Role, RolePermission, SsoConnection, VerifiedDomain

Provider = Literal["entra", "oidc"]
# Looks up a name's TXT records (the strings of each one, joined).
TxtResolver = Callable[[str], Awaitable[list[str]]]

_NONCE = 12
_PURPOSE = b"sso-client-secret"
TXT_PREFIX = "_hirevion"
TXT_VALUE = "hirevion-verification="
_DOMAIN = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
_CLAIM = re.compile(r"^[A-Za-z0-9_.:/-]{1,100}$")
MAX_MAPPINGS = 100


# Sealing


def _key(settings: IdentitySettings) -> bytes:
    raw = settings.sso_key.get_secret_value()
    try:
        key = base64.b64decode(raw, validate=True) if raw else b""
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != 32:
        raise Unavailable("sso-key-missing", "Single sign-on can't be set up: HV_SSO_KEY isn't set")
    return key


def seal_client_secret(settings: IdentitySettings, connection_id: UUID, secret: str) -> bytes:
    nonce = os.urandom(_NONCE)
    associated = connection_id.bytes + _PURPOSE
    return nonce + AESGCM(_key(settings)).encrypt(nonce, secret.encode("utf-8"), associated)


def open_client_secret(settings: IdentitySettings, connection_id: UUID, sealed: bytes) -> str:
    try:
        return (
            AESGCM(_key(settings))
            .decrypt(sealed[:_NONCE], sealed[_NONCE:], connection_id.bytes + _PURPOSE)
            .decode("utf-8")
        )
    except InvalidTag as error:
        raise Unavailable(
            "sso-secret-unreadable",
            "The stored client secret can't be read (the key changed); enter it again",
        ) from error


# Views


@dataclass(frozen=True, slots=True)
class ConnectionView:
    id: UUID
    provider: str
    name: str
    issuer: str
    tenant_id: str | None
    client_id: str
    enabled: bool
    jit_enabled: bool
    default_role_id: UUID | None
    role_claim: str | None
    role_mapping: dict[str, UUID]
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class DomainView:
    id: UUID
    domain: str
    verified_at: datetime | None
    txt_name: str
    txt_value: str


@dataclass(frozen=True, slots=True)
class ConnectionInput:
    provider: Provider
    name: str
    client_id: str
    # None keeps the stored secret (required when there is none yet).
    client_secret: str | None
    issuer: str | None = None
    tenant_id: str | None = None
    enabled: bool = True
    jit_enabled: bool = True
    default_role_id: UUID | None = None
    role_claim: str | None = None
    role_mapping: Mapping[str, UUID] = field(default_factory=dict)


def connection_view(row: SsoConnection) -> ConnectionView:
    return ConnectionView(
        id=row.id,
        provider=row.provider,
        name=row.name,
        issuer=row.issuer,
        tenant_id=row.tenant_id,
        client_id=row.client_id,
        enabled=row.enabled,
        jit_enabled=row.jit_enabled,
        default_role_id=row.default_role_id,
        role_claim=row.role_claim,
        role_mapping={value: UUID(str(role)) for value, role in (row.role_mapping or {}).items()},
        updated_at=row.updated_at,
    )


def domain_view(row: VerifiedDomain) -> DomainView:
    return DomainView(
        id=row.id,
        domain=row.domain,
        verified_at=row.verified_at,
        txt_name=f"{TXT_PREFIX}.{row.domain}",
        txt_value=f"{TXT_VALUE}{row.verification_token}",
    )


# Reading


async def get_connection(session: AsyncSession) -> SsoConnection | None:
    """The current tenant's connection."""
    return (await session.scalars(select(SsoConnection))).one_or_none()


async def list_domains(session: AsyncSession) -> list[VerifiedDomain]:
    return list(
        (await session.scalars(select(VerifiedDomain).order_by(VerifiedDomain.domain))).all()
    )


# The connection


def _text(value: str | None, field_name: str, title: str, limit: int) -> str:
    cleaned = (value or "").strip()
    if not cleaned or len(cleaned) > limit or any(ord(c) < 32 for c in cleaned):
        raise Invalid(f"invalid-{field_name.replace('_', '-')}", title, field=field_name)
    return cleaned


async def _roles_granting(session: AsyncSession, role_ids: set[UUID]) -> set[str]:
    """What the roles grant together; an id that isn't one of this organisation's roles is
    refused (RLS hides other organisations' roles)."""
    if not role_ids:
        return set()
    roles = list((await session.scalars(select(Role).where(Role.id.in_(role_ids)))).all())
    if len(roles) != len(role_ids):
        raise Invalid("unknown-role", "Choose roles from this organisation", field="role_mapping")
    custom = [role.id for role in roles if role.key is None]
    stored = (
        (
            await session.scalars(
                select(RolePermission.permission).where(RolePermission.role_id.in_(custom))
            )
        ).all()
        if custom
        else []
    )
    return set(permissions_for([role.key for role in roles if role.key], stored))


async def _issuer(data: ConnectionInput, oidc: OidcClient) -> tuple[str, str | None]:
    """The issuer and Entra tenant, after reading the provider's discovery document."""
    try:
        if data.provider == "entra":
            tenant = (data.tenant_id or "").strip().lower()
            issuer = entra_issuer(tenant)
        else:
            tenant = None
            issuer = _text(data.issuer, "issuer", "Give the provider's issuer URL", 500)
        await oidc.provider(issuer)
    except OidcError as error:
        raise Invalid("sso-provider-unusable", str(error), field="issuer") from error
    return issuer, tenant


async def save_connection(
    session: AsyncSession,
    actor: Actor,
    data: ConnectionInput,
    *,
    settings: IdentitySettings,
    oidc: OidcClient,
) -> ConnectionView:
    """Creates or replaces the organisation's connection; audited as `sso.connection.saved`."""
    if data.provider not in ("entra", "oidc"):
        raise Invalid("invalid-provider", "Choose Entra ID or OpenID Connect", field="provider")
    name = _text(data.name, "name", "Give the connection a name (up to 80 characters)", 80)
    client_id = _text(data.client_id, "client_id", "Give the client ID", 255)
    secret = (
        None
        if data.client_secret is None
        else _text(data.client_secret, "client_secret", "Give the client secret", 1024)
    )
    role_claim = None
    if data.role_claim is not None and data.role_claim.strip():
        role_claim = data.role_claim.strip()
        if not _CLAIM.match(role_claim):
            raise Invalid("invalid-role-claim", "Name one claim, like groups", field="role_claim")
    mapping = {str(value).strip(): role for value, role in data.role_mapping.items()}
    if len(mapping) > MAX_MAPPINGS or any(not v or len(v) > 200 for v in mapping):
        raise Invalid(
            "invalid-role-mapping",
            f"Map up to {MAX_MAPPINGS} claim values, each up to 200 characters",
            field="role_mapping",
        )
    if mapping and role_claim is None:
        raise Invalid("invalid-role-claim", "Name the claim the mapping reads", field="role_claim")
    granted = await _roles_granting(
        session, {*mapping.values(), *([data.default_role_id] if data.default_role_id else [])}
    )
    missing = sorted(granted - actor.permissions)
    if missing:
        raise Refused(
            "escalation", "You can't grant permissions you don't hold", detail=", ".join(missing)
        )
    issuer, tenant = await _issuer(data, oidc)

    row = (await session.scalars(select(SsoConnection).with_for_update())).one_or_none()
    created = row is None
    if row is None:
        if secret is None:
            raise Invalid("invalid-client-secret", "Give the client secret", field="client_secret")
        row = SsoConnection(
            id=uuid7(),
            organization_id=actor.organization_id,
            provider=data.provider,
            name=name,
            issuer=issuer,
            client_id=client_id,
            client_secret=b"",
            created_by=actor.user_id,
        )
        session.add(row)
    row.provider, row.name, row.issuer, row.tenant_id = data.provider, name, issuer, tenant
    row.client_id, row.enabled, row.jit_enabled = client_id, data.enabled, data.jit_enabled
    row.default_role_id, row.role_claim = data.default_role_id, role_claim
    row.role_mapping = {value: str(role) for value, role in mapping.items()}
    if secret is not None:
        row.client_secret = seal_client_secret(settings, row.id, secret)
    await session.flush()
    await session.refresh(row)
    await record(
        session,
        actor,
        "sso.connection.saved",
        "sso_connection",
        row.id,
        details={
            "created": created,
            "provider": row.provider,
            "issuer": row.issuer,
            "client_id": row.client_id,
            "enabled": row.enabled,
            "jit_enabled": row.jit_enabled,
            "default_role_id": str(row.default_role_id) if row.default_role_id else None,
            "role_claim": row.role_claim,
            "role_mapping": row.role_mapping,
            "secret_changed": secret is not None,
        },
    )
    return connection_view(row)


async def delete_connection(session: AsyncSession, actor: Actor) -> None:
    """Removes the connection and every account link through it; audited."""
    row = await get_connection(session)
    if row is None:
        raise NotFound("sso-not-configured", "Single sign-on isn't set up")
    await session.delete(row)
    await session.flush()
    await record(
        session,
        actor,
        "sso.connection.deleted",
        "sso_connection",
        row.id,
        details={"issuer": row.issuer},
    )


# Domains


def normalise_domain(value: str) -> str:
    """Lower case, no trailing dot, international names in their ASCII (punycode) form."""
    cleaned = value.strip().rstrip(".").lower()
    try:
        cleaned = cleaned.encode("idna").decode("ascii")
    except UnicodeError as error:
        raise Invalid("invalid-domain", "Give a domain like example.com", field="domain") from error
    if len(cleaned) > 253 or not _DOMAIN.match(cleaned):
        raise Invalid("invalid-domain", "Give a domain like example.com", field="domain")
    return cleaned


async def claim_domain(session: AsyncSession, actor: Actor, domain: str) -> DomainView:
    """Adds a domain to verify; the answer says which TXT record proves it."""
    name = normalise_domain(domain)
    row = VerifiedDomain(
        organization_id=actor.organization_id,
        domain=name,
        verification_token=secrets.token_urlsafe(24),
        created_by=actor.user_id,
    )
    try:
        async with session.begin_nested():
            session.add(row)
    except IntegrityError as error:
        raise Conflict(
            "domain-claimed", "This organisation already added that domain", field="domain"
        ) from error
    await record(
        session, actor, "sso.domain.claimed", "verified_domain", row.id, details={"domain": name}
    )
    return domain_view(row)


async def _domain(session: AsyncSession, domain_id: UUID) -> VerifiedDomain:
    row = await session.get(VerifiedDomain, domain_id)
    if row is None:
        raise NotFound("domain-not-found", "Domain not found")
    return row


async def verify_domain(
    session: AsyncSession, actor: Actor, domain_id: UUID, *, resolver: TxtResolver
) -> DomainView:
    """Looks for the TXT record; verified when it is there. Audited when it passes."""
    row = await _domain(session, domain_id)
    if row.verified_at is not None:
        return domain_view(row)
    view = domain_view(row)
    found = {value.strip() for value in await resolver(view.txt_name)}
    if view.txt_value not in found:
        raise Conflict(
            "domain-unverified",
            "The TXT record isn't there yet",
            detail=f'Add {view.txt_name} TXT "{view.txt_value}"; DNS changes can take a while.',
        )
    try:
        async with session.begin_nested():
            row.verified_at = datetime.now(UTC)
            await session.flush()
    except IntegrityError as error:
        raise Conflict(
            "domain-taken", "Another organisation has verified this domain", field="domain"
        ) from error
    await record(
        session,
        actor,
        "sso.domain.verified",
        "verified_domain",
        row.id,
        details={"domain": row.domain},
    )
    return domain_view(row)


async def remove_domain(session: AsyncSession, actor: Actor, domain_id: UUID) -> None:
    row = await _domain(session, domain_id)
    await session.execute(delete(VerifiedDomain).where(VerifiedDomain.id == row.id))
    await record(
        session,
        actor,
        "sso.domain.removed",
        "verified_domain",
        row.id,
        details={"domain": row.domain},
    )


async def dns_txt(name: str) -> list[str]:
    """The name's TXT records, through the system's DNS resolvers (none when it has none)."""
    import dns.asyncresolver
    import dns.exception
    import dns.resolver

    try:
        answer = await dns.asyncresolver.resolve(name, "TXT", lifetime=5.0)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
        return []
    except dns.exception.Timeout as error:
        raise Unavailable("dns-timeout", "DNS didn't answer in time; try again") from error
    return [
        b"".join(record.strings).decode("utf-8", "replace")
        for record in answer
        if hasattr(record, "strings")
    ]


__all__ = [
    "TXT_PREFIX",
    "TXT_VALUE",
    "ConnectionInput",
    "ConnectionView",
    "DomainView",
    "TxtResolver",
    "claim_domain",
    "connection_view",
    "delete_connection",
    "dns_txt",
    "domain_view",
    "get_connection",
    "list_domains",
    "normalise_domain",
    "open_client_secret",
    "remove_domain",
    "save_connection",
    "seal_client_secret",
    "verify_domain",
]
