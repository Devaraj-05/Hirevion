"""Organisation API keys (D6-1 SP-20; PRD §76; ADR-0063).

- **The key:** `hv_<public id>_<secret>`, the public id 12 hex digits, the secret 256 random
  bits. It is shown once, when created; only its SHA-256 is kept (a high-entropy secret needs no
  slow hash). Checking compares hashes in constant time.
- **Scopes:** each key holds some of `SCOPES`; a route asks for one.
- **Lifecycle:** created and revoked by administrators (audited); a key can expire; a revoked or
  expired key, or one of a suspended organisation, is refused like an unknown one.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.models import ApiKey

SCOPES: tuple[str, ...] = (
    "jobs:read",
    "candidates:read",
    "interviews:read",
    "results:read",
)
MAX_KEYS = 50
_KEY = re.compile(r"^hv_([0-9a-f]{12})_([A-Za-z0-9_-]{43})$")


def _hash(key: str) -> bytes:
    return hashlib.sha256(key.encode("ascii")).digest()


@dataclass(frozen=True, slots=True)
class KeyPrincipal:
    """Who is calling: the key and its organisation, and what it may do."""

    key_id: UUID
    organization_id: UUID
    scopes: frozenset[str]


@dataclass(frozen=True, slots=True)
class CreatedKey:
    row: ApiKey
    key: str
    """Shown once."""


def describe(row: ApiKey) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "prefix": f"hv_{row.public_id}_",
        "scopes": list(row.scopes),
        "created_at": row.created_at,
        "last_used_at": row.last_used_at,
        "expires_at": row.expires_at,
        "revoked_at": row.revoked_at,
    }


async def create_key(
    session: AsyncSession,
    actor: Actor,
    *,
    name: str,
    scopes: list[str],
    expires_at: datetime | None,
    now: datetime | None = None,
    allowed: tuple[str, ...] = SCOPES,
) -> CreatedKey:
    """`allowed` is the public API's scopes; the SCIM token (ADR-0101) passes its own."""
    clean = name.strip()
    if not 1 <= len(clean) <= 80:
        raise Invalid("name", "Give the key a name of 1 to 80 characters", field="name")
    wanted = sorted(set(scopes))
    unknown = [scope for scope in wanted if scope not in allowed]
    if not wanted or unknown:
        raise Invalid("scopes", "Choose at least one known scope", field="scopes")
    moment = now or datetime.now(UTC)
    if expires_at is not None and expires_at <= moment:
        raise Invalid("expires", "The expiry must be in the future", field="expires_at")
    # One creation at a time per organisation, so the count can't be raced past the limit.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"api-keys:{actor.organization_id}"},
    )
    active = await session.scalar(
        select(ApiKey.id)
        .where(
            ApiKey.revoked_at.is_(None),
            or_(ApiKey.expires_at.is_(None), ApiKey.expires_at > moment),
        )
        .limit(1)
        .offset(MAX_KEYS - 1)
    )
    if active is not None:
        raise Invalid("too-many", "Revoke a key first: 50 at most", field="name")
    public_id = secrets.token_hex(6)
    key = f"hv_{public_id}_{secrets.token_urlsafe(32)}"
    row = ApiKey(
        organization_id=actor.organization_id,
        name=clean,
        public_id=public_id,
        secret_hash=_hash(key),
        scopes=wanted,
        created_by=actor.user_id,
        expires_at=expires_at,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    await record(
        session,
        actor,
        "api_key.created",
        "api_key",
        row.id,
        details={
            "name": clean,
            "scopes": wanted,
            "expires_at": expires_at and expires_at.isoformat(),
        },
    )
    return CreatedKey(row=row, key=key)


async def list_keys(session: AsyncSession) -> list[ApiKey]:
    return list((await session.scalars(select(ApiKey).order_by(ApiKey.created_at.desc()))).all())


async def revoke_key(session: AsyncSession, actor: Actor, key_id: UUID) -> ApiKey:
    row = await session.get(ApiKey, key_id, with_for_update=True)
    if row is None:
        raise NotFound("api-key-not-found", "No such API key")
    if row.revoked_at is None:
        row.revoked_at, row.revoked_by = datetime.now(UTC), actor.user_id
        await session.flush()
        await record(
            session, actor, "api_key.revoked", "api_key", row.id, details={"name": row.name}
        )
    return row


async def authenticate(
    session: AsyncSession, presented: str, now: datetime | None = None
) -> KeyPrincipal | None:
    """The key's principal, or None for anything that isn't a live key (no detail is given
    away: unknown, wrong, revoked, expired and suspended all look the same)."""
    match = _KEY.fullmatch(presented)
    if match is None:
        return None
    found = (
        (
            await session.execute(
                text("SELECT * FROM api_key_lookup(:public_id)"), {"public_id": match.group(1)}
            )
        )
        .mappings()
        .first()
    )
    if found is None or not hmac.compare_digest(bytes(found["secret_hash"]), _hash(presented)):
        return None
    moment = now or datetime.now(UTC)
    expired = found["expires_at"] is not None and found["expires_at"] <= moment
    if found["revoked_at"] is not None or expired or not found["organization_active"]:
        return None
    await session.execute(text("SELECT api_key_touch(:id)"), {"id": found["id"]})
    return KeyPrincipal(
        key_id=found["id"],
        organization_id=found["organization_id"],
        scopes=frozenset(found["scopes"]),
    )
