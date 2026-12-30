"""The programs of the backend image: the worker's heartbeat, and the health check that reads it."""

import asyncio
from pathlib import Path

import pytest

from hirevion_core import run


async def test_the_worker_beats_until_it_stops(tmp_path: Path) -> None:
    file, stop = tmp_path / "alive", asyncio.Event()
    beating = asyncio.create_task(run.beat(stop, file, every=0.01))
    await asyncio.sleep(0.05)
    assert run.alive(file)
    stop.set()
    await beating
    assert not run.alive(file)


def test_a_stuck_worker_is_not_alive(tmp_path: Path) -> None:
    file = tmp_path / "alive"
    file.touch()
    touched = file.stat().st_mtime
    assert run.alive(file, touched + run.STUCK_SECONDS - 1)
    assert not run.alive(file, touched + run.STUCK_SECONDS)


def test_the_health_check_says_so_with_its_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HV_BEAT_FILE", str(tmp_path / "alive"))
    assert run.main(["alive"]) == 1
    (tmp_path / "alive").touch()
    assert run.main(["alive"]) == 0


async def test_a_worker_that_falls_over_stops_beating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def falls_over(*_: object) -> None:
        await asyncio.sleep(0.02)
        raise RuntimeError("no database")

    monkeypatch.setenv("HV_BEAT_FILE", str(tmp_path / "alive"))
    monkeypatch.setattr("hirevion_core.mail.runner.run_workers", falls_over)
    monkeypatch.setattr("hirevion_core.settings.load_core_settings", lambda: None)
    with pytest.raises(RuntimeError, match="no database"):
        await run.worker()
    assert not run.alive(tmp_path / "alive")
