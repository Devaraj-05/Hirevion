"""The database's part of a backup: one snapshot, dumped and counted at the same moment, and what
a restored copy is compared by."""

from __future__ import annotations

import asyncio
import os
import subprocess
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from hirevion_core.db.rls import identifier
from hirevion_core.settings import CoreSettings

COUNTS = """
SELECT CASE n.nspname WHEN 'public' THEN '' ELSE n.nspname || '.' END || c.relname,
       (xpath('/row/n/text()', query_to_xml(
           format('SELECT count(*) AS n FROM %I.%I', n.nspname, c.relname), false, true, ''
       )))[1]::text::bigint
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\\_%'
   AND c.relkind IN ('r', 'p')
"""
SECURED = """
SELECT CASE n.nspname WHEN 'public' THEN '' ELSE n.nspname || '.' END || c.relname
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relrowsecurity AND c.relforcerowsecurity ORDER BY 1
"""


class BackupError(Exception):
    """A backup, or the check of one, couldn't be done."""


@dataclass(frozen=True, slots=True)
class Contents:
    """What is in a database: enough to tell whether a copy is whole."""

    migration: str
    policies: int
    secured: tuple[str, ...]
    """The tables whose row-level security is on and forced."""
    tables: dict[str, int]
    """Each table's rows."""

    @property
    def rows(self) -> int:
        return sum(self.tables.values())


async def contents(conn: AsyncConnection) -> Contents:
    migration = await conn.scalar(text("SELECT version_num FROM alembic_version"))
    policies = await conn.scalar(text("SELECT count(*) FROM pg_policies"))
    secured = (await conn.scalars(text(SECURED))).all()
    rows = await conn.execute(text(COUNTS))
    return Contents(
        str(migration), int(policies or 0), tuple(secured), {name: int(n) for name, n in rows}
    )


def differences(expected: Contents, found: Contents) -> list[str]:
    problems = []
    if expected.migration != found.migration:
        problems.append(f"migration {expected.migration} was backed up, {found.migration} restored")
    if expected.policies != found.policies:
        problems.append(f"{expected.policies} security policies backed up, {found.policies} back")
    for table in sorted(set(expected.secured) ^ set(found.secured)):
        problems.append(f"{table}: its row-level security differs")
    for table in sorted(set(expected.tables) | set(found.tables)):
        before, after = expected.tables.get(table), found.tables.get(table)
        if before != after:
            problems.append(f"{table}: {before} rows backed up, {after} restored")
    return problems


@dataclass(frozen=True, slots=True)
class Server:
    """A PostgreSQL server, reached as the role that owns the database."""

    settings: CoreSettings

    def engine(self, database: str | None = None, isolation: str | None = None) -> AsyncEngine:
        options = {"isolation_level": isolation} if isolation else {}
        return create_async_engine(
            self.settings.database_url("admin", database), poolclass=NullPool, **options
        )

    async def tool(self, *command: str) -> None:
        """One of PostgreSQL's own programs. The password goes through the environment: a command
        line is there for every process of the machine to read."""
        await asyncio.to_thread(self._run, command)

    def _run(self, command: Sequence[str]) -> None:
        s = self.settings
        environment = {
            **os.environ,
            "PGHOST": s.postgres_host,
            "PGPORT": str(s.postgres_port),
            "PGUSER": s.postgres_user,
            "PGPASSWORD": s.postgres_password.get_secret_value(),
        }
        try:
            done = subprocess.run(  # noqa: S603 - fixed programs with our own arguments, no shell
                list(command), env=environment, check=False, capture_output=True, text=True
            )
        except FileNotFoundError as error:
            raise BackupError(f"{command[0]} isn't installed here") from error
        if done.returncode != 0:
            said = " / ".join(done.stderr.strip().splitlines()[-3:])
            raise BackupError(f"{command[0]} failed: {said[:500]}")

    async def execute(self, *statements: str, database: str = "postgres") -> None:
        """Statements that can't run in a transaction (CREATE and DROP DATABASE)."""
        engine = self.engine(database, "AUTOCOMMIT")
        try:
            async with engine.connect() as conn:
                for statement in statements:
                    await conn.execute(text(statement))
        finally:
            await engine.dispose()

    async def dump(self, to: Path) -> Contents:
        """The whole database at one moment, while others go on writing: the counts and the dump
        read the same exported snapshot."""
        engine = self.engine(isolation="REPEATABLE READ")
        try:
            async with engine.connect() as conn, conn.begin():
                snapshot = await conn.scalar(text("SELECT pg_export_snapshot()"))
                found = await contents(conn)
                await self.tool(
                    "pg_dump",
                    "--format=custom",
                    f"--snapshot={snapshot}",
                    f"--file={to}",
                    f"--dbname={self.settings.postgres_db}",
                )
            return found
        finally:
            await engine.dispose()

    @asynccontextmanager
    async def scratch(self, database: str) -> AsyncIterator[AsyncEngine]:
        """An empty database that is gone afterwards, whatever happens."""
        name = identifier(database)
        drop = f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"
        await self.execute(drop, f"CREATE DATABASE {name}")
        engine = self.engine(name)
        try:
            yield engine
        finally:
            await engine.dispose()
            await self.execute(drop)
