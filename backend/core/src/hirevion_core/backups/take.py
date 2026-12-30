"""Taking a backup.

In the target:

```text
sets/20261223T203000Z/database.enc   the dump
sets/20261223T203000Z/manifest.enc   what is in it, and every stored file by name
sets/20261223T203000Z/summary.json   written last: without it the backup isn't one
files/3f/3f9c...enc                  each file of the object storage, once for all backups
```

Only the summary can be read without the key. It has times, sizes, hashes of the locked files and
the key's fingerprint, and nothing about anybody."""

from __future__ import annotations

import json
import logging
import tempfile
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from hirevion_core.backups.crypto import file_name, fingerprint, lock, sha256_of, unlock
from hirevion_core.backups.database import BackupError, Contents, Server
from hirevion_core.backups.keeping import kept, name_of, taken_at
from hirevion_core.backups.settings import BackupSettings
from hirevion_core.backups.targets import Files, Target

log = logging.getLogger(__name__)

SETS, POOL = "sets", "files"
DATABASE, MANIFEST, SUMMARY = "database.enc", "manifest.enc", "summary.json"
FORMAT = 1
# A set without a summary this old was given up, not one being written.
ABANDONED = timedelta(days=1)


@dataclass(frozen=True, slots=True)
class FileRecord:
    name: str
    size: int
    sha256: str
    content_type: str
    etag: str
    stored: str
    """Its name in the pool."""


@dataclass(frozen=True, slots=True)
class Manifest:
    created_at: str
    database: str
    contents: Contents
    dump_bytes: int
    dump_sha256: str
    files: list[FileRecord] = field(default_factory=list)

    def write(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self)), encoding="utf-8")

    @classmethod
    def read(cls, path: Path) -> Manifest:
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        found = data["contents"]
        return cls(
            created_at=data["created_at"],
            database=data["database"],
            contents=Contents(**{**found, "secured": tuple(found["secured"])}),
            dump_bytes=data["dump_bytes"],
            dump_sha256=data["dump_sha256"],
            files=[FileRecord(**one) for one in data["files"]],
        )


@dataclass(frozen=True, slots=True)
class Taken:
    name: str
    manifest: Manifest
    new_files: int
    new_bytes: int
    removed: tuple[str, ...]
    timings: dict[str, float]

    def details(self) -> dict[str, Any]:
        contents = self.manifest.contents
        return {
            "migration": contents.migration,
            "tables": len(contents.tables),
            "rows": contents.rows,
            "dump_bytes": self.manifest.dump_bytes,
            "files": len(self.manifest.files),
            "file_bytes": sum(one.size for one in self.manifest.files),
            "new_files": self.new_files,
            "new_bytes": self.new_bytes,
            "removed": list(self.removed),
            "timings": {name: round(value, 1) for name, value in self.timings.items()},
        }


def pool_path(stored: str) -> str:
    return f"{POOL}/{stored[:2]}/{stored}.enc"


class Vault:
    """The target, with its key: what is in it, and how to read it."""

    def __init__(self, target: Target, key: bytes) -> None:
        self.target, self.key = target, key

    def sets(self) -> list[str]:
        """The complete backups, oldest first."""
        return sorted(
            name.split("/")[1] for name in self.target.names(SETS) if name.endswith(f"/{SUMMARY}")
        )

    def summary(self, name: str, work: Path) -> dict[str, Any]:
        path = work / f"{name}.summary.json"
        self.target.get(f"{SETS}/{name}/{SUMMARY}", path)
        found: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return found

    def open(self, name: str, part: str, to: Path, work: Path) -> None:
        """One of a backup's own files: its hash compared with the summary's, then unlocked."""
        summary = self.summary(name, work)
        if summary["key"] != fingerprint(self.key):
            raise BackupError(f"{name} was locked with another key ({summary['key']})")
        sealed = work / f"{name}.{part}"
        self.target.get(f"{SETS}/{name}/{part}", sealed)
        try:
            if sha256_of(sealed) != summary["sealed"][part]["sha256"]:
                raise BackupError(f"{part} of {name} isn't what was written")
            unlock(self.key, sealed, to)
        finally:
            sealed.unlink(missing_ok=True)

    def manifest(self, name: str, work: Path) -> Manifest:
        path = work / f"{name}.manifest.json"
        self.open(name, MANIFEST, path, work)
        try:
            return Manifest.read(path)
        finally:
            path.unlink(missing_ok=True)

    def open_file(self, record: FileRecord, to: Path, work: Path) -> None:
        sealed = work / "file.enc"
        self.target.get(pool_path(record.stored), sealed)
        try:
            unlock(self.key, sealed, to)
        finally:
            sealed.unlink(missing_ok=True)


