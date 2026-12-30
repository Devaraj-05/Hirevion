"""Restoring the newest backup into a scratch database, and what makes it a good one:

1. every locked file is what was written, and opens with the key;
2. the database restores without an error, with the same migration, tables, rows, security
   policies and forced row-level security as when it was backed up;
3. today's migrations run on it, so today's code could work with it;
4. row-level security works in it: the application's own role sees nothing without an
   organisation, and no way past it is found (`db/isolation.py`);
5. every organisation's audit chain is unbroken;
6. some of the stored files, picked at random, are the same byte for byte.

Nothing it does touches the live database or its files."""

from __future__ import annotations

import json
import random
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from hirevion_core.audit import AuditService
from hirevion_core.backups.crypto import sha256_of
from hirevion_core.backups.database import BackupError, Contents, Server, contents, differences
from hirevion_core.backups.keeping import taken_at
from hirevion_core.backups.settings import BackupSettings
from hirevion_core.backups.take import DATABASE, FileRecord, Manifest, Vault
from hirevion_core.db.isolation import find_isolation_problems
from hirevion_core.db.migrate import migrate
from hirevion_core.settings import (
    APP_ROLE,
    AUTH_ROLE,
    PROTECTED_ROLE,
    RELAY_ROLE,
    SCHEDULER_ROLE,
    CoreSettings,
)

ROLES = (APP_ROLE, RELAY_ROLE, AUTH_ROLE, SCHEDULER_ROLE, PROTECTED_ROLE)
"""Every role the database names as an owner, in a grant or in a policy."""

_ROLE = """
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
        CREATE ROLE {role} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
END $$
"""


@dataclass(slots=True)
class Tested:
    backup: str
    age_seconds: float
    """How old the backup was: what would have been lost if the database had gone just then."""
    problems: list[str] = field(default_factory=list)
    timings: dict[str, float] = field(default_factory=dict)
    contents: Contents | None = None
    files_checked: int = 0

    @property
    def recovery_seconds(self) -> float:
        """Fetching, unlocking and restoring: how long the database would have been away."""
        return self.timings.get("fetch", 0) + self.timings.get("restore", 0)

    def details(self) -> dict[str, Any]:
        found = self.contents
        return {
            "recovery_point_seconds": round(self.age_seconds),
            "recovery_seconds": round(self.recovery_seconds, 1),
            "timings": {name: round(value, 1) for name, value in self.timings.items()},
            "tables": len(found.tables) if found else 0,
            "rows": found.rows if found else 0,
            "policies": found.policies if found else 0,
            "files_checked": self.files_checked,
            "problems": self.problems[:50],
        }


def scratch_server(settings: BackupSettings, core: CoreSettings) -> Server:
    if not settings.test_postgres_host:
        return Server(core)
    return Server(
        core.model_copy(
            update={
                "postgres_host": settings.test_postgres_host,
                "postgres_port": settings.test_postgres_port,
            }
        )
    )


async def _roles(conn: AsyncConnection) -> None:
    """A server that never had this database has none of the roles its grants name."""
    for role in ROLES:
        # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
        await conn.execute(text(_ROLE.format(role=role)))


async def _security(engine: AsyncEngine, found: Contents) -> list[str]:
    """Row-level security at work: with the application's role and no organisation, nothing."""
    async with engine.connect() as conn:
        problems = await find_isolation_problems(conn)
    async with engine.connect() as conn, conn.begin():
        # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text
        await conn.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))
        for table in ("candidates", "interviews", "documents"):
            # nosemgrep: python.sqlalchemy.security.audit.avoid-sqlalchemy-text.avoid-sqlalchemy-text  # noqa: E501
            seen = await conn.scalar(text(f"SELECT count(*) FROM {table}"))  # noqa: S608  # nosec B608
            if seen:
                problems.append(f"{table}: {seen} of {found.tables.get(table)} rows seen by anyone")
    return problems


async def _audit_chains(engine: AsyncEngine) -> list[str]:
    problems = []
    async with AsyncSession(engine) as session:
        ids = (await session.scalars(text("SELECT DISTINCT organization_id FROM audit_logs"))).all()
        for organization_id in ids:
            check = await AuditService().verify_chain(session, organization_id)
            if not check.ok:
                problems.append(
                    f"audit chain of {organization_id}: broken at entry {check.first_bad_seq}"
                )
    return problems


