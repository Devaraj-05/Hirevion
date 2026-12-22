"""The real ffmpeg joining real segments (SP-12): one file whose times are the timeline map's, two
formats in one track, and segments that can't be read. Skipped only where there is no ffmpeg
(`hv ffmpeg` fetches one, or `HV_FFMPEG_PATH`, or PATH); the fake in `test_recording_assembly.py`
covers the logic around it."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from functools import cache
from itertools import pairwise
from pathlib import Path

import pytest

from hirevion_core.recordings.ffmpeg import Ffmpeg, FfmpegError, FfmpegMissing

FFMPEG = Ffmpeg(os.environ.get("HV_FFMPEG_PATH", "ffmpeg")).resolve()
needs_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg isn't installed (hv ffmpeg)")
FRAMES = 10


def run(*arguments: str) -> str:
    assert FFMPEG is not None
    done = subprocess.run(  # noqa: S603 (our own arguments, no shell)
        [FFMPEG, "-hide_banner", *arguments], capture_output=True, text=True, check=False
    )
    return done.stdout + done.stderr


@cache
def h264_encoder() -> str:
    """Whichever H.264 encoder this ffmpeg has: the licence decides what a build may hold."""
    found = run("-encoders")
    for name in ("libx264", "h264_mf", "libopenh264"):
        if re.search(rf"^ V\S+ {name} ", found, re.MULTILINE):
            return name
    pytest.skip("this ffmpeg has no H.264 encoder to make test segments with")


def make_segment(path: Path, *, seconds: float = 2, size: str = "320x240") -> None:
    """A segment as the desktop makes them: MP4 (H.264, AAC) or WebM (VP8, Opus)."""
    if path.suffix == ".mp4":
        codecs = ["-c:v", h264_encoder(), "-pix_fmt", "yuv420p", "-c:a", "aac"]
    else:
        codecs = ["-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-c:a", "libopus"]
    error = run(
        "-y",
        *("-f", "lavfi", "-i", f"testsrc=duration={seconds}:size={size}:rate={FRAMES}"),
        *("-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"),
        *codecs,
        *("-b:v", "300k", "-g", str(FRAMES)),
        str(path),
    )
    assert path.exists() and path.stat().st_size > 0, error


def frame_times(path: Path) -> list[float]:
    """When each video frame is shown, in seconds."""
    shown = run("-i", str(path), "-map", "0:v", "-vf", "showinfo", "-fps_mode", "passthrough",
                "-f", "null", "-")  # fmt: skip
    return [float(value) for value in re.findall(r"pts_time:([\d.]+)", shown)]


def codecs_of(path: Path) -> list[str]:
    return re.findall(r"(?:Video|Audio): (\w+)", run("-i", str(path)))


def engine() -> Ffmpeg:
    return Ffmpeg(FFMPEG or "ffmpeg")


@needs_ffmpeg
@pytest.mark.parametrize("container", ["mp4", "webm"])
async def test_each_segment_sits_where_the_timeline_map_says(
    tmp_path: Path, container: str
) -> None:
    """Segments last a little less, or a little more, than the desktop declared. Added up as
    they are, the file would run away from the map; each starts at its declared place instead."""
    real = [1.9, 2.0, 2.1, 1.9]
    declared = [2_000, 2_000, 2_000, 2_000]
    names = [f"seg-{index:06d}.{container}" for index in range(len(real))]
    for name, seconds in zip(names, real, strict=True):
        make_segment(tmp_path / name, seconds=seconds)
    output = f"assembled.{container}"
    assert await engine().concat(tmp_path, names, declared, output, container)
    shown = frame_times(tmp_path / output)
    assert len(shown) == round(sum(real) * FRAMES)  # not a frame lost
    # Never backwards; where a segment runs over its declared end, two may share a moment.
    assert all(later >= earlier for earlier, later in pairwise(shown))
    for index in range(len(real)):
        start = index * 2.0
        assert min(abs(moment - start) for moment in shown) < 0.06, (index, shown)
    assert "rror" not in run("-v", "error", "-i", str(tmp_path / output), "-f", "null", "-")


@needs_ffmpeg
async def test_a_gap_between_declared_and_real_length_is_kept_as_a_pause(tmp_path: Path) -> None:
    for index in range(2):
        make_segment(tmp_path / f"{index}.webm", seconds=1)
    await engine().concat(tmp_path, ["0.webm", "1.webm"], [3_000, 1_000], "out.webm", "webm")
    shown = frame_times(tmp_path / "out.webm")
    assert shown[FRAMES - 1] < 1.0 and abs(shown[FRAMES] - 3.0) < 0.06


@needs_ffmpeg
async def test_a_picture_that_changed_size_on_the_way_is_joined(tmp_path: Path) -> None:
    """A second monitor unplugged, or the camera at another size after a restart."""
    make_segment(tmp_path / "0.mp4", size="640x360")
    make_segment(tmp_path / "1.mp4", size="320x240")
    await engine().concat(tmp_path, ["0.mp4", "1.mp4"], [2_000, 2_000], "out.mp4", "mp4")
    decoded = run("-v", "verbose", "-i", str(tmp_path / "out.mp4"), "-vf", "showinfo", "-f",
                  "null", "-")  # fmt: skip
    assert "s:640x360" in decoded and "s:320x240" in decoded


@needs_ffmpeg
async def test_an_mp4_segment_becomes_webm_to_join_the_others(tmp_path: Path) -> None:
    make_segment(tmp_path / "0.mp4")
    make_segment(tmp_path / "1.webm")
    await engine().convert(tmp_path, "0.mp4", "0c.webm")
    assert codecs_of(tmp_path / "0c.webm") == ["vp8", "opus"]
    assert len(frame_times(tmp_path / "0c.webm")) == 2 * FRAMES
    await engine().concat(tmp_path, ["0c.webm", "1.webm"], [2_000, 2_000], "out.webm", "webm")
    assert len(frame_times(tmp_path / "out.webm")) == 4 * FRAMES


@needs_ffmpeg
async def test_an_unreadable_segment_is_said_never_a_shorter_recording(tmp_path: Path) -> None:
    """ffmpeg stops there, keeps the first two seconds and exits with success."""
    for index in range(3):
        make_segment(tmp_path / f"{index}.mp4")
    whole = (tmp_path / "1.mp4").read_bytes()
    (tmp_path / "1.mp4").write_bytes(whole[: len(whole) // 3])  # its index was never written
    names, durations = ["0.mp4", "1.mp4", "2.mp4"], [2_000, 2_000, 2_000]
    assert not await engine().concat(tmp_path, names, durations, "out.mp4", "mp4")
    assert len(frame_times(tmp_path / "out.mp4")) == 2 * FRAMES
    assert [await engine().readable(tmp_path, name) for name in names] == [True, False, True]


@needs_ffmpeg
async def test_a_file_ffmpeg_cannot_read_is_an_error_not_a_crash(tmp_path: Path) -> None:
    (tmp_path / "seg-000000.mp4").write_bytes(b"this is not a video")
    with pytest.raises(FfmpegError, match="exited with"):
        await engine().concat(tmp_path, ["seg-000000.mp4"], [2_000], "assembled.mp4", "mp4")


async def test_a_missing_binary_is_reported_not_raised_as_an_os_error(tmp_path: Path) -> None:
    missing = Ffmpeg("hirevion-no-such-ffmpeg")
    assert not missing.available()
    assert shutil.which("hirevion-no-such-ffmpeg") is None
    with pytest.raises(FfmpegMissing, match="isn't installed"):
        await missing.concat(tmp_path, ["a.mp4"], [1_000], "out.mp4", "mp4")