def _files(
    vault: Vault, files: Files, earlier: Iterable[FileRecord], work: Path
) -> tuple[list[FileRecord], int, int]:
    """Every stored file, with the ones the pool didn't have put there. A file unchanged since the
    last backup isn't read again."""
    known = {(one.name, one.etag): one for one in earlier}
    pool = set(vault.target.names(POOL))
    records: list[FileRecord] = []
    added = added_bytes = 0
    plain, sealed = work / "file", work / "file.enc"
    for file in files.list():
        before = known.get((file.name, file.etag))
        if before is not None and pool_path(before.stored) in pool:
            records.append(before)
            continue
        if not files.download(file.name, plain):
            continue  # deleted since the list was made
        sha256 = sha256_of(plain)
        stored = file_name(vault.key, sha256)
        path = pool_path(stored)
        if path not in pool:
            lock(vault.key, plain, sealed)
            vault.target.put(path, sealed)
            pool.add(path)
            added += 1
            added_bytes += plain.stat().st_size
        records.append(
            FileRecord(
                file.name, plain.stat().st_size, sha256, file.content_type, file.etag, stored
            )
        )
    for path_ in (plain, sealed):
        path_.unlink(missing_ok=True)
    return records, added, added_bytes


async def take(
    settings: BackupSettings, server: Server, vault: Vault, files: Files, now: datetime
) -> Taken:
    """One backup, then the ones that are no longer kept are removed."""
    timings: dict[str, float] = {}
    name = name_of(now)
    with tempfile.TemporaryDirectory(prefix="hirevion-backup-") as folder:
        work = Path(folder)
        started = time.perf_counter()
        dump = work / "database.dump"
        found = await server.dump(dump)
        timings["dump"] = time.perf_counter() - started

        # The files after the database: a file the database knows of is there by then.
        started = time.perf_counter()
        before = vault.sets()
        try:
            earlier = vault.manifest(before[-1], work).files if before else []
        except Exception:
            log.exception("The last backup's list can't be read: every file is read again")
            earlier = []
        records, new_files, new_bytes = _files(vault, files, earlier, work)
        timings["files"] = time.perf_counter() - started

        started = time.perf_counter()
        manifest = Manifest(
            created_at=now.astimezone(UTC).isoformat(timespec="seconds"),
            database=server.settings.postgres_db,
            contents=found,
            dump_bytes=dump.stat().st_size,
            dump_sha256=sha256_of(dump),
            files=records,
        )
        listing = work / "manifest.json"
        manifest.write(listing)
        sealed: dict[str, dict[str, Any]] = {}
        for part, plain in ((DATABASE, dump), (MANIFEST, listing)):
            locked = work / part
            lock(vault.key, plain, locked)
            plain.unlink()
            sealed[part] = {"sha256": sha256_of(locked), "bytes": locked.stat().st_size}
            vault.target.put(f"{SETS}/{name}/{part}", locked)
            locked.unlink()
        summary = work / SUMMARY
        summary.write_text(
            json.dumps(
                {
                    "format": FORMAT,
                    "created_at": manifest.created_at,
                    "key": fingerprint(vault.key),
                    "migration": found.migration,
                    "files": len(records),
                    "sealed": sealed,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        vault.target.put(f"{SETS}/{name}/{SUMMARY}", summary)
        timings["store"] = time.perf_counter() - started
        removed = prune(settings, vault, work, now)
    return Taken(name, manifest, new_files, new_bytes, tuple(removed), timings)


def prune(settings: BackupSettings, vault: Vault, work: Path, now: datetime) -> list[str]:
    """Removes the backups the rule no longer keeps, and the files none of the others has. If
    any that stays can't be read, no file is removed: it may need them."""
    complete = vault.sets()
    stay = kept(
        complete,
        daily=settings.keep_daily,
        weekly=settings.keep_weekly,
        monthly=settings.keep_monthly,
    )
    gone = [name for name in complete if name not in stay]
    present = list(vault.target.names(SETS))
    unfinished = {
        name.split("/")[1]
        for name in present
        if name.split("/")[1] not in complete and now - taken_at(name.split("/")[1]) > ABANDONED
    }
    for name in gone:  # the summary first: a half-removed backup must not look whole
        vault.target.delete(f"{SETS}/{name}/{SUMMARY}")
    for path in present:
        if path.split("/")[1] in {*gone, *unfinished}:
            vault.target.delete(path)
    try:
        needed = {
            pool_path(one.stored) for name in stay for one in vault.manifest(name, work).files
        }
    except Exception:
        log.exception("A backup's list can't be read: no stored file is removed")
        return gone
    if gone or unfinished:
        for path in list(vault.target.names(POOL)):
            if path not in needed:
                vault.target.delete(path)
    return gone
