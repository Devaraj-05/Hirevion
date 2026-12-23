"""Creating, changing and removing integrations (D6-2; ADR-0064). Audited; credentials are
sealed (`crypto`) and never returned or written to the audit log."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid, NotFound
from hirevion_core.integrations import adapters
from hirevion_core.integrations.crypto import IntegrationSettings, seal
from hirevion_core.integrations.model import AdapterError
from hirevion_core.models import Integration, IntegrationRun

UNSET: Any = object()
ADDRESSES = ("base_url", "token_url", "auth")
"""The settings that decide where the credentials are sent, and how."""


def describe(row: Integration) -> dict[str, Any]:
    return {
        "id": row.id,
        "provider": row.provider,
        "name": row.name,
        "config": row.config,
        "has_secrets": bool(row.sealed_secrets),
        "enabled": row.enabled,
        "last_sync_at": row.last_sync_at,
        "last_error": row.last_error,
        "created_at": row.created_at,
    }


def _config(provider: str, config: dict[str, Any]) -> dict[str, Any]:
    try:
        return adapters.validate(provider, config)
    except AdapterError as error:
        raise Invalid("config", str(error), field="config") from error


def _secrets(provider: str, secrets: dict[str, str]) -> dict[str, str]:
    wanted = adapters.secret_fields(provider)
    clean = {k: str(v) for k, v in secrets.items() if k in wanted and str(v).strip()}
    missing = [k for k in wanted if k not in clean]
    if missing:
        raise Invalid("secrets", f"Give the credentials: {', '.join(missing)}", field="secrets")
    return clean


def _name(name: str) -> str:
    clean = name.strip()
    if not 1 <= len(clean) <= 80:
        raise Invalid("name", "Give a name of 1 to 80 characters", field="name")
    return clean


async def create_integration(
    session: AsyncSession,
    actor: Actor,
    settings: IntegrationSettings,
    *,
    provider: str,
    name: str,
    config: dict[str, Any],
    secrets: dict[str, str],
) -> Integration:
    if provider not in adapters.PROVIDERS:
        raise Invalid("provider", "Unknown provider", field="provider")
    row = Integration(
        organization_id=actor.organization_id,
        provider=provider,
        name=_name(name),
        config=_config(provider, config),
        created_by=actor.user_id,
    )
    session.add(row)
    await session.flush()
    row.sealed_secrets = seal(settings, row.id, _secrets(provider, secrets))
    await session.flush()
    await session.refresh(row)
    await record(
        session,
        actor,
        "integration.created",
        "integration",
        row.id,
        details={"provider": provider, "name": row.name, "base_url": row.config.get("base_url")},
    )
    return row


async def get_integration(
    session: AsyncSession, integration_id: UUID, *, lock: bool = False
) -> Integration:
    row = await session.get(Integration, integration_id, with_for_update=lock)
    if row is None:
        raise NotFound("integration-not-found", "No such integration")
    return row


async def update_integration(
    session: AsyncSession,
    actor: Actor,
    settings: IntegrationSettings,
    integration_id: UUID,
    *,
    name: Any = UNSET,
    config: Any = UNSET,
    secrets: Any = UNSET,
    enabled: Any = UNSET,
) -> Integration:
    row = await get_integration(session, integration_id, lock=True)
    changed: list[str] = []
    if name is not UNSET:
        row.name = _name(name)
        changed.append("name")
    if config is not UNSET:
        new = _config(row.provider, config)
        moves = any(new.get(k) != row.config.get(k) for k in ADDRESSES)
        if moves and secrets is UNSET:
            # The stored token must never follow the integration to another address.
            raise Invalid(
                "secrets-required",
                "Enter the credentials again when the address or sign-in changes",
                field="secrets",
            )
        row.config = new
        changed.append("config")
    if secrets is not UNSET:
        row.sealed_secrets = seal(settings, row.id, _secrets(row.provider, secrets))
        changed.append("credentials")
    if enabled is not UNSET:
        row.enabled = bool(enabled)
        changed.append("enabled")
    await session.flush()
    await session.refresh(row)
    if changed:
        await record(
            session,
            actor,
            "integration.changed",
            "integration",
            row.id,
            details={"changed": changed, "enabled": row.enabled},
        )
    return row


async def record_test(
    session: AsyncSession, actor: Actor, integration_id: UUID, *, works: bool
) -> None:
    """A test sends the credentials to the ATS, so who asked for it is on record."""
    await record(
        session,
        actor,
        "integration.tested",
        "integration",
        integration_id,
        details={"works": works},
    )


async def delete_integration(session: AsyncSession, actor: Actor, integration_id: UUID) -> None:
    """Removes the connection, its links and its run history; the jobs and candidates it
    brought stay."""
    row = await get_integration(session, integration_id, lock=True)
    await session.delete(row)
    await session.flush()
    await record(
        session,
        actor,
        "integration.deleted",
        "integration",
        integration_id,
        details={"provider": row.provider, "name": row.name},
    )


async def list_integrations(session: AsyncSession) -> list[Integration]:
    return list((await session.scalars(select(Integration).order_by(Integration.created_at))).all())


async def recent_runs(
    session: AsyncSession, integration_id: UUID, limit: int = 20
) -> list[IntegrationRun]:
    return list(
        (
            await session.scalars(
                select(IntegrationRun)
                .where(IntegrationRun.integration_id == integration_id)
                .order_by(IntegrationRun.started_at.desc())
                .limit(limit)
            )
        ).all()
    )
