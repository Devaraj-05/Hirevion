"""`hv backup`, `hv restore` and `hv dr-drill`: local backup and recovery (SP-23 D7-3, ADR-0068)."""

import hashlib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from hirevion_devcli import backup, cli
from hirevion_devcli.backup import (
    BackupError,
    BlobRecord,
    Inventory,
    Manifest,
    RestoreResult,
    backup_blobs,
    blob_file,
    check_blobs,
    database_name,
    differences,
    extra_blobs,
    parse_inventory,
    restore_blobs,
    verify_files,
)
from hirevion_devcli.cli import app

ROOT = Path("/repo")


class MemoryStore:
    """A blob container in memory."""

    def __init__(self, blobs: dict[str, tuple[bytes, str]] | None = None) -> None:
        self.blobs = dict(blobs or {})

    def names(self) -> list[tuple[str, str]]:
        return [(name, kind) for name, (_, kind) in sorted(self.blobs.items())]

    def download(self, name: str, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self.blobs[name][0])

    def upload(self, name: str, source: Path, content_type: str) -> None:
        self.blobs[name] = (source.read_bytes(), content_type)


def test_database_names_are_plain_identifiers() -> None:
    assert database_name("hirevion_drill") == "hirevion_drill"
    for bad in ("", "Hirevion", "a;drop", "a b", "x" * 60, '"x"', "$(id)"):
        with pytest.raises(BackupError):
            database_name(bad)


def test_postgres_commands_run_inside_the_container_with_its_own_user() -> None:
    dump = backup.dump_command(ROOT, "hirevion")
    assert dump[:2] == ["docker", "compose"] and dump[-4:-1] == ["postgres", "sh", "-c"]
    assert dump[-1] == 'pg_dump -U "$POSTGRES_USER" --format=custom --dbname=hirevion'
    restore = backup.restore_command(ROOT, "hirevion_drill")
    assert restore[-1] == ('pg_restore -U "$POSTGRES_USER" --exit-on-error --dbname=hirevion_drill')
    assert backup.psql_command(ROOT, "postgres")[-1] == (
        'psql -U "$POSTGRES_USER" -v ON_ERROR_STOP=1 -At -d postgres -f -'
    )
    assert "-T" in dump  # no terminal: the dump's bytes come through untouched


def test_an_inventory_is_read_from_psql_and_compared() -> None:
    found = parse_inventory("migration|0032\npolicies|57\ntable:jobs|54\ntable:candidates|238\n")
    assert found == Inventory("0032", 57, {"jobs": 54, "candidates": 238})
    same = Inventory("0032", 57, {"candidates": 238, "jobs": 54})
    assert differences(same, found) == []
    other = Inventory("0031", 56, {"jobs": 53, "users": 4})
    assert differences(other, found) == [
        "migration: 0031 expected, 0032 found",
        "policies: 56 expected, 57 found",
        "candidates: missing from the expected tables",
        "jobs: 53 rows expected, 54 found",
        "users: table missing",
    ]
    with pytest.raises(BackupError):
        parse_inventory("garbage")


def test_a_manifest_survives_json(tmp_path: Path) -> None:
    manifest = Manifest(
        created_at="2026-12-02T10:00:00+00:00",
        database="hirevion",
        inventory=Inventory("0032", 57, {"jobs": 54}),
        dump_bytes=10,
        dump_sha256="ab" * 32,
        blobs=[BlobRecord("org/a.pdf", 3, "cd" * 32, "application/pdf")],
    )
    manifest.write(tmp_path)
    assert Manifest.read(tmp_path) == manifest


def test_blob_copies_are_named_by_a_hash_so_any_name_backs_up(tmp_path: Path) -> None:
    names = ["Logo.png", "logo.png", "CON", "a.", "../x", "org/1/resume.pdf"]
    files = {blob_file(tmp_path, name) for name in names}
    assert len(files) == len(names)
    assert all(f.parent == tmp_path / "blobs" and len(f.name) == 64 for f in files)
    live = MemoryStore({name: (name.encode(), "text/plain") for name in names})
    records = backup_blobs(live, tmp_path)
    assert {r.name for r in records} == set(names)
    assert all(blob_file(tmp_path, r.name).read_bytes() == r.name.encode() for r in records)


def test_blobs_are_restored_checked_and_extras_found(tmp_path: Path) -> None:
    live = MemoryStore(
        {"org/a.pdf": (b"%PDF-1", "application/pdf"), "b.txt": (b"hi", "text/plain")}
    )
    records = backup_blobs(live, tmp_path)
    assert records[1] == BlobRecord(
        "org/a.pdf", 6, hashlib.sha256(b"%PDF-1").hexdigest(), "application/pdf"
    )
    scratch = MemoryStore({"new.txt": (b"later", "text/plain")})
    restore_blobs(scratch, tmp_path, records)
    assert check_blobs(scratch, records, tmp_path / "check.tmp") == []
    assert not (tmp_path / "check.tmp").exists()
    assert extra_blobs(scratch, records) == ["new.txt"]
    scratch.blobs["b.txt"] = (b"changed", "text/plain")
    del scratch.blobs["org/a.pdf"]
    problems = check_blobs(scratch, records, tmp_path / "check.tmp")
    assert any("b.txt" in p for p in problems) and any("org/a.pdf" in p for p in problems)


