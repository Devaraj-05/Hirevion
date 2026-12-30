"""`hv backups` (ADR-0139): the container's command lines."""

from __future__ import annotations

from pathlib import Path

import pytest

from hirevion_devcli.backup import BackupError
from hirevion_devcli.scheduled_backups import scheduled_command


def line(tmp_path: Path, action: str, name: str = "newest", folder: str = "out") -> str:
    return " ".join(scheduled_command(tmp_path, action, name, tmp_path / "kept" / folder))


def test_it_starts_and_stops_the_service_of_the_backup_profile(tmp_path: Path) -> None:
    started = line(tmp_path, "start")
    assert "--profile backup" in started and started.endswith("up --build --detach backups")
    assert line(tmp_path, "stop").endswith("stop backups")


@pytest.mark.parametrize("action", ["list", "run", "test", "check"])
def test_one_command_runs_in_a_container_of_its_own(tmp_path: Path, action: str) -> None:
    assert line(tmp_path, action).endswith(
        f"run --rm backups python -m hirevion_core.backups {action}"
    )


def test_a_fetched_backup_goes_to_a_new_folder_only(tmp_path: Path) -> None:
    fetched = line(tmp_path, "fetch", "20261223T104542Z")
    assert f"{(tmp_path / 'kept').resolve()}:/out" in fetched
    assert fetched.endswith("fetch 20261223T104542Z /out/out")
    (tmp_path / "kept" / "old").mkdir()
    with pytest.raises(BackupError, match="new folder"):
        line(tmp_path, "fetch", folder="old")


def test_an_unknown_action_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BackupError, match="Choose"):
        line(tmp_path, "delete")
