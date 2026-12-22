"""What the desktop sends while an interview runs, besides the answers (SP-17): a proctor session
with events that fall in every section of PRD §68's report, a heartbeat, and short recording
segments for the camera, microphone and screen. A run through the simulator then has data for the
proctoring report and the review workspace, as a real one would.

The events are scripted, not random: the same run always makes the same report."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from hirevion_interview_simulator.client import DesktopClient
from hirevion_interview_simulator.media import Segment


def _eye_check(taken_at: datetime) -> dict[str, Any]:
    """What a passed eye check says: five still looks, at the screen's corners and its middle.
    Without one a look away isn't measured, so it counts for nothing (C9, ADR-0112)."""

    def look(across: float, down: float) -> dict[str, float]:
        turned = {"yaw": across * 0.12, "pitch": 0.5 + down * 0.1}
        return {**turned, "eyeX": 0, "eyeY": 0, "samples": 3, "spread": 0.05}

    return {
        "taken_at": taken_at.isoformat(),
        "corners": {
            "topLeft": look(1, -1),
            "topRight": look(-1, -1),
            "bottomRight": look(-1, 1),
            "bottomLeft": look(1, 1),
        },
        "centre": look(0, 0),
    }


# (event, source, duration_ms, confidence, details): one for each of the report's event sections.
SCRIPT: tuple[tuple[str, str, int | None, float, dict[str, Any]], ...] = (
    ("GAZE_CALIBRATED", "camera", 0, 1.0, {}),
    (
        "APPLICATION_FOCUS_CHANGE",
        "native",
        4_000,
        1.0,
        {"previous_app": "interview", "new_app": "chrome"},
    ),
    (
        "BLOCKED_PROCESS_DETECTED",
        "native",
        None,
        1.0,
        {"category": "remote_access", "process": "anydesk"},
    ),
    ("FACE_ABSENT", "camera", 7_000, 0.92, {"phase": "ended", "level": "warning"}),
    ("GAZE_DEVIATION", "camera", 12_000, 0.7, {}),
    ("PHONE_DETECTED", "camera", 2_000, 0.88, {}),
    ("EXTERNAL_DISPLAY_CHANGE", "native", None, 1.0, {"displays": 2}),
    ("CAMERA_DISCONNECTED", "camera", 3_000, 1.0, {}),
    ("CAMERA_RECONNECTED", "camera", None, 1.0, {}),
)
TRACKS = (
    ("camera", "webm", "vp8"),
    ("mic", "webm", "opus"),
    ("screen-1", "mp4", "h264"),
)
SEGMENTS_PER_TRACK = 2
SEGMENT_MS = 10_000


@dataclass
class TelemetryReport:
    proctor_session_id: str
    events: int
    segments: int
    refused: list[str] = field(default_factory=list)


def stand_ins() -> list[Segment]:
    """Segments for a machine without ffmpeg: enough to be stored, hashed and acknowledged, but
    not playable (`media.py` makes the ones that are)."""
    return [
        Segment(
            track,
            seq,
            seq * SEGMENT_MS,
            SEGMENT_MS,
            container,
            codec,
            f"simulated {track} segment {seq}\n".encode() * 64,
        )
        for track, container, codec in TRACKS
        for seq in range(SEGMENTS_PER_TRACK)
    ]


async def send_segment(
    client: DesktopClient,
    interview_id: str,
    made: Segment,
    recording_began: datetime,
    *,
    uploader: httpx.AsyncClient,
    storage_urls: tuple[str, str] | None = None,
) -> int:
    """One segment as the desktop sends it: ask for a place, upload, have it acknowledged.
    Answers the upload's status; anything from 300 on was refused and isn't acknowledged."""
    digest = hashlib.sha256(made.data).hexdigest()
    asked = await client.ask_segment_upload(
        interview_id,
        {
            "interview_id": interview_id,
            "track": made.track,
            "seq": made.seq,
            "started_at": (recording_began + timedelta(milliseconds=made.offset_ms)).isoformat(),
            "duration_ms": made.duration_ms,
            "bytes": len(made.data),
            "sha256": digest,
            "container": made.container,
            "codec": made.codec,
        },
    )
    url = str(asked["upload_url"])
    if storage_urls is not None:
        url = url.replace(*storage_urls, 1)
    put = await uploader.put(url, content=made.data, headers=asked["headers"])
    if put.status_code < 300:
        await client.acknowledge_segment(interview_id, str(asked["segment_id"]), digest)
    return put.status_code


async def send_telemetry(
    client: DesktopClient,
    interview_id: str,
    *,
    uploader: httpx.AsyncClient,
    storage_urls: tuple[str, str] | None = None,
    segments: Sequence[Segment] | None = None,
    recording_began: datetime | None = None,
) -> TelemetryReport:
    """Opens the interview's proctor session, sends its events and a heartbeat, and uploads and
    acknowledges the recording `segments` (stand-ins unless given). They follow
    `recording_began`, or end now. `storage_urls` is (public, internal): the desktop uploads to
    the public address, which a script on this machine reaches by the internal one."""
    opened = await client.open_proctor_session(interview_id)
    session_id = str(opened["proctor_session_id"])
    now = datetime.now(UTC)
    events = [
        {
            "seq": number,
            "event": name,
            "source": source,
            "started_at": (now - timedelta(milliseconds=(len(SCRIPT) - number) * 100)).isoformat(),
            **({"duration_ms": duration} if duration is not None else {}),
            "confidence": confidence,
            "details": details
            or (_eye_check(now - timedelta(minutes=5)) if name == "GAZE_CALIBRATED" else {}),
        }
        for number, (name, source, duration, confidence, details) in enumerate(SCRIPT, start=1)
    ]
    await client.proctor_events(interview_id, session_id, events)
    await client.proctor_heartbeat(interview_id, session_id, seq_high=len(events))
    report = TelemetryReport(session_id, len(events), 0)
    made = stand_ins() if segments is None else segments
    length = max((s.offset_ms + s.duration_ms for s in made), default=0)
    began = recording_began or now - timedelta(milliseconds=length)
    for one in made:
        status = await send_segment(
            client, interview_id, one, began, uploader=uploader, storage_urls=storage_urls
        )
        if status >= 300:
            report.refused.append(f"{one.track}-{one.seq}: {status}")
        else:
            report.segments += 1
    return report
