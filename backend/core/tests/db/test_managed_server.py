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
from hirevion_core.settings import AUTH_ROLE, PROTECTED_ROLE, SCHEDULER_ROLE, CoreSettings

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
        # On a server of its own the operator makes the roles, and so it does here when the server
        # is new. On one that other tests used, the superuser made them.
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
            # The protected details were handed to their own role (migration 0063, ADR-0143).
            owners = await conn.scalars(
                text(
                    "SELECT pg_get_userbyid(relowner) FROM pg_class "
                    "WHERE relnamespace = 'protected_details'::regnamespace AND relkind = 'r' "
                    "UNION SELECT pg_get_userbyid(proowner) FROM pg_proc "
                    "WHERE pronamespace = 'protected_details'::regnamespace"
                )
            )
            assert list(owners) == [PROTECTED_ROLE]
            # What the functions' owners were allowed for the migration is gone after it.
            for role, schema in (
                (AUTH_ROLE, "public"),
                (SCHEDULER_ROLE, "public"),
                (PROTECTED_ROLE, "public"),
                (PROTECTED_ROLE, "protected_details"),
            ):
                may = await conn.scalar(
                    text("SELECT has_schema_privilege(:role, :schema, 'CREATE')"),
                    {"role": role, "schema": schema},
                )
                assert may is False, (role, schema)
    finally:
        await engine.dispose()
