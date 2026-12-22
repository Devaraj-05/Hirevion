"""The simulator's playable recordings: real media in the formats the desktop uploads, in which
every camera and screen shows the same colour at the same moment."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from hirevion_interview_simulator import media
from hirevion_interview_simulator.telemetry import TRACKS, stand_ins

FFMPEG = media.find_ffmpeg()
needs_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="ffmpeg isn't installed: `hv ffmpeg`")

# The first pixel of the middle of the picture, as red, green and blue.
COLOURS = {"green": (0, 128, 0), "yellow": (255, 255, 0), "magenta": (255, 0, 255)}


def pixel(folder: Path, data: bytes, at: float) -> tuple[int, ...]:
    assert FFMPEG is not None
    source = folder / "recording"
    source.write_bytes(data)
    done = subprocess.run(  # noqa: S603 (our own arguments, no shell)
        [
            *(FFMPEG, "-v", "error", "-i", str(source), "-ss", str(at), "-frames:v", "1"),
            *("-vf", "crop=2:2", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"),
        ],
        capture_output=True,
        check=True,
    )
    return tuple(done.stdout[:3])


def shows(colour: str, seen: tuple[int, ...]) -> bool:
    return all(abs(a - b) < 40 for a, b in zip(COLOURS[colour], seen, strict=True))


@needs_ffmpeg
def test_every_picture_shows_its_slots_colour(tmp_path: Path) -> None:
    assert FFMPEG is not None
    for track in ("camera", "screen-1"):
        made = media.segment(FFMPEG, track, 1)
        assert (made.seq, made.offset_ms, made.duration_ms) == (1, 6_000, 6_000)
        assert shows("green", pixel(tmp_path, made.data, 2))
    assert media.segment(FFMPEG, "screen-1", 1).container == "mp4"
    sound = media.segment(FFMPEG, "mic", 0)
    assert (sound.container, sound.codec) == ("webm", "opus")
    assert sound.data.startswith(b"\x1a\x45\xdf\xa3")  # a WebM's first bytes


@needs_ffmpeg
def test_the_phones_file_runs_through_its_slots(tmp_path: Path) -> None:
    assert FFMPEG is not None
    phone = media.phone_file(FFMPEG, 3, 4)
    assert shows("yellow", pixel(tmp_path, phone, 3))
    assert shows("magenta", pixel(tmp_path, phone, 9))


@needs_ffmpeg
def test_hard_recordings_have_a_gap_a_broken_file_and_a_late_segment() -> None:
    assert FFMPEG is not None
    hard = media.hard_recordings(FFMPEG)
    numbers: dict[str, list[int]] = {}
    for made in hard.segments:
        numbers.setdefault(made.track, []).append(made.seq)
    assert numbers == {
        "camera": [0, 1, 3, 4],
        "screen-1": [0, 1, 2, 4],
        "screen-2": [0],
        "mic": [0, 1, 2, 3, 4],
    }
    assert (hard.late.track, hard.late.seq, hard.late.offset_ms) == ("camera", 2, 12_000)
    assert (hard.phone_offset_ms, hard.phone_duration_ms) == (6_000, 24_000)


def test_without_ffmpeg_the_segments_are_stand_ins() -> None:
    made = stand_ins()
    assert {segment.track for segment in made} == {track for track, *_ in TRACKS}
