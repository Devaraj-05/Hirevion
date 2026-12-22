"""Recording segments the review player can really play (C9): made with ffmpeg in the formats the
desktop uploads, so an assembled recording can be watched and checked from end to end.

Every `SLOT_MS` of the interview has its own colour and its own tone, on every camera and screen
alike. Whatever moment is on the player, all recordings must then show one colour: that is how a
person, or `recordings.spec.ts`, sees that they are in step.
"""

from __future__ import annotations

import re
import subprocess
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from hirevion_core.recordings.ffmpeg import Ffmpeg
from hirevion_core.recordings.settings import load_recording_settings

SLOT_MS = 6_000
COLOURS = ("red", "green", "blue", "yellow", "magenta")
"""What each slot shows, as ffmpeg names them; `green` is the web's `#008000`."""
FRAMES = 10
SIZES = {"camera": "640x360", "third-eye": "640x360", "screen": "960x540"}


@dataclass(frozen=True, slots=True)
class Segment:
    """One segment of a track, `offset_ms` after the recording began."""

    track: str
    seq: int
    offset_ms: int
    duration_ms: int
    container: str
    codec: str
    data: bytes


def find_ffmpeg() -> str | None:
    """The ffmpeg this machine has (`HV_FFMPEG_PATH`, else PATH), or None."""
    return Ffmpeg(load_recording_settings().ffmpeg_path).resolve()


def _run(ffmpeg: str, *arguments: str) -> tuple[bytes, str]:
    done = subprocess.run(  # noqa: S603 (our own arguments, no shell)
        [ffmpeg, "-hide_banner", "-y", *arguments], capture_output=True, check=False
    )
    return done.stdout, done.stderr.decode(errors="replace")


@cache
def _h264(ffmpeg: str) -> str:
    """The H.264 encoder this build has; which ones it may hold depends on its licence."""
    listed = _run(ffmpeg, "-encoders")[0].decode(errors="replace")
    for name in ("libx264", "h264_mf", "libopenh264"):
        if re.search(rf"^ V\S+ {name} ", listed, re.MULTILINE):
            return name
    raise RuntimeError("this ffmpeg has no H.264 encoder: `hv ffmpeg` fetches one that does")


def _picture(kind: str, slots: Iterable[int]) -> list[str]:
    """ffmpeg's inputs: the slots' colours one after another, with a square that crosses the
    picture in each slot so that a frozen one shows."""
    size, seconds = SIZES[kind], SLOT_MS / 1000
    graph: list[str] = []
    names = ""
    for index, slot in enumerate(slots):
        colour = f"color=c={COLOURS[slot % len(COLOURS)]}:s={size}:r={FRAMES}:d={seconds}"
        square = f"color=c=white:s=24x24:r={FRAMES}:d={seconds}"
        graph += [f"{colour}[b{index}]", f"{square}[s{index}]"]
        graph.append(f"[b{index}][s{index}]overlay=x=(W-w)*t/{seconds}:y=H-40[v{index}]")
        names += f"[v{index}]"
    slot_count = names.count("[")
    graph.append(f"{names}concat=n={slot_count}[out0]" if slot_count > 1 else "[v0]null[out0]")
    return ["-f", "lavfi", "-i", ";".join(graph)]


def _vp8(ffmpeg: str, kind: str, slots: list[int]) -> bytes:
    """A WebM as a browser's recorder writes it: to a stream, so without a length or an index."""
    data, said = _run(
        ffmpeg,
        *_picture(kind, slots),
        *("-c:v", "libvpx", "-pix_fmt", "yuv420p", "-b:v", "400k"),
        *("-deadline", "realtime", "-cpu-used", "8"),
        *("-g", str(2 * FRAMES), "-f", "webm", "pipe:1"),
    )
    if not data:
        raise RuntimeError(f"ffmpeg made no {kind} segment: {said[-300:]}")
    return data


def _tone(ffmpeg: str, slot: int) -> bytes:
    sound = f"sine=frequency={220 * (slot % len(COLOURS) + 1)}:duration={SLOT_MS / 1000}"
    data, said = _run(
        ffmpeg, "-f", "lavfi", "-i", sound, "-c:a", "libopus", "-b:a", "32k", "-f", "webm", "pipe:1"
    )
    if not data:
        raise RuntimeError(f"ffmpeg made no sound: {said[-300:]}")
    return data


def _h264_file(ffmpeg: str, slot: int) -> bytes:
    """A screen segment: an MP4 of its own, as the desktop's encoder closes one per segment."""
    with tempfile.TemporaryDirectory(prefix="hv-sim-") as folder:
        path = Path(folder) / "screen.mp4"
        _, said = _run(
            ffmpeg,
            *_picture("screen", [slot]),
            *("-c:v", _h264(ffmpeg), "-pix_fmt", "yuv420p", "-b:v", "600k"),
            *("-g", str(2 * FRAMES), str(path)),
        )
        if not path.exists() or path.stat().st_size == 0:
            raise RuntimeError(f"ffmpeg made no screen segment: {said[-300:]}")
        return path.read_bytes()


def segment(ffmpeg: str, track: str, slot: int, seq: int | None = None) -> Segment:
    """The segment of `track` for one slot of the interview."""
    kind = track.split("-")[0]
    seq = slot if seq is None else seq
    if kind == "screen":
        made = ("mp4", "h264", _h264_file(ffmpeg, slot))
    elif kind == "mic":
        made = ("webm", "opus", _tone(ffmpeg, slot))
    else:
        made = ("webm", "vp8", _vp8(ffmpeg, kind, [slot]))
    return Segment(track, seq, slot * SLOT_MS, SLOT_MS, *made)


def phone_file(ffmpeg: str, first: int, last: int) -> bytes:
    """What LiveKit's Egress writes of the phone's camera: one file for the whole time it was
    connected, from slot `first` to `last`."""
    return _vp8(ffmpeg, "third-eye", list(range(first, last + 1)))


@dataclass(frozen=True, slots=True)
class HardRecordings:
    """An interview's recordings with everything that goes wrong in one (`hard_recordings`)."""

    segments: tuple[Segment, ...]
    late: Segment
    phone: bytes
    phone_offset_ms: int
    phone_duration_ms: int


def hard_recordings(ffmpeg: str) -> HardRecordings:
    """Half a minute in five slots:

    - the camera, whose third segment is still on the candidate's computer when it ends (`late`);
    - the first screen, whose fourth segment was lost for good;
    - a second screen whose only segment is noise, which nothing can play;
    - the microphone, whole;
    - the phone's camera, connected from the second slot on.
    """
    everything = range(len(COLOURS))
    camera = [segment(ffmpeg, "camera", slot) for slot in everything]
    noise = b"not a recording\n" * 512
    return HardRecordings(
        segments=(
            *(made for made in camera if made.seq != 2),
            *(segment(ffmpeg, "screen-1", slot) for slot in everything if slot != 3),
            Segment("screen-2", 0, 0, SLOT_MS, "mp4", "h264", noise),
            *(segment(ffmpeg, "mic", slot) for slot in everything),
        ),
        late=camera[2],
        phone=phone_file(ffmpeg, 1, len(COLOURS) - 1),
        phone_offset_ms=SLOT_MS,
        phone_duration_ms=SLOT_MS * (len(COLOURS) - 1),
    )
