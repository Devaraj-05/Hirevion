"""What a container of the backend image runs besides the API (ADR-0171).

- `python -m hirevion_core.run worker`: the outbox relay, email, documents, recordings and every
  other background job, until SIGTERM. Then each consumer finishes the message it has in hand.
- `python -m hirevion_core.run migrate`: brings the database to this image's schema, then stops.
- `python -m hirevion_core.run alive`: the worker's health check. It fails when the worker's event
  loop has been stuck for a minute, which no port would show.

On a developer's PC `hv worker` and `hv migrate` do the same with friendlier messages.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
import tempfile
import time
from contextlib import suppress
from importlib.metadata import version
from pathlib import Path

from hirevion_core.logging import configure_logging
from hirevion_core.telemetry import setup_telemetry

BEAT_SECONDS = 10
STUCK_SECONDS = 60

log = logging.getLogger(__name__)


def beat_file() -> Path:
    return Path(os.environ.get("HV_BEAT_FILE") or Path(tempfile.gettempdir()) / "hirevion-alive")


async def beat(stop: asyncio.Event, file: Path, every: float = BEAT_SECONDS) -> None:
    """Touches `file` from the event loop, so a stuck loop stops touching it."""
    while not stop.is_set():
        file.touch()
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), every)
    file.unlink(missing_ok=True)


def alive(file: Path, now: float | None = None) -> bool:
    try:
        touched = file.stat().st_mtime
    except FileNotFoundError:
        return False
    return (time.time() if now is None else now) - touched < STUCK_SECONDS


async def worker() -> None:
    from hirevion_core.mail.runner import run_workers
    from hirevion_core.settings import load_core_settings

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in ("SIGTERM", "SIGINT"):
        with suppress(NotImplementedError):  # Windows
            loop.add_signal_handler(getattr(signal, name), stop.set)
    beating = asyncio.create_task(beat(stop, beat_file()))
    try:
        await run_workers(load_core_settings(), stop)
    finally:
        # A worker that fell over must stop beating too.
        stop.set()
        await beating


async def migrate() -> None:
    from hirevion_core.db.migrate import migrate as to_head
    from hirevion_core.settings import load_core_settings

    await to_head(load_core_settings())
    log.info("The database has this version's schema")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hirevion_core.run")
    parser.add_argument("what", choices=("worker", "migrate", "alive"))
    what = parser.parse_args(argv).what
    if what == "alive":
        return 0 if alive(beat_file()) else 1
    configure_logging()
    if what == "migrate":
        asyncio.run(migrate())
        return 0
    # The gauges behind most alerts (queues, probes, the outbox) come from here (ADR-0069).
    telemetry = setup_telemetry("hirevion-worker", service_version=version("hirevion-core"))
    try:
        asyncio.run(worker())
    finally:
        telemetry.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
