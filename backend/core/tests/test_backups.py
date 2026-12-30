"""Backups, the parts that need no database (audit Q156; ADR-0139)."""

from __future__ import annotations

import base64
import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from hirevion_core.backups import crypto
from hirevion_core.backups.crypto import MAGIC, PIECE, SALT, TAG, Unreadable, lock, unlock
from hirevion_core.backups.database import Contents, Server, differences
from hirevion_core.backups.keeping import kept, name_of, taken_at
from hirevion_core.backups.service import Service
from hirevion_core.backups.settings import BackupSettings
from hirevion_core.backups.take import POOL, SETS, Vault, prune, take
from hirevion_core.backups.targets import FolderTarget, StoredFile
from hirevion_core.settings import CoreSettings

KEY = os.urandom(32)
NOW = datetime(2026, 12, 23, 20, 30, tzinfo=UTC)


@pytest.mark.parametrize("size", [0, 1, PIECE - 1, PIECE, PIECE + 1, 3 * PIECE])
def test_a_file_comes_back_as_it_was(tmp_path: Path, size: int) -> None:
    plain, sealed, back = tmp_path / "plain", tmp_path / "sealed", tmp_path / "back"
    plain.write_bytes(os.urandom(size))
    lock(KEY, plain, sealed)
    unlock(KEY, sealed, back)
    assert back.read_bytes() == plain.read_bytes()
    if size > 100:
        assert plain.read_bytes()[:100] not in sealed.read_bytes()


def _sealed(tmp_path: Path) -> bytes:
    plain, sealed = tmp_path / "plain", tmp_path / "sealed"
    plain.write_bytes(os.urandom(3 * PIECE))
    lock(KEY, plain, sealed)
    return sealed.read_bytes()


def test_a_changed_cut_or_reordered_file_never_opens(tmp_path: Path) -> None:
    good = _sealed(tmp_path)
    head, piece = len(MAGIC) + SALT, PIECE + TAG
    first, second = good[head : head + piece], good[head + piece : head + 2 * piece]
    broken = {
        "another byte": good[:-1] + bytes([good[-1] ^ 1]),
        "the header": good[:10] + bytes([good[10] ^ 1]) + good[11:],
        "a piece missing at the end": good[: head + 2 * piece],
        "cut in a piece": good[: head + piece + 100],
        "pieces changed places": good[:head] + second + first + good[head + 2 * piece :],
        "not a backup": b"plain words",
        "nothing": b"",
    }
    for what, content in broken.items():
        path, out = tmp_path / "broken", tmp_path / "out"
        path.write_bytes(content)
        with pytest.raises(Unreadable):
            unlock(KEY, path, out)
        assert not out.exists(), what


def test_another_key_opens_nothing_and_the_same_file_is_never_locked_alike(tmp_path: Path) -> None:
    first = _sealed(tmp_path)
    lock(KEY, tmp_path / "plain", tmp_path / "sealed")
    assert (tmp_path / "sealed").read_bytes()[len(MAGIC) :] != first[len(MAGIC) :]
    with pytest.raises(Unreadable):
        unlock(os.urandom(32), tmp_path / "sealed", tmp_path / "out")
    assert (
        crypto.file_name(KEY, "ab")
        == crypto.file_name(KEY, "ab")
        != crypto.file_name(os.urandom(32), "ab")
    )


def test_the_newest_of_each_day_week_and_month_stays() -> None:
    names = [name_of(NOW - timedelta(days=back, hours=h)) for back in range(200) for h in (0, 5)]
    stay = kept(names, daily=7, weekly=4, monthly=3)
    days = sorted({taken_at(name).date().isoformat() for name in stay}, reverse=True)
    assert days == [
        *(f"2026-12-{day}" for day in range(23, 16, -1)),
        "2026-12-13",  # the last day of an earlier week
        "2026-12-06",
        "2026-11-30",
        "2026-10-31",
    ]
    # The newest of its day; and today's one before, which was restored already.
    assert {name for name in stay if taken_at(name).hour != 20} == {names[1]}
    # After a long pause, what is left stays; the newest always does.
    old = [name_of(NOW - timedelta(days=400))]
    assert kept(old, daily=1, weekly=0, monthly=0) == set(old)


class MemoryFiles:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files, self.read = files, 0

    def list(self) -> Iterator[StoredFile]:
        for name, data in sorted(self.files.items()):
            yield StoredFile(name, len(data), str(hash(data)), "text/plain")

    def download(self, name: str, to: Path) -> bool:
        self.read += 1
        to.write_bytes(self.files[name])
        return True


class NoDatabase(Server):
    """Stands in for PostgreSQL: a dump is a few bytes."""

    async def dump(self, to: Path) -> Contents:
        to.write_bytes(b"dump of " + os.urandom(8))
        return Contents("0061", 1, ("jobs",), {"jobs": 3})


def settings(folder: Path, **more: object) -> BackupSettings:
    key = base64.b64encode(KEY).decode()
    return BackupSettings(_env_file=None, **{"key": key, "folder": folder, **more})  # type: ignore[arg-type]


@pytest.fixture
def core() -> CoreSettings:
    values = dict.fromkeys(
        ("postgres_password", "postgres_app_password", "postgres_relay_password"), "x"
    )
    return CoreSettings(_env_file=None, postgres_user="owner", **values)  # type: ignore[arg-type]