def _sample(
    vault: Vault, records: list[FileRecord], count: int, work: Path, pick: random.Random
) -> tuple[list[str], int]:
    problems = []
    chosen = pick.sample(records, min(count, len(records)))
    plain = work / "sample"
    for record in chosen:
        try:
            vault.open_file(record, plain, work)
            if sha256_of(plain) != record.sha256:
                problems.append(f"{record.name}: its copy differs")
        except Exception as error:
            problems.append(f"{record.name}: {error}")
        finally:
            plain.unlink(missing_ok=True)
    return problems, len(chosen)


async def check_newest(
    settings: BackupSettings,
    core: CoreSettings,
    vault: Vault,
    now: datetime,
    pick: random.Random | None = None,
) -> Tested:
    """Restores the newest backup and checks it. What is wrong is in `problems`; a restore that
    couldn't be done at all is one of them."""
    sets = vault.sets()
    if not sets:
        raise BackupError("There is no backup to restore")
    name = sets[-1]
    result = Tested(name, (now - taken_at(name)).total_seconds())

    async def step(key: str, started: float) -> None:
        result.timings[key] = time.perf_counter() - started

    with tempfile.TemporaryDirectory(prefix="hirevion-restore-") as folder:
        work = Path(folder)
        try:
            started = time.perf_counter()
            manifest = vault.manifest(name, work)
            result.contents = manifest.contents
            dump = work / "database.dump"
            vault.open(name, DATABASE, dump, work)
            if sha256_of(dump) != manifest.dump_sha256:
                raise BackupError("the dump isn't the one that was taken")
            await step("fetch", started)

            server = scratch_server(settings, core)
            async with server.scratch(settings.test_database) as engine:
                started = time.perf_counter()
                async with engine.begin() as conn:
                    await _roles(conn)
                await server.tool(
                    "pg_restore", "--exit-on-error", f"--dbname={settings.test_database}", str(dump)
                )
                await step("restore", started)

                started = time.perf_counter()
                async with engine.connect() as conn:
                    result.problems += differences(manifest.contents, await contents(conn))
                result.problems += await _security(engine, manifest.contents)
                result.problems += await _audit_chains(engine)
                await _forward(server, settings.test_database)
                more, result.files_checked = _sample(
                    vault,
                    manifest.files,
                    settings.sample_files,
                    work,
                    pick or random.Random(),  # noqa: S311
                )
                result.problems += more
                await step("checks", started)
        except Exception as error:
            result.problems.append(f"{type(error).__name__}: {error}"[:500])
    return result


async def _forward(server: Server, database: str) -> None:
    """Today's migrations on the restored copy. The live roles keep their passwords: `migrate`
    sets the ones it is given, which are the same."""
    try:
        await migrate(server.settings, database)
    except Exception as error:
        raise BackupError(f"today's migrations don't run on it: {error}") from error


def fetch(vault: Vault, name: str, to: Path, say: Callable[[str], None] = lambda _: None) -> None:
    """A backup, unlocked, as the folder `hv restore` puts back: for a real recovery."""
    to.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="hirevion-fetch-") as folder:
        work = Path(folder)
        manifest = vault.manifest(name, work)
        vault.open(name, DATABASE, to / "database.dump", work)
        (to / "blobs").mkdir()
        for number, record in enumerate(manifest.files, 1):
            plain = to / "blobs" / sha256(record.name.encode()).hexdigest()
            vault.open_file(record, plain, work)
            if sha256_of(plain) != record.sha256:
                raise BackupError(f"{record.name}: its copy differs")
            if number % 500 == 0:
                say(f"{number} of {len(manifest.files)} files")
    (to / "manifest.json").write_text(json.dumps(_plain(manifest), indent=2), encoding="utf-8")


def _plain(manifest: Manifest) -> dict[str, Any]:
    """The manifest as `hv restore` reads it (ADR-0068)."""
    found = manifest.contents
    return {
        "created_at": manifest.created_at,
        "database": manifest.database,
        "inventory": {
            "migration": found.migration,
            "policies": found.policies,
            "tables": {name: n for name, n in found.tables.items() if "." not in name},
        },
        "dump_bytes": manifest.dump_bytes,
        "dump_sha256": manifest.dump_sha256,
        "blobs": [
            {
                "name": one.name,
                "size": one.size,
                "sha256": one.sha256,
                "content_type": one.content_type,
            }
            for one in manifest.files
        ],
    }
