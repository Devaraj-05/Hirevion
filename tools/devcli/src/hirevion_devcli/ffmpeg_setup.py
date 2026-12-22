"""`hv ffmpeg`: a portable ffmpeg for the media worker, kept inside the repository's git-ignored
`.ci-local/ffmpeg` folder, so nothing is installed on the PC.

The build is the static LGPL one from FFmpeg-Builds (the Windows and Linux builds ffmpeg.org links
to), a month-end release, which the project keeps for two years. The archive is checked against the
SHA-256 written here before anything is taken out of it. `HV_FFMPEG_PATH` still wins: this copy is
only used when that isn't set and there is no ffmpeg on PATH.
"""

from __future__ import annotations

import hashlib
import io
import platform
import tarfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from hirevion_core.recordings.ffmpeg import portable_ffmpeg

from .checks import CheckResult

RELEASE = "autobuild-2026-11-30-12-45"
BASE = f"https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/{RELEASE}"


@dataclass(frozen=True, slots=True)
class Build:
    archive: str
    sha256: str
    binaries: tuple[str, ...]

    @property
    def url(self) -> str:
        return f"{BASE}/{self.archive}"


# The Linux archive is the one backend/api/Dockerfile ships (a test compares the two).
BUILDS: dict[str, Build] = {
    "Windows": Build(
        "ffmpeg-n8.1.3-1018-g945159fc5b-win64-lgpl-8.1.zip",
        "a38f0e8a61686838186ac51e7b81afe3e23a5950b5e9346b38114689da8e02bc",
        ("ffmpeg.exe", "ffprobe.exe"),
    ),
    "Linux": Build(
        "ffmpeg-n8.1.3-1018-g945159fc5b-linux64-lgpl-8.1.tar.xz",
        "254dbd9798cfd2248168239121a3385f06c6d41919051ebe11a5317c2ac2af5e",
        ("ffmpeg", "ffprobe"),
    ),
}


class SetupError(RuntimeError):
    """The portable ffmpeg couldn't be put in place; the message says why."""


def _wanted(name: str, binaries: tuple[str, ...]) -> str | None:
    """The binary an archive member is, if it is one of ours. Only its last part is used, so a
    member's path never decides where a file is written."""
    parts = name.split("/")
    return parts[-1] if parts[-1] in binaries and parts[-2:-1] == ["bin"] else None


def unpack(data: bytes, build: Build, folder: Path) -> list[Path]:
    """Writes the build's binaries (and nothing else) into `folder`."""
    folder.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    def write(name: str, content: bytes) -> None:
        target = folder / name
        target.write_bytes(content)
        target.chmod(0o755)
        written.append(target)

    if build.archive.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for member in archive.namelist():
                if name := _wanted(member, build.binaries):
                    write(name, archive.read(member))
    else:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as tar:
            for entry in tar:
                name = _wanted(entry.name, build.binaries)
                handle = tar.extractfile(entry) if name and entry.isfile() else None
                if name and handle is not None:
                    write(name, handle.read())
    if len(written) != len(build.binaries):
        raise SetupError(f"{build.archive} doesn't hold {', '.join(build.binaries)}")
    return written


def install(
    folder: Path,
    download: Callable[[str], bytes],
    *,
    system: str | None = None,
    build: Build | None = None,
) -> Path:
    """Downloads the pinned build, checks it and puts its binaries in `folder`; returns ffmpeg."""
    chosen = build or BUILDS.get(system or platform.system())
    if chosen is None:
        raise SetupError("There is no pinned build for this system: install ffmpeg yourself")
    data = download(chosen.url)
    digest = hashlib.sha256(data).hexdigest()
    if digest != chosen.sha256:
        raise SetupError(
            f"The download doesn't match its checksum ({digest[:12]}…): nothing was installed"
        )
    unpack(data, chosen, folder)
    return folder / chosen.binaries[0]


GET_IT = "run `uv run hv ffmpeg` (a portable copy, nothing is installed)"


def check_ffmpeg(
    configured: str | None,
    *,
    which: Callable[[str], str | None],
    version: Callable[[str], str],
    portable: Callable[[], str | None] = portable_ffmpeg,
) -> CheckResult:
    """Whether the media worker can join recordings here. Missing is a warning, not a failure:
    everything else works, and recordings wait until it is there."""
    path = which(configured or "ffmpeg")
    if path is None and not configured:
        path = portable()
    if path is None:
        where = f"HV_FFMPEG_PATH ({configured}) isn't there" if configured else "not found"
        return CheckResult(
            "ffmpeg", "warn", f"{where}: recordings can't be assembled or played; {GET_IT}"
        )
    first = (version(path).splitlines() or [""])[0]
    name = first.split(" Copyright")[0].removeprefix("ffmpeg version ").strip()
    if not name:
        return CheckResult("ffmpeg", "warn", f"{path} doesn't run; {GET_IT}")
    return CheckResult("ffmpeg", "ok", name)
