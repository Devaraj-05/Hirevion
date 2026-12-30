"""`hv create-super-admin`, `hv seed-identity`, `hv worker` and `hv reset-limits` (SP-02), and
`hv sso-dev` (D4-2) and `hv scim-dev` (D4-4)."""

from __future__ import annotations

import asyncio
from uuid import UUID

from redis.asyncio import Redis

from hirevion_core.db.session import create_database
from hirevion_core.identity.bootstrap import (
    SeedResult,
    create_super_admin,
    seed_identity,
    seed_scim_token,
    seed_sso,
)
from hirevion_core.identity.oidc import OidcClient
from hirevion_core.identity.settings import load_identity_settings
from hirevion_core.mail.runner import run_workers
from hirevion_core.ratelimit import reset_limits
from hirevion_core.settings import load_core_settings


async def invite_super_admin(email: str, name: str) -> str:
    db = create_database(load_core_settings(), "app")
    try:
        return await create_super_admin(
            db, email=email, name=name, settings=load_identity_settings()
        )
    finally:
        await db.dispose()


async def seed(password: str, environment: str, *, second: bool = False) -> SeedResult:
    core = load_core_settings()
    admin, db = create_database(core, "admin"), create_database(core, "app")
    try:
        return await seed_identity(
            admin,
            db,
            password=password,
            environment=environment,
            settings=load_identity_settings(),
            second=second,
        )
    finally:
        await db.dispose()
        await admin.dispose()


async def connect_local_sso(
    environment: str, issuer: str, client_id: str, client_secret: str
) -> UUID:
    """Connects the seeded organisation to the local Keycloak; returns the connection's id."""
    core = load_core_settings()
    admin, db = create_database(core, "admin"), create_database(core, "app")
    try:
        return await seed_sso(
            admin,
            db,
            environment=environment,
            settings=load_identity_settings(),
            # The local Keycloak is on this PC, over plain http.
            oidc=OidcClient(allow_private=True),
            issuer=issuer,
            client_id=client_id,
            client_secret=client_secret,
        )
    finally:
        await db.dispose()
        await admin.dispose()


async def connect_local_saml(environment: str, metadata_xml: str) -> UUID:
    """Connects the seeded organisation to the local Keycloak by SAML; returns the connection's
    id. Keycloak's sign-in URL is plain http on this PC, which only local seeding allows."""
    core = load_core_settings()
    admin, db = create_database(core, "admin"), create_database(core, "app")
    try:
        return await seed_sso(
            admin,
            db,
            environment=environment,
            settings=load_identity_settings().model_copy(update={"sso_allow_private": True}),
            oidc=OidcClient(allow_private=True),
            metadata_xml=metadata_xml,
        )
    finally:
        await db.dispose()
        await admin.dispose()


async def work() -> None:
    """Runs until cancelled (Ctrl+C)."""
    await run_workers(load_core_settings(), asyncio.Event())


async def reset_rate_limits() -> int:
    """Clears every rate limit and sign-in lockout in the local Valkey."""
    redis = Redis.from_url(load_core_settings().valkey_url())
    try:
        return await reset_limits(redis)
    finally:
        await redis.aclose()


async def issue_local_scim_token(environment: str) -> str:
    """Issues the seeded organisation's SCIM token, as its admin would; returns it."""
    core = load_core_settings()
    admin, db = create_database(core, "admin"), create_database(core, "app")
    try:
        return await seed_scim_token(admin, db, environment=environment)
    finally:
        await db.dispose()
        await admin.dispose()