async def test_a_backup_reads_only_new_files_and_drops_what_nobody_needs(
    tmp_path: Path, core: CoreSettings
) -> None:
    rule = settings(tmp_path / "vault", keep_daily=2, keep_weekly=0, keep_monthly=0)
    vault = Vault(FolderTarget(rule.folder), KEY)
    files = MemoryFiles({"a/cv.txt": b"Asha's resume", "b/copy.txt": b"Asha's resume", "c": b"x"})
    server = NoDatabase(core)
    first = await take(rule, server, vault, files, NOW)
    assert (first.new_files, files.read) == (2, 3), "the same content is stored once"
    files.files["d"] = b"new"
    del files.files["c"]
    second = await take(rule, server, vault, files, NOW + timedelta(days=1))
    assert (second.new_files, files.read, second.removed) == (1, 4, ())
    assert len(list(vault.target.names(POOL))) == 3
    third = await take(rule, server, vault, files, NOW + timedelta(days=2))
    assert third.removed == (first.name,)
    assert vault.sets() == [second.name, third.name]
    assert len(list(vault.target.names(POOL))) == 2, "`c` was only in the first"
    # Nothing in the target says what it holds.
    everything = b"".join(p.read_bytes() for p in rule.folder.rglob("*") if p.is_file())
    assert b"Asha" not in everything and b"cv.txt" not in everything
    for record in vault.manifest(third.name, tmp_path).files:
        vault.open_file(record, tmp_path / "back", tmp_path)
        assert (tmp_path / "back").read_bytes() == files.files[record.name]


async def test_no_file_is_removed_while_a_kept_backup_cant_be_read(
    tmp_path: Path, core: CoreSettings
) -> None:
    rule = settings(tmp_path / "vault", keep_daily=2, keep_weekly=0, keep_monthly=0)
    vault = Vault(FolderTarget(rule.folder), KEY)
    files, server = MemoryFiles({"a": b"1"}), NoDatabase(core)
    names = [
        (await take(rule, server, vault, files, NOW + timedelta(days=day))).name for day in (0, 1)
    ]
    (rule.folder / SETS / names[1] / "manifest.enc").write_bytes(b"damaged")
    files.files = {"b": b"2"}
    third = await take(rule, server, vault, files, NOW + timedelta(days=2))
    assert third.removed == (names[0],)
    assert len(list(vault.target.names(POOL))) == 2


def test_a_set_that_was_never_finished_isnt_one_and_goes(tmp_path: Path) -> None:
    rule = settings(tmp_path / "vault")
    target = FolderTarget(rule.folder)
    (tmp_path / "x").write_bytes(b"half")
    for age in (timedelta(hours=2), timedelta(days=2)):
        target.put(f"{SETS}/{name_of(NOW - age)}/database.enc", tmp_path / "x")
    vault = Vault(target, KEY)
    assert vault.sets() == []
    prune(rule, vault, tmp_path, NOW)
    assert [name.split("/")[1] for name in target.names(SETS)] == [
        name_of(NOW - timedelta(hours=2))
    ]


def test_a_folder_target_stays_in_its_folder(tmp_path: Path) -> None:
    target = FolderTarget(tmp_path / "vault")
    with pytest.raises(ValueError, match="not a name"):
        target.delete("../elsewhere")


def test_what_differs_after_a_restore_is_named() -> None:
    before = Contents("0061", 9, ("jobs", "users"), {"jobs": 3, "users": 2})
    assert differences(before, before) == []
    after = Contents("0060", 8, ("users",), {"jobs": 1, "users": 2, "more": 0})
    assert differences(before, after) == [
        "migration 0061 was backed up, 0060 restored",
        "9 security policies backed up, 8 back",
        "jobs: its row-level security differs",
        "jobs: 3 rows backed up, 1 restored",
        "more: None rows backed up, 0 restored",
    ]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("key", "short"),
        ("key", base64.b64encode(b"x" * 16).decode()),
        ("at", "25:00"),
        ("test_database", "hirevion"),
        ("test_database", "x; drop_restore_test"),
        ("azure_account", "one"),
    ],
)
def test_settings_that_would_go_wrong_are_refused(tmp_path: Path, field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        settings(tmp_path, **{field: value})


async def test_the_round_does_what_is_due(tmp_path: Path, core: CoreSettings) -> None:
    done: list[str] = []
    runs: dict[str, datetime | None] = {"backup": None, "restore_test": None}
    works = {"backup": True, "restore_test": True}
    now = NOW + timedelta(minutes=5)

    class Watched(Service):
        async def backup(self) -> bool:
            done.append("backup")
            if works["backup"]:
                runs["backup"] = now
            return works["backup"]

        async def test(self) -> bool:
            done.append("test")
            if works["restore_test"]:
                runs["restore_test"] = now
            return works["restore_test"]

        async def last(self, kind: str, *, good: bool = True) -> datetime | None:
            return runs[kind]

    service = Watched(
        settings(tmp_path), core, FolderTarget(tmp_path), MemoryFiles({}), lambda: now
    )
    assert await service.round() == NOW + timedelta(days=1)
    assert done == ["backup", "test"]
    now += timedelta(hours=3)
    await service.round()
    assert done == ["backup", "test"], "nothing is due"
    now = NOW + timedelta(days=1, minutes=1)
    works["backup"] = False
    assert await service.round() - now == timedelta(minutes=30), "a failed one is tried again"
    works["backup"] = True
    await service.round()
    assert done == ["backup", "test", "backup", "backup", "test"]
