"""Runs the desktop's own TypeScript to measure it: scripts in `ai-interviewer-desktop/scripts`
that Vitest runs, which write their answer to a file (`hv eval-vision`, `hv eval-gaze`)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


class NotMeasured(RuntimeError):
    """The script couldn't run; the message says why."""


def measure_desktop(root: Path, script: str, environment: dict[str, str], told: Path) -> None:
    """Runs one measuring script, which writes its answer to `told`."""
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        raise NotMeasured("pnpm isn't installed: the desktop's rules are measured with it")
    told.unlink(missing_ok=True)
    done = subprocess.run(  # noqa: S603 (our own arguments, no shell)
        [pnpm, "--filter", "@hirevion/ai-interviewer-desktop", "exec", "vitest", "run", script],
        cwd=root,
        env={**os.environ, **environment},
        capture_output=True,
        check=False,
    )
    if done.returncode != 0 or not told.exists():
        said = (done.stdout + done.stderr).decode(errors="replace")
        raise NotMeasured(f"{script} failed:\n{said[-1500:]}")
