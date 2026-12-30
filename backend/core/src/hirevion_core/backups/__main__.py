"""`python -m hirevion_core.backups`: serve | run | test | check | list | fetch <name> <folder>."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from hirevion_core.backups.database import BackupError
from hirevion_core.backups.restore import fetch
from hirevion_core.backups.service import Service
from hirevion_core.backups.settings import load_backup_settings
from hirevion_core.backups.targets import AzureFiles, target_of
from hirevion_core.settings import load_core_settings

LATE = timedelta(hours=26)


def _service() -> Service:
    settings = load_backup_settings()
    return Service(settings, load_core_settings(), target_of(settings), AzureFiles.configured())


async def _serve(service: Service) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(name, stop.set)
        except NotImplementedError:  # Windows
            signal.signal(name, lambda *_: stop.set())
    await service.serve(stop)


async def _check(service: Service) -> bool:
    last = await service.last("backup")
    late = last is None or datetime.now(UTC) - last > LATE
    print("no good backup yet" if last is None else f"last good backup: {last.isoformat()}")
    return not late


def _list(service: Service) -> None:
    with tempfile.TemporaryDirectory() as folder:
        for name in service.vault.sets():
            print(name, json.dumps(service.vault.summary(name, Path(folder))))


def main() -> int:
    parser = argparse.ArgumentParser(prog="hirevion_core.backups", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="A backup and a tested restore every day, until stopped.")
    commands.add_parser("run", help="Take a backup now, and restore it to check it.")
    commands.add_parser("test", help="Restore the newest backup now, and check it.")
    commands.add_parser("check", help="Exit 1 when the last good backup is too old.")
    commands.add_parser("list", help="The backups there are.")
    one = commands.add_parser("fetch", help="Unlock a backup into a folder, for `hv restore`.")
    one.add_argument("name", help="A name `list` gives, or `newest`.")
    one.add_argument("folder", type=Path)
    chosen = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("azure").setLevel(logging.WARNING)
    logging.getLogger("alembic").setLevel(logging.WARNING)
    try:
        service = _service()
        match chosen.command:
            case "serve":
                asyncio.run(_serve(service))
            case "run":
                return 0 if asyncio.run(service.backup()) and asyncio.run(service.test()) else 1
            case "test":
                return 0 if asyncio.run(service.test()) else 1
            case "check":
                return 0 if asyncio.run(_check(service)) else 1
            case "list":
                _list(service)
            case "fetch":
                sets = service.vault.sets()
                name = sets[-1] if chosen.name == "newest" and sets else chosen.name
                if name not in sets:
                    raise BackupError(f"There is no backup {name}")
                fetch(service.vault, name, chosen.folder, print)
                print(f"{name} is in {chosen.folder}")
    except (BackupError, ValueError, OSError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
