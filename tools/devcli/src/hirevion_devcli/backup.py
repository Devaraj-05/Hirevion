"""`hv backup`, `hv restore` and `hv dr-drill`: local backup and recovery (SP-23 D7-3, ADR-0068).

A backup is a folder with three things:

- `database.dump`: `pg_dump --format=custom` of the application database, taken inside the
  Postgres container with its own tools (no client to install, and the versions always match).
- `blobs/`: every blob of the storage container (resumes, JDs, recordings, logos). Each file is
  named by the SHA-256 of its blob name, so names Windows can't hold (`CON`, a trailing dot, two
  names differing only in case) back up safely; the manifest keeps the real names.
- `manifest.json`: the migration, the RLS policy count and each table's rows, counted before and
  after the dump and equal (so they are the dump's); the dump's SHA-256; and each blob's size,
  SHA-256 and content type.

Valkey is not backed up: it holds rate limits, live interview state and event streams that are
rebuilt or replayed from Postgres (the outbox). `.env` is not either: it holds the secrets,
including the keys that seal stored credentials, and is kept apart (a password manager).

Every restore goes into a database of its own first and is checked there: the same migration,
RLS policies and row counts, and every organisation's audit hash chain intact. The drill then
deletes it; `hv restore` swaps it in by renaming, so a failed restore never leaves the live
database empty.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient, ContentSettings
from sqlalchemy import text

from hirevion_core.audit import AuditService
from hirevion_core.db.session import create_database
from hirevion_core.settings import load_core_settings

from .stack import compose_command

DEFAULT_FOLDER = Path("infrastructure/local/data/backups")
MIGRATIONS = Path("backend/migrations/versions")
DUMP = "database.dump"
BLOBS = "blobs"
MANIFEST = "manifest.json"
DRILL_DATABASE = "hirevion_drill"
_NAME = re.compile(r"[a-z_][a-z0-9_]{0,50}")
_CHUNK = 1 << 20
_ATTEMPTS = 3

INVENTORY_SQL = """
SELECT 'migration', version_num FROM alembic_version
UNION ALL
SELECT 'policies', count(*)::text FROM pg_policies
UNION ALL
SELECT 'table:' || c.relname,
       (xpath('/row/n/text()', query_to_xml(
           format('SELECT count(*) AS n FROM %I.%I', n.nspname, c.relname), false, true, ''
       )))[1]::text
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p');
"""


class BackupError(Exception):
    """A backup, restore or check couldn't be done."""


class Run(Protocol):
    def __call__(
        self,
        command: list[str],
        *,
        input: bytes | None = None,
        stdin_from: Path | None = None,
        stdout_to: Path | None = None,
    ) -> bytes: ...