class FakePostgres:
    """Records each command; dumps are a few bytes; inventories come from per-database queues
    (the last answer repeats)."""

    def __init__(self, inventories: dict[str, list[str]]) -> None:
        self.inventories = inventories
        self.commands: list[tuple[str, bytes | None]] = []

    def __call__(
        self,
        command: list[str],
        *,
        input: bytes | None = None,
        stdin_from: Path | None = None,
        stdout_to: Path | None = None,
    ) -> bytes:
        script = command[-1]
        self.commands.append((script, stdin_from.read_bytes() if stdin_from else input))
        if stdout_to is not None:
            stdout_to.write_bytes(b"PGDMP-fake")
            return b""
        if script.startswith("psql") and input and b"alembic_version" in input:
            database = script.split(" -d ")[1].split(" ")[0]
            answers = self.inventories[database]
            return (answers.pop(0) if len(answers) > 1 else answers[0]).encode()
        return b""

    def sql(self) -> list[bytes]:
        return [i for s, i in self.commands if s.startswith("psql") and i and b"alembic" not in i]


INVENTORY = "migration|0032\npolicies|57\ntable:jobs|54\n"
BUSY = "migration|0032\npolicies|57\ntable:jobs|55\n"


def test_a_backup_takes_the_counts_on_both_sides_of_the_dump(tmp_path: Path) -> None:
    postgres = FakePostgres({"hirevion": [INVENTORY, BUSY, BUSY]})
    manifest = backup.take_backup(ROOT, "hirevion", tmp_path / "b", MemoryStore(), postgres)
    assert manifest.inventory.tables == {"jobs": 55}
    assert sum(s.startswith("pg_dump") for s, _ in postgres.commands) == 2
    changing = FakePostgres({"hirevion": [INVENTORY, BUSY] * 3})
    with pytest.raises(BackupError, match="kept changing"):
        backup.take_backup(ROOT, "hirevion", tmp_path / "c", MemoryStore(), changing)


def test_a_backup_never_writes_into_an_existing_folder(tmp_path: Path) -> None:
    postgres = FakePostgres({"hirevion": [INVENTORY]})
    with pytest.raises(BackupError, match="already exists"):
        backup.take_backup(ROOT, "hirevion", tmp_path, MemoryStore(), postgres)
    assert postgres.commands == []


def drill_with(
    tmp_path: Path, restored: str, chains: list[str]
) -> tuple[backup.DrillResult, FakePostgres, MemoryStore]:
    postgres = FakePostgres({"hirevion": [INVENTORY], "hirevion_drill": [restored]})
    live = MemoryStore({"a.txt": (b"one", "text/plain")})
    scratch = MemoryStore()
    result = backup.drill(
        ROOT,
        "hirevion",
        tmp_path,
        live=live,
        scratch=backup.Scratch(store=scratch, create=lambda: None, delete=lambda: None),
        run=postgres,
        chains=lambda database: chains,
    )
    return result, postgres, scratch


def test_a_drill_restores_into_scratch_copies_checks_them_and_cleans_up(tmp_path: Path) -> None:
    result, postgres, scratch = drill_with(tmp_path, INVENTORY, [])
    assert result.problems == [] and not result.kept and not result.folder.exists()
    assert result.manifest is not None and result.manifest.inventory.tables == {"jobs": 54}
    drops = [i for i in postgres.sql() if b"DROP DATABASE" in i]
    assert len(drops) == 2  # before the restore, and after the checks
    assert b"hirevion_drill" in drops[0] and b"WITH (FORCE)" in drops[0]
    assert not any(b"ALTER DATABASE" in i for i in postgres.sql())  # nothing live renamed
    restore = next(i for s, i in postgres.commands if s.startswith("pg_restore"))
    assert restore == b"PGDMP-fake"
    assert scratch.blobs == {"a.txt": (b"one", "text/plain")}
    assert set(result.timings) == {"backup", "restore", "checks"}


def test_a_drill_reports_a_restore_that_differs_or_a_broken_chain(tmp_path: Path) -> None:
    result, postgres, _ = drill_with(
        tmp_path, "migration|0032\npolicies|57\ntable:jobs|53\n", ["acme: seq 4 is broken"]
    )
    assert "jobs: 54 rows expected, 53 found" in result.problems
    assert "acme: seq 4 is broken" in result.problems
    assert result.kept and Manifest.read(result.folder).inventory.tables == {"jobs": 54}
    assert len([i for i in postgres.sql() if b"DROP DATABASE" in i]) == 2


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    versions = tmp_path / "backend" / "migrations" / "versions"
    versions.mkdir(parents=True)
    for name in ("0031_api_keys.py", "0032_integrations.py", "__init__.py"):
        (versions / name).write_text("", encoding="utf-8")
    return tmp_path


