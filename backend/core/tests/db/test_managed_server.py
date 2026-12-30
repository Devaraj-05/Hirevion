"""The migrations as a managed server lets them run (ADR-0171): its administrator may make roles
and databases, but is no superuser. The other database tests connect as one, and wouldn't notice."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from hirevion_core.db.isolation import find_isolation_problems
from hirevion_core.db.migrate import migrate
from hirevion_core.settings import CoreSettings

pytestmark = pytest.mark.db

OPERATOR = "hirevion_test_operator"
DATABASE = "hirevion_test_managed"
PASSWORD = "made-up-password-of-a-test"  # noqa: S105


@pytest.fixture
async def managed(core_settings: CoreSettings) -> AsyncIterator[CoreSettings]:
    """Settings of an administrator like Azure's, with an empty database of its own."""
    server = create_async_engine(
        core_settings.database_url("admin", "postgres"), isolation_level="AUTOCOMMIT"
    )

    async def clear() -> None:
        async with server.connect() as conn:
            await conn.execute(text(f"DROP DATABASE IF EXISTS {DATABASE} WITH (FORCE)"))
            await conn.execute(text(f"DROP ROLE IF EXISTS {OPERATOR}"))

    await clear()
    async with server.connect() as conn:
        await conn.execute(
            text(
                f"CREATE ROLE {OPERATOR} LOGIN NOSUPERUSER CREATEROLE CREATEDB BYPASSRLS "
                f"PASSWORD '{PASSWORD}'"
            )
        )
        # On a server of its own the operator made these roles. Here the superuser did.
        ours = await conn.scalars(
            text(
                "SELECT rolname FROM pg_roles WHERE rolname LIKE 'hirevion\\_%' "
                "AND NOT rolsuper AND rolname <> :operator"
            ),
            {"operator": OPERATOR},
        )
        for role in list(ours):
            await conn.execute(
                text(f"GRANT {role} TO {OPERATOR} WITH ADMIN TRUE, INHERIT TRUE, SET TRUE")
            )
        await conn.execute(text(f"CREATE DATABASE {DATABASE} OWNER {OPERATOR}"))
    # Azure lets its administrator make the extensions on its list; here the superuser does it.
    inside = create_async_engine(core_settings.database_url("admin", DATABASE))
    async with inside.begin() as conn:
        await conn.execute(text("CREATE EXTENSION vector"))
    await inside.dispose()
    yield core_settings.model_copy(
        update={
            "postgres_user": OPERATOR,
            "postgres_password": SecretStr(PASSWORD),
            "postgres_db": DATABASE,
        }
    )
    await clear()
    await server.dispose()


async def test_an_administrator_without_superuser_can_migrate_again_and_again(
    managed: CoreSettings,
) -> None:
    await migrate(managed)
    await migrate(managed)  # every release runs them, also when there is nothing new
    engine = create_async_engine(managed.database_url("admin"))
    try:
        async with engine.connect() as conn:
            strong = await conn.scalar(text("SELECT rolsuper FROM pg_roles WHERE rolname = user"))
            assert strong is False
            assert await find_isolation_problems(conn) == []
            # What the lookup functions' owners were allowed for the migration is gone after it.
            for role in ("hirevion_auth", "hirevion_scheduler"):
                may = await conn.scalar(
                    text("SELECT has_schema_privilege(:role, 'public', 'CREATE')"), {"role": role}
                )
                assert may is False, role
    finally:
        await engine.dispose()
