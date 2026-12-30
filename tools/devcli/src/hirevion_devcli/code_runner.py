"""`hv code-images` and `hv code-runner`: what running candidates' code needs on this machine
(ADR-0141). The images are built here from `infrastructure/code-runner` and never pulled by the
runner; the runner is a program of its own beside the stack."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console

SOURCES = Path("infrastructure") / "code-runner"
IMAGES = ("python", "node", "java", "cpp", "go", "csharp")
"""One image each; `node` runs JavaScript and TypeScript, `python` also runs SQL."""


def build_images(console: Console, root: Path, names: Sequence[str], *, docker: str) -> int:
    """Builds the images one at a time; the exit code is 1 when one of them failed."""
    failed = []
    for name in names:
        console.print(f"Building hirevion-code-{name}…")
        done = subprocess.run(  # noqa: S603 - our own folders and names
            [
                docker,
                "build",
                "--quiet",
                "-t",
                f"hirevion-code-{name}:1",
                str(root / SOURCES / name),
            ],
            check=False,
        )
        if done.returncode:
            failed.append(name)
    if failed:
        console.print(f"[red]These couldn't be built: {', '.join(failed)}[/red]")
        return 1
    console.print("Ready. Start the runner with: hv code-runner")
    return 0


def unknown(names: Sequence[str]) -> list[str]:
    return [name for name in names if name not in IMAGES]


def run_runner() -> int:
    """The runner in this terminal, until it is stopped."""
    try:
        return subprocess.run(
            [sys.executable, "-m", "hirevion_core.coding.sandbox"], check=False
        ).returncode
    except KeyboardInterrupt:
        return 0
