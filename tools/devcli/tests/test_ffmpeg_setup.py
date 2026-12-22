"""The portable ffmpeg of `hv ffmpeg` (audit Q129): checked before it is unpacked, only its two
binaries kept, and the doctor saying plainly when recordings can't be assembled."""

import hashlib
import io
import re
import tarfile
import zipfile
from pathlib import Path

import pytest

from hirevion_devcli.ffmpeg_setup import BUILDS, Build, SetupError, check_ffmpeg, install

REPO = Path(__file__).resolve().parents[3]


def archive(names: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as handle:
        for name, content in names.items():
            handle.writestr(name, content)
    return buffer.getvalue()


def build_for(data: bytes, name: str = "ffmpeg-test.zip") -> Build:
    return Build(name, hashlib.sha256(data).hexdigest(), ("ffmpeg.exe", "ffprobe.exe"))


def test_only_the_binaries_are_taken_out_of_a_checked_archive(tmp_path: Path) -> None:
    data = archive(
        {
            "ffmpeg-n8/bin/ffmpeg.exe": b"MZ ffmpeg",
            "ffmpeg-n8/bin/ffprobe.exe": b"MZ ffprobe",
            "ffmpeg-n8/bin/ffplay.exe": b"MZ ffplay",
            "ffmpeg-n8/LICENSE.txt": b"LGPL",
            "../../evil.exe": b"no",
        }
    )
    asked: list[str] = []

    def download(url: str) -> bytes:
        asked.append(url)
        return data

    path = install(tmp_path / "ffmpeg", download, build=build_for(data))
    assert path.read_bytes() == b"MZ ffmpeg"
    assert sorted(p.name for p in (tmp_path / "ffmpeg").iterdir()) == ["ffmpeg.exe", "ffprobe.exe"]
    assert not (tmp_path / "evil.exe").exists()
    assert asked[0].startswith("https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/")


def test_a_linux_archive_is_unpacked_too(tmp_path: Path) -> None:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:xz") as tar:
        for name in ("ffmpeg", "ffprobe"):
            entry = tarfile.TarInfo(f"ffmpeg-n8/bin/{name}")
            entry.size = 3
            tar.addfile(entry, io.BytesIO(b"ELF"))
    data = buffer.getvalue()
    build = Build("x.tar.xz", hashlib.sha256(data).hexdigest(), ("ffmpeg", "ffprobe"))
    assert install(tmp_path, lambda _: data, build=build) == tmp_path / "ffmpeg"


def test_a_changed_download_is_refused_before_anything_is_written(tmp_path: Path) -> None:
    good = archive({"x/bin/ffmpeg.exe": b"a", "x/bin/ffprobe.exe": b"b"})
    with pytest.raises(SetupError, match="doesn't match its checksum"):
        install(tmp_path / "ffmpeg", lambda _: good + b"tampered", build=build_for(good))
    assert not (tmp_path / "ffmpeg").exists()


def test_an_unknown_system_is_told_to_install_it(tmp_path: Path) -> None:
    with pytest.raises(SetupError, match="install ffmpeg yourself"):
        install(tmp_path, lambda _: b"", system="Plan9")


def test_the_api_image_ships_the_same_pinned_build() -> None:
    dockerfile = (REPO / "backend" / "api" / "Dockerfile").read_text(encoding="utf-8")
    linux = BUILDS["Linux"]
    assert linux.url in dockerfile
    assert f"--checksum=sha256:{linux.sha256}" in dockerfile


def test_the_api_image_copies_every_workspace_member() -> None:
    """uv checks the lock against every member, so a member the image doesn't copy breaks it."""
    dockerfile = (REPO / "backend" / "api" / "Dockerfile").read_text(encoding="utf-8")
    root = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    found = re.search(r"members = \[(.*?)\]", root, re.S)
    assert found is not None
    for member in re.findall(r'"([^"]+)"', found.group(1)):
        assert f"COPY {member}" in dockerfile, member


@pytest.mark.parametrize(
    ("configured", "which", "portable", "status", "words"),
    [
        (None, None, None, "warn", "uv run hv ffmpeg"),
        ("D:/gone/ffmpeg.exe", None, "D:/portable/ffmpeg.exe", "warn", "HV_FFMPEG_PATH"),
        (None, None, "D:/portable/ffmpeg.exe", "ok", "n8.1.3"),
        (None, "C:/bin/ffmpeg.exe", None, "ok", "n8.1.3"),
    ],
)
def test_the_doctor_says_whether_recordings_can_be_assembled(
    configured: str | None, which: str | None, portable: str | None, status: str, words: str
) -> None:
    result = check_ffmpeg(
        configured,
        which=lambda _: which,
        version=lambda _: "ffmpeg version n8.1.3 Copyright (c) 2000-2026 the FFmpeg developers\n",
        portable=lambda: portable,
    )
    assert (result.name, result.status) == ("ffmpeg", status)
    assert words in result.detail


def test_a_binary_that_does_not_run_is_a_warning() -> None:
    result = check_ffmpeg(None, which=lambda _: "ffmpeg", version=lambda _: "")
    assert result.status == "warn" and "doesn't run" in result.detail