def run(
    command: list[str],
    *,
    input: bytes | None = None,
    stdin_from: Path | None = None,
    stdout_to: Path | None = None,
) -> bytes:
    """Runs a fixed command (never a shell on this side), streaming files in and out."""
    with contextlib.ExitStack() as files:
        source = files.enter_context(stdin_from.open("rb")) if stdin_from else None
        out = files.enter_context(stdout_to.open("wb")) if stdout_to else None
        done = subprocess.run(  # noqa: S603 - a fixed docker command
            command,
            input=input if source is None else None,
            stdin=source,
            stdout=out if out is not None else subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    if done.returncode != 0:
        tail = done.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
        raise BackupError(f"{command[-1].split(' ')[0]} failed: {' / '.join(tail)}")
    return done.stdout or b""


def database_name(name: str) -> str:
    """`name`, if it is a plain lower-case identifier (it goes into a shell line)."""
    if not _NAME.fullmatch(name):
        raise BackupError(f"Not a database name this tool uses: {name!r}")
    return name


def _in_postgres(root: Path, script: str) -> list[str]:
    # -T: no terminal, so binary dumps pass through stdin and stdout untouched.
    return compose_command(root, ("core",), "exec", "-T", "postgres", "sh", "-c", script)


def dump_command(root: Path, database: str) -> list[str]:
    name = database_name(database)
    return _in_postgres(root, f'pg_dump -U "$POSTGRES_USER" --format=custom --dbname={name}')


def restore_command(root: Path, database: str) -> list[str]:
    name = database_name(database)
    return _in_postgres(root, f'pg_restore -U "$POSTGRES_USER" --exit-on-error --dbname={name}')


def psql_command(root: Path, database: str) -> list[str]:
    """psql reading its SQL from stdin, stopping at the first error."""
    name = database_name(database)
    return _in_postgres(root, f'psql -U "$POSTGRES_USER" -v ON_ERROR_STOP=1 -At -d {name} -f -')


@dataclass(frozen=True, slots=True)
class Inventory:
    migration: str
    policies: int
    tables: dict[str, int]


def parse_inventory(text: str) -> Inventory:
    values: dict[str, str] = {}
    tables: dict[str, int] = {}
    for line in text.strip().splitlines():
        key, sep, value = line.partition("|")
        if not sep:
            raise BackupError(f"Unexpected inventory line: {line[:80]!r}")
        if key.startswith("table:"):
            tables[key.removeprefix("table:")] = int(value)
        else:
            values[key] = value
    if "migration" not in values or "policies" not in values:
        raise BackupError("The inventory has no migration or policy count")
    return Inventory(values["migration"], int(values["policies"]), tables)


def inventory(root: Path, database: str, runner: Run = run) -> Inventory:
    output = runner(psql_command(root, database), input=INVENTORY_SQL.encode())
    return parse_inventory(output.decode("utf-8"))


def differences(expected: Inventory, found: Inventory) -> list[str]:
    problems = []
    if expected.migration != found.migration:
        problems.append(f"migration: {expected.migration} expected, {found.migration} found")
    if expected.policies != found.policies:
        problems.append(f"policies: {expected.policies} expected, {found.policies} found")
    for name in sorted(set(expected.tables) | set(found.tables)):
        if name not in found.tables:
            problems.append(f"{name}: table missing")
        elif name not in expected.tables:
            problems.append(f"{name}: missing from the expected tables")
        elif expected.tables[name] != found.tables[name]:
            problems.append(
                f"{name}: {expected.tables[name]} rows expected, {found.tables[name]} found"
            )
    return problems


def migration_head(root: Path) -> str:
    """The newest migration in the repository (`0032` for `0032_integrations.py`)."""
    numbers = sorted(p.name.split("_", 1)[0] for p in (root / MIGRATIONS).glob("[0-9]*_*.py"))
    if not numbers:
        raise BackupError(f"No migrations in {root / MIGRATIONS}")
    return numbers[-1]


@dataclass(frozen=True, slots=True)
class BlobRecord:
    name: str
    size: int
    sha256: str
    content_type: str


@dataclass(frozen=True, slots=True)
class Manifest:
    created_at: str
    database: str
    inventory: Inventory
    dump_bytes: int
    dump_sha256: str
    blobs: list[BlobRecord] = field(default_factory=list)

    def write(self, folder: Path) -> None:
        data = asdict(self)
        (folder / MANIFEST).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    @classmethod
    def read(cls, folder: Path) -> Manifest:
        try:
            data: dict[str, Any] = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
            return cls(
                created_at=data["created_at"],
                database=data["database"],
                inventory=Inventory(**data["inventory"]),
                dump_bytes=data["dump_bytes"],
                dump_sha256=data["dump_sha256"],
                blobs=[BlobRecord(**b) for b in data["blobs"]],
            )
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise BackupError(f"{folder} has no readable {MANIFEST}") from error


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def blob_file(folder: Path, name: str) -> Path:
    """Where blob `name`'s copy lives: a file named by the name's SHA-256, never by the name."""
    return folder / BLOBS / hashlib.sha256(name.encode("utf-8")).hexdigest()


class BlobStore(Protocol):
    def names(self) -> list[tuple[str, str]]: ...
    def download(self, name: str, target: Path) -> None: ...
    def upload(self, name: str, source: Path, content_type: str) -> None: ...


def backup_blobs(store: BlobStore, folder: Path) -> list[BlobRecord]:
    (folder / BLOBS).mkdir(parents=True, exist_ok=True)
    records = []
    for name, content_type in sorted(store.names()):
        target = blob_file(folder, name)
        store.download(name, target)
        records.append(BlobRecord(name, target.stat().st_size, sha256_of(target), content_type))
    return records


def verify_files(folder: Path, manifest: Manifest) -> None:
    """Refuses a backup whose dump or any blob copy no longer has its recorded hash."""
    dump = folder / DUMP
    if not dump.is_file() or sha256_of(dump) != manifest.dump_sha256:
        raise BackupError(f"{dump} is missing or doesn't match the manifest")
    for record in manifest.blobs:
        source = blob_file(folder, record.name)
        if not source.is_file() or sha256_of(source) != record.sha256:
            raise BackupError(f"The backup's copy of {record.name} is missing or damaged")


def restore_blobs(store: BlobStore, folder: Path, records: Sequence[BlobRecord]) -> None:
    for record in records:
        store.upload(record.name, blob_file(folder, record.name), record.content_type)


def check_blobs(store: BlobStore, records: Sequence[BlobRecord], scratch: Path) -> list[str]:
    """Downloads each blob again from `store` and compares it with the manifest."""
    problems = []
    present = dict(store.names())
    scratch.parent.mkdir(parents=True, exist_ok=True)
    for record in records:
        if record.name not in present:
            problems.append(f"blob {record.name}: missing after the restore")
            continue
        store.download(record.name, scratch)
        if sha256_of(scratch) != record.sha256:
            problems.append(f"blob {record.name}: its content differs from the backup")
    scratch.unlink(missing_ok=True)
    return problems


def extra_blobs(store: BlobStore, records: Sequence[BlobRecord]) -> list[str]:
    """Blobs in `store` that the backup doesn't have (added after it)."""
    known = {r.name for r in records}
    return sorted(name for name, _ in store.names() if name not in known)


def _sql(root: Path, script: str, runner: Run) -> None:
    runner(psql_command(root, "postgres"), input=script.encode())


def drop_database(root: Path, database: str, runner: Run = run) -> None:
    _sql(root, f"DROP DATABASE IF EXISTS {database_name(database)} WITH (FORCE);\n", runner)


def take_backup(
    root: Path, database: str, folder: Path, store: BlobStore, runner: Run = run
) -> Manifest:
    """Backs `database` and the blobs up into `folder` (created), with the manifest last.

    The counts are taken before and after the dump and must agree, so they are the dump's own;
    a database that keeps changing is tried three times, then refused."""
    try:
        folder.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise BackupError(f"{folder} already exists: a backup never writes over another") from error
    dump = folder / DUMP
    for _ in range(_ATTEMPTS):
        before = inventory(root, database, runner)
        runner(dump_command(root, database), stdout_to=dump)
        if inventory(root, database, runner) == before:
            break
    else:
        raise BackupError(
            f"{database} kept changing during the dump; stop the API and workers, then back up"
        )
    manifest = Manifest(
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        database=database,
        inventory=before,
        dump_bytes=dump.stat().st_size,
        dump_sha256=sha256_of(dump),
        blobs=backup_blobs(store, folder),
    )
    manifest.write(folder)
    return manifest


def restore_and_check(
    root: Path,
    database: str,
    folder: Path,
    manifest: Manifest,
    runner: Run,
    chains: Callable[[str], list[str]],
) -> list[str]:
    """Restores the dump into `database` (created afresh), then compares it with the manifest
    and checks its audit chains. What doesn't match, one line each."""
    name = database_name(database)
    _sql(root, f"DROP DATABASE IF EXISTS {name} WITH (FORCE);\nCREATE DATABASE {name};\n", runner)
    runner(restore_command(root, name), stdin_from=folder / DUMP)
    return differences(manifest.inventory, inventory(root, name, runner)) + chains(name)


def swap_in(root: Path, database: str, restored: str, runner: Run = run) -> str:
    """Puts `restored` in `database`'s place; the old one is kept as `<database>_previous`."""
    live, new = database_name(database), database_name(restored)
    previous = database_name(f"{live}_previous")
    # Every name went through database_name(): plain lower-case identifiers only.
    _sql(
        root,
        f"DROP DATABASE IF EXISTS {previous} WITH (FORCE);\n"  # nosec B608
        f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{live}';\n"
        f"ALTER DATABASE {live} RENAME TO {previous};\n"
        f"ALTER DATABASE {new} RENAME TO {live};\n",
        runner,
    )
    return previous


@dataclass(frozen=True, slots=True)
class RestoreResult:
    problems: list[str]
    extra: list[str]
    previous: str | None


def restore(
    root: Path,
    database: str,
    folder: Path,
    live: BlobStore,
    *,
    runner: Run = run,
    chains: Callable[[str], list[str]],
    other_database: bool = False,
) -> RestoreResult:
    """Replaces `database` and the blobs with the backup's, checking everything before the
    live data is touched: the files' hashes, then a restored copy of the database."""
    manifest = Manifest.read(folder)
    if manifest.database != database and not other_database:
        raise BackupError(
            f"The backup is of {manifest.database}, not {database} (--other-database to allow)"
        )
    head = migration_head(root)
    if manifest.inventory.migration > head:
        raise BackupError(
            f"The backup is at migration {manifest.inventory.migration}, newer than this code"
            f" ({head}); check out the code it was taken with"
        )
    verify_files(folder, manifest)
    restored = f"{database_name(database)}_restoring"
    problems = restore_and_check(root, restored, folder, manifest, runner, chains)
    if problems:
        drop_database(root, restored, runner)
        return RestoreResult(problems, [], None)
    previous: str | None = swap_in(root, database, restored, runner)
    restore_blobs(live, folder, manifest.blobs)
    problems = check_blobs(live, manifest.blobs, folder / "check.tmp")
    if not problems and previous is not None:
        drop_database(root, previous, runner)
        previous = None
    return RestoreResult(problems, extra_blobs(live, manifest.blobs), previous)


@dataclass(frozen=True, slots=True)
class Scratch:
    """The drill's own blob container: created first, deleted at the end."""

    store: BlobStore
    create: Callable[[], None]
    delete: Callable[[], None]


@dataclass(slots=True)
class DrillResult:
    folder: Path
    kept: bool = True
    problems: list[str] = field(default_factory=list)
    timings: dict[str, float] = field(default_factory=dict)
    manifest: Manifest | None = None


def drill(
    root: Path,
    database: str,
    backups: Path,
    *,
    live: BlobStore,
    scratch: Scratch,
    run: Run = run,
    chains: Callable[[str], list[str]],
    keep: bool = False,
) -> DrillResult:
    """Backs up, restores into scratch copies, checks them and deletes them. The backup is
    deleted too after a clean drill unless `keep`; a failed drill keeps it for a look."""
    folder = backups / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    result = DrillResult(folder)
    started = time.perf_counter()
    manifest = take_backup(root, database, folder, live, run)
    result.manifest = manifest
    result.timings["backup"] = time.perf_counter() - started
    try:
        started = time.perf_counter()
        problems = restore_and_check(root, DRILL_DATABASE, folder, manifest, run, chains)
        scratch.create()
        try:
            restore_blobs(scratch.store, folder, manifest.blobs)
            result.timings["restore"] = time.perf_counter() - started
            started = time.perf_counter()
            problems += check_blobs(scratch.store, manifest.blobs, folder / "check.tmp")
            result.timings["checks"] = time.perf_counter() - started
        finally:
            scratch.delete()
        result.problems = problems
    finally:
        drop_database(root, DRILL_DATABASE, run)
    if not result.problems and not keep:
        shutil.rmtree(folder)
        result.kept = False
    return result


class AzureContainer:
    """A blob container on Azurite (or Azure), as a `BlobStore` the drill can create and delete."""

    def __init__(self, service: BlobServiceClient, container: str) -> None:
        self._container = service.get_container_client(container)

    def names(self) -> list[tuple[str, str]]:
        return [
            (blob.name, blob.content_settings.content_type or "application/octet-stream")
            for blob in self._container.list_blobs()
        ]

    def download(self, name: str, target: Path) -> None:
        with target.open("wb") as out:
            self._container.download_blob(name).readinto(out)

    def upload(self, name: str, source: Path, content_type: str) -> None:
        with source.open("rb") as data:
            self._container.upload_blob(
                name, data, overwrite=True, content_settings=ContentSettings(content_type)
            )

    def create(self) -> None:
        try:
            self._container.create_container()
        except ResourceExistsError as error:
            raise BackupError(f"The container {self._container.container_name} exists") from error

    def delete(self) -> None:
        try:
            self._container.delete_container()
        except ResourceNotFoundError:
            return


def drill_container() -> str:
    """A scratch container name of its own per drill (a deleted container's name stays taken
    for a while on Azure)."""
    return f"hirevion-drill-{datetime.now(UTC).strftime('%Y%m%dt%H%M%S')}"


def audit_chains(database: str) -> list[str]:
    """Every organisation's audit hash chain in `database`, recomputed; a line per broken one."""
    return asyncio.run(_audit_chains(database))


async def _audit_chains(database: str) -> list[str]:
    db = create_database(load_core_settings(), "admin", database_name(database))
    try:
        async with db.unscoped() as session:
            organizations = (
                await session.scalars(text("SELECT DISTINCT organization_id FROM audit_logs"))
            ).all()
            problems = []
            for organization in organizations:
                check = await AuditService().verify_chain(session, organization)
                if not check.ok:
                    problems.append(
                        f"audit chain of {organization}: broken at seq {check.first_bad_seq}"
                    )
            return problems
    finally:
        await db.dispose()