def backed_up(
    repo: Path, name: str = "backup", migration: str = "0032", database: str = "hirevion"
) -> Path:
    folder = repo / name
    folder.mkdir()
    (folder / "database.dump").write_bytes(b"PGDMP-fake")
    live = MemoryStore({"a.txt": (b"one", "text/plain")})
    Manifest(
        created_at="2026-12-02T10:00:00+00:00",
        database=database,
        inventory=Inventory(migration, 57, {"jobs": 54}),
        dump_bytes=10,
        dump_sha256=hashlib.sha256(b"PGDMP-fake").hexdigest(),
        blobs=backup_blobs(live, folder),
    ).write(folder)
    return folder


def test_a_restore_is_checked_in_its_own_database_before_it_replaces_the_live_one(
    repo: Path,
) -> None:
    folder = backed_up(repo)
    postgres = FakePostgres({"hirevion_restoring": [INVENTORY]})
    live = MemoryStore({"a.txt": (b"old", "text/plain"), "later.txt": (b"x", "text/plain")})
    result = backup.restore(
        repo, "hirevion", folder, live, runner=postgres, chains=lambda database: []
    )
    assert result == RestoreResult([], ["later.txt"], None)
    sql = b"".join(postgres.sql())
    assert sql.index(b"CREATE DATABASE hirevion_restoring") < sql.index(
        b"ALTER DATABASE hirevion RENAME TO hirevion_previous"
    )
    assert b"ALTER DATABASE hirevion_restoring RENAME TO hirevion;" in sql
    assert sql.rstrip().endswith(b"DROP DATABASE IF EXISTS hirevion_previous WITH (FORCE);")
    assert live.blobs["a.txt"] == (b"one", "text/plain")


def test_a_restored_copy_that_differs_never_replaces_the_live_database(repo: Path) -> None:
    folder = backed_up(repo)
    postgres = FakePostgres({"hirevion_restoring": [BUSY]})
    live = MemoryStore({"a.txt": (b"old", "text/plain")})
    result = backup.restore(
        repo, "hirevion", folder, live, runner=postgres, chains=lambda database: []
    )
    assert result.problems == ["jobs: 54 rows expected, 55 found"]
    sql = b"".join(postgres.sql())
    assert b"ALTER DATABASE" not in sql
    assert sql.rstrip().endswith(b"DROP DATABASE IF EXISTS hirevion_restoring WITH (FORCE);")
    assert live.blobs["a.txt"] == (b"old", "text/plain")


def test_a_damaged_newer_or_foreign_backup_is_refused_before_anything_is_touched(
    repo: Path,
) -> None:
    postgres = FakePostgres({})
    damaged = backed_up(repo)
    blob_file(damaged, "a.txt").write_bytes(b"two")
    with pytest.raises(BackupError, match=r"a\.txt"):
        verify_files(damaged, Manifest.read(damaged))
    with pytest.raises(BackupError, match="damaged"):
        backup.restore(repo, "hirevion", damaged, MemoryStore(), runner=postgres, chains=list)
    newer = backed_up(repo, "newer", migration="0033")
    with pytest.raises(BackupError, match="newer than this code"):
        backup.restore(repo, "hirevion", newer, MemoryStore(), runner=postgres, chains=list)
    foreign = backed_up(repo, "foreign", database="other")
    with pytest.raises(BackupError, match="not hirevion"):
        backup.restore(repo, "hirevion", foreign, MemoryStore(), runner=postgres, chains=list)
    assert postgres.commands == []


def test_restore_needs_yes_and_is_refused_in_production(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "repo_root", lambda: tmp_path)
    (tmp_path / ".env").write_text("HV_ENVIRONMENT=development\n", encoding="utf-8")
    monkeypatch.delenv("HV_ENVIRONMENT", raising=False)
    called: list[object] = []

    def fake(*args: object, **options: object) -> RestoreResult:
        called.append(args)
        return RestoreResult([], ["later.txt"], None)

    monkeypatch.setattr(cli, "restore_backup", fake)
    runner = CliRunner()
    asked = runner.invoke(app, ["restore", str(tmp_path)])
    assert asked.exit_code == 1 and "--yes" in asked.output and called == []
    monkeypatch.setenv("HV_ENVIRONMENT", "production")
    refused = runner.invoke(app, ["restore", str(tmp_path), "--yes"])
    assert refused.exit_code == 1 and "production" in refused.output and called == []
    monkeypatch.setenv("HV_ENVIRONMENT", "development")
    done = runner.invoke(app, ["restore", str(tmp_path), "--yes"])
    assert done.exit_code == 0, done.output
    assert len(called) == 1 and "1 blob" in done.output
