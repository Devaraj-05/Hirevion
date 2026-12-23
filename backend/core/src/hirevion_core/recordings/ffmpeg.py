"""ffmpeg as a separate process (SP-12). The media worker never links a media library: it writes a
list file, runs the binary with the concat demuxer and `-c copy`, and reads its exit code. No
shell is involved and every argument is ours."""

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from hirevion_core.recordings.timeline import (
    check_command,
    concat_command,
    concat_list,
    convert_command,
)


class FfmpegError(RuntimeError):
    """ffmpeg ran and failed, or timed out."""


class NothingReadable(FfmpegError):
    """ffmpeg can't read any of a track's segments."""


class FfmpegMissing(FfmpegError):
    """There is no ffmpeg to run."""


def portable_ffmpeg() -> str | None:
    """The copy `hv ffmpeg` keeps in the repository's `.ci-local/ffmpeg`, on a development PC."""
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    for parent in Path(__file__).resolve().parents:
        if (parent / "MASTER_IMPLEMENTATION_PLAN.md").exists():
            found = parent / ".ci-local" / "ffmpeg" / name
            return str(found) if found.is_file() else None
    return None


class Concatenator(Protocol):
    def available(self) -> bool: ...

    async def concat(
        self,
        workdir: Path,
        names: Sequence[str],
        durations_ms: Sequence[int],
        output: str,
        container: str,
    ) -> bool: ...

    async def convert(self, workdir: Path, name: str, output: str) -> None: ...

    async def readable(self, workdir: Path, name: str) -> bool: ...


class Ffmpeg:
    def __init__(self, path: str = "ffmpeg", timeout: float = 900.0) -> None:
        self.path = path
        self.timeout = timeout

    def resolve(self) -> str | None:
        """The binary to run: the configured one, else (only for the default name) the portable
        copy of a development PC."""
        found = shutil.which(self.path)
        return portable_ffmpeg() if found is None and self.path == "ffmpeg" else found

    def available(self) -> bool:
        return self.resolve() is not None

    async def concat(
        self,
        workdir: Path,
        names: Sequence[str],
        durations_ms: Sequence[int],
        output: str,
        container: str,
    ) -> bool:
        """Joins `names` (files in `workdir`, in order, each counting for its declared duration)
        into `workdir/output` without re-encoding. False when ffmpeg finished but complained: at
        a segment it can't read it stops, keeps what came before and still exits with success,
        so the caller must check the segments before trusting the file."""
        listing = concat_list(names, durations_ms)
        (workdir / "list.txt").write_bytes(listing.encode("utf-8"))
        command = concat_command(self._executable(), "list.txt", output, container)
        return not await self._run(workdir, command)

    async def convert(self, workdir: Path, name: str, output: str) -> None:
        """Writes `workdir/name` as WebM into `workdir/output`."""
        await self._run(workdir, convert_command(self._executable(), name, output))

    async def readable(self, workdir: Path, name: str) -> bool:
        """Whether ffmpeg can read `workdir/name` from end to end."""
        try:
            await self._run(workdir, check_command(self._executable(), name))
        except FfmpegMissing:
            raise
        except FfmpegError:
            return False
        return True

    def _executable(self) -> str:
        executable = self.resolve()
        if executable is None:
            raise FfmpegMissing(f"ffmpeg isn't installed ({self.path!r} isn't on PATH)")
        return executable

    async def _run(self, workdir: Path, command: Sequence[str]) -> str:
        """Runs ffmpeg; answers what it complained about (its log level is `error`)."""
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=workdir,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(process.communicate(), self.timeout)
        except TimeoutError as error:
            process.kill()
            await process.wait()
            raise FfmpegError(f"ffmpeg took longer than {self.timeout:.0f}s") from error
        said = stderr.decode("utf-8", "replace").strip()[-500:]
        if process.returncode != 0:
            raise FfmpegError(f"ffmpeg exited with {process.returncode}: {said}")
        return said
