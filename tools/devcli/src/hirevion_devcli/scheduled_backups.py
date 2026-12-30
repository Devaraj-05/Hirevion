"""`hv backups`: the scheduled backups' container (ADR-0139), and its own commands.

The work is `hirevion_core.backups` in the `backups` service of compose.yaml. These lines only
start it, or run one of its commands once in a container of the same image and settings.
"""

from __future__ import annotations

from pathlib import Path

from .backup import BackupError
from .stack import BACKUP_PROFILE, compose_command

SERVICE = "backups"
ONCE = ("list", "run", "test", "check")
# Where a fetched backup is written, inside the container.
OUT = "/out"


def scheduled_command(root: Path, action: str, name: str, folder: Path) -> list[str]:
    profiles = ("core", BACKUP_PROFILE)
    module = ("python", "-m", "hirevion_core.backups")
    if action == "start":
        return compose_command(root, profiles, "up", "--build", "--detach", SERVICE)
    if action == "stop":
        return compose_command(root, profiles, "stop", SERVICE)
    if action in ONCE:
        return compose_command(root, profiles, "run", "--rm", SERVICE, *module, action)
    if action == "fetch":
        if folder.exists():
            raise BackupError(f"{folder} exists already; give a new folder")
        folder.parent.mkdir(parents=True, exist_ok=True)
        inside = f"{OUT}/{folder.name}"
        mount = f"{folder.parent.resolve()}:{OUT}"
        return compose_command(
            root,
            profiles,
            "run",
            "--rm",
            "--volume",
            mount,
            SERVICE,
            *module,
            "fetch",
            name,
            inside,
        )
    raise BackupError("Choose start, stop, list, run, test, check or fetch")
