"""The daily round: a backup, then a tested restore, each written down in `backup_runs`."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.backups.database import BackupError, Server
from hirevion_core.backups.restore import check_newest
from hirevion_core.backups.settings import BackupSettings
from hirevion_core.backups.take import Vault, take
from hirevion_core.backups.targets import Files, Target
from hirevion_core.models import BackupRun
from hirevion_core.settings import CoreSettings

log = logging.getLogger(__name__)

# The pg_advisory_lock key of the one backup that runs at a time ("hvbk").
LOCK = 0x6876626B
Kind = Literal["backup", "restore_test"]
# Tried again this long after a failure, instead of a day later.
AGAIN = timedelta(minutes=30)
TEST_AGAIN = timedelta(hours=6)


@dataclass(slots=True)
class Service:
    settings: BackupSettings
    core: CoreSettings
    target: Target
    files: Files
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    @property
    def vault(self) -> Vault:
        return Vault(self.target, self.settings.key_bytes())

    async def backup(self) -> bool:
        """Takes one. False when it failed, which is written down too."""
        return await self._run("backup", self._backup)

    async def _backup(self) -> tuple[str, list[str], dict[str, Any]]:
        server = Server(self.core)
        taken = await take(self.settings, server, self.vault, self.files, self.clock())
        return taken.name, [], taken.details()

    async def test(self) -> bool:
        """Restores the newest and checks it."""
        return await self._run("restore_test", self._test)

    async def _test(self) -> tuple[str, list[str], dict[str, Any]]:
        tested = await check_newest(self.settings, self.core, self.vault, self.clock())
        return tested.backup, tested.problems, tested.details()

    async def _run(self, kind: Kind, work: Callable[[], Any]) -> bool:
        started_at, started = self.clock(), time.perf_counter()
        backup: str | None = None
        details: dict[str, Any] = {}
        engine = Server(self.core).engine()
        try:
            async with engine.connect() as conn:
                free = text("SELECT pg_try_advisory_lock(CAST(:lock AS bigint))")
                if not await conn.scalar(free, {"lock": LOCK}):
                    raise BackupError("another backup or restore test is running")
                backup, problems, details = await work()
        except Exception as error:
            log.exception("The %s failed", kind.replace("_", " "))
            problems = [f"{type(error).__name__}: {error}"[:500]]
            details = {**details, "problems": problems}
        finally:
            await engine.dispose()
        good = not problems
        seconds = time.perf_counter() - started
        await self._note(
            BackupRun(
                kind=kind,
                backup=backup,
                status="ok" if good else "failed",
                started_at=started_at,
                finished_at=self.clock(),
                seconds=round(seconds, 1),
                details=details,
            )
        )
        told = "good" if good else f"FAILED: {'; '.join(problems[:3])}"
        log.info("%s %s in %.0f s: %s", kind.replace("_", " "), backup or "", seconds, told)
        return good

    async def _note(self, run: BackupRun) -> None:
        """A result that can't be written down (the database is away) is still in the log, and its
        absence is what the alert notices."""
        engine = Server(self.core).engine()
        try:
            async with AsyncSession(engine) as session, session.begin():
                session.add(run)
        except Exception:
            log.exception("The result of the %s wasn't written down", run.kind)
        finally:
            await engine.dispose()

    async def last(self, kind: Kind, *, good: bool = True) -> datetime | None:
        engine = Server(self.core).engine()
        try:
            async with AsyncSession(engine) as session:
                found: datetime | None = await session.scalar(
                    select(BackupRun.started_at)
                    .where(BackupRun.kind == kind, *([BackupRun.status == "ok"] if good else []))
                    .order_by(BackupRun.started_at.desc())
                    .limit(1)
                )
                return found
        finally:
            await engine.dispose()

    def slot(self, now: datetime) -> datetime:
        """The last time a backup was meant to start."""
        hour, minute = (int(part) for part in self.settings.at.split(":"))
        today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return today if today <= now else today - timedelta(days=1)

    async def round(self) -> datetime:
        """What is due now, if anything is; when to look again."""
        now = self.clock()
        slot = self.slot(now)
        last = await self.last("backup")
        # Also after a pause: a missed backup doesn't wait for the evening.
        if (last is None or last < slot) and not await self.backup():
            return now + AGAIN
        tested = await self.last("restore_test")
        # Two hours less, so a daily test doesn't move later every day.
        often = timedelta(days=self.settings.test_every_days) - timedelta(hours=2)
        if (tested is None or now - tested > often) and not await self.test():
            return now + TEST_AGAIN
        return slot + timedelta(days=1)

    async def serve(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                again = await self.round()
            except Exception:
                log.exception("The backup round failed; trying again")
                again = self.clock() + AGAIN
            wait = max(1.0, (again - self.clock()).total_seconds())
            with suppress(TimeoutError):
                # At most an hour at a time: a machine that slept wakes to what is due.
                await asyncio.wait_for(stop.wait(), min(wait, 3600))
