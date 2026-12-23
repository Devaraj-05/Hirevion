"""The evidence manager (PRD §54's fifth stage, §67).

- **Snapshots:** the desktop asks for an upload slot (a write-only URL for one blob that lives five
  minutes), uploads the image and names the blob in the event's `evidence`. A slot is a row with
  no event until an event claims it. A claimed slot can't be given out again, so evidence can't be
  replaced after the fact.
- **Server evidence:** for an event worth a reviewer's attention the server adds references of its
  own: the process's metadata, the transcript around it, and the window of the recording that
  covers it (SP-12 resolves the window to segments). Nothing here stores media.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Conflict, Invalid, NotFound, TooLarge
from hirevion_core.models import ProctorEvent, ProctorEvidence, ProctorSession
from hirevion_core.proctoring.catalogue import EVIDENCE_KINDS, RANK
from hirevion_core.proctoring.rules import POSSIBLE_PHONE
from hirevion_core.storage.paths import BlobPath, interview_blob

UPLOAD_TTL = timedelta(minutes=5)
MAX_BYTES = 2 * 1024 * 1024
MAX_SLOTS_PER_SESSION = 500
SNAPSHOT_TTL = timedelta(seconds=120)
# A picture for every proctoring event at WARNING or above (C8-18, owner 2026-12-04), one per
# event name every 30 s and 120 an interview; the policy's `evidence.snapshots` can change each.
MAX_SNAPSHOTS = 120
SNAPSHOT_MIN_SEVERITY = "WARNING"
SNAPSHOT_COOLDOWN_SECONDS = 30
# What a picture should show, by the event's source: the candidate and the room on the webcam,
# the computer on the screen. The third eye's pictures come from the vision agent; the
# interview's own events (a telemetry gap, an interruption) have nothing to show.
CAPTURES = {
    "camera": "camera",
    "audio": "camera",
    "native": "screen",
    "screen": "screen",
    "editor": "screen",
}
MAX_PENDING = 5
CONTENT_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
SLOT_KINDS = ("screen", "camera")
# What the contract's evidence `type` means in §67's terms.
TYPE_ALIASES = {"snapshot": "screenshot"}
WINDOW_BEFORE = timedelta(seconds=10)
WINDOW_AFTER = timedelta(seconds=10)
_SHA256 = re.compile(r"[0-9a-f]{64}")
PROCESS_FIELDS = (
    "name",
    "pid",
    "path",
    "publisher",
    "signer",
    "sha256",
    "window_title",
    "matched_by",
)


class Uploads(Protocol):
    def upload_url(
        self, organization_id: UUID, path: BlobPath, expires: timedelta = ...
    ) -> str: ...


@dataclass(frozen=True, slots=True)
class UploadSlot:
    blob_path: str
    upload_url: str
    headers: dict[str, str]


async def issue_upload(
    session: AsyncSession,
    proctor: ProctorSession,
    storage: Uploads,
    *,
    kind: str,
    seq: int | None,
    request_id: UUID | None = None,
    content_type: str,
    size: int,
    sha256: str,
) -> UploadSlot:
    """A write-only slot for one snapshot. With `request_id` it answers a snapshot the server
    asked for (`seq` isn't needed, and the blob is linked to the request's event at once);
    otherwise it is one the device chose to take for event `seq`. Asking again for an unclaimed
    slot with the same hash gives the same blob a fresh URL, so a retry is safe."""
    extension = CONTENT_TYPES.get(content_type)
    if kind not in SLOT_KINDS or extension is None or (request_id is None and (seq or 0) < 1):
        raise Invalid("invalid-evidence", "That snapshot can't be accepted")
    digest = sha256.lower()
    if not _SHA256.fullmatch(digest):
        raise Invalid("invalid-evidence", "The snapshot's SHA-256 isn't valid", field="sha256")
    if not 0 < size <= MAX_BYTES:
        raise TooLarge("evidence-too-large", "Snapshots are at most 2 MB")
    if request_id is not None:
        return await _answer_request(
            session, proctor, storage, request_id, kind, extension, content_type, size, digest
        )
    path = interview_blob(
        proctor.organization_id, proctor.interview_id, "evidence", f"{seq}-{kind}.{extension}"
    )
    existing = await session.scalar(
        select(ProctorEvidence).where(
            ProctorEvidence.proctor_session_id == proctor.id,
            ProctorEvidence.blob_path == str(path),
        )
    )
    if existing is not None:
        if existing.proctor_event_id is not None or existing.sha256 != digest:
            raise Conflict("evidence-locked", "That snapshot slot was already used")
    else:
        used = await session.scalar(
            select(func.count())
            .select_from(ProctorEvidence)
            .where(
                ProctorEvidence.proctor_session_id == proctor.id, ProctorEvidence.origin == "client"
            )
        )
        if (used or 0) >= MAX_SLOTS_PER_SESSION:
            raise TooLarge("evidence-limit", "Too many snapshots for this interview")
        session.add(
            ProctorEvidence(
                organization_id=proctor.organization_id,
                proctor_session_id=proctor.id,
                interview_id=proctor.interview_id,
                kind="screenshot",
                origin="client",
                blob_path=str(path),
                content_type=content_type,
                bytes=size,
                sha256=digest,
                ref={"capture": kind, "seq": seq},
            )
        )
        await session.flush()
    url = storage.upload_url(proctor.organization_id, path, UPLOAD_TTL)
    return UploadSlot(str(path), url, {"x-ms-blob-type": "BlockBlob"})


# A look-away gets the screen, the webcam and the phone at the same moment (C8-20, owner
# 2026-12-04): what was on the screen, where the candidate looked, and the desk and the room.
LOOK_AWAY = "GAZE_DEVIATION"
LOOK_AWAY_CAPTURES = ("screen", "camera", "third_eye")
# The purpose of the notice each picture belongs to.
PICTURED_BY = {"screen": "screen", "camera": "video", "third_eye": "third_eye"}
# The phone's picture is the vision agent's to take; the desktop answers the others.
DESKTOP_CAPTURES = SLOT_KINDS


def captures_for(event: str, source: str) -> tuple[str, ...]:
    """The pictures an event calls for: three for a look-away, else one by its source."""
    if event == LOOK_AWAY:
        return LOOK_AWAY_CAPTURES
    capture = CAPTURES.get(source)
    return (capture,) if capture else ()


def snapshot_wanted(
    settings: Mapping[str, Any],
    state: Mapping[str, Any],
    *,
    event: str,
    severity: str,
    source: str,
    now: datetime,
    third_eye: bool = True,
    to_judge: bool = False,
    declined: Collection[str] = (),
) -> tuple[str, ...]:
    """The pictures to ask for when `event` is raised, none when: pictures are off, the event
    isn't serious enough or has nothing to show, the interview's allowance is used up (each
    picture counts) or the same event got some in the last `cooldown_seconds`. `third_eye`:
    the interview uses a phone, so a look-away asks for its picture too. `to_judge`: only the
    picture can say what this was (a possible phone), so it is asked for at any severity.
    `declined`: a candidate who refused a recording isn't photographed instead (ADR-0128)."""
    captures = tuple(
        c
        for c in captures_for(event, source)
        if (third_eye or c != "third_eye") and PICTURED_BY.get(c) not in declined
    )
    if not captures or not settings.get("enabled", True):
        return ()
    floor = str(settings.get("min_severity") or SNAPSHOT_MIN_SEVERITY)
    serious = RANK.get(severity, 0) >= RANK.get(floor, RANK[SNAPSHOT_MIN_SEVERITY])
    if not serious and not to_judge:
        return ()
    left = int(settings.get("max", MAX_SNAPSHOTS)) - int(state.get("snapshots", 0))
    if left <= 0:
        return ()
    last = (state.get("snapshot_last") or {}).get(event)
    cooldown = timedelta(seconds=int(settings.get("cooldown_seconds", SNAPSHOT_COOLDOWN_SECONDS)))
    if last is not None and now - datetime.fromisoformat(str(last)) < cooldown:
        return ()
    return captures[:left]


def request_snapshots(
    session: AsyncSession, proctor: ProctorSession, event: ProctorEvent, now: datetime
) -> int:
    """Asks the desktop for a picture when an event is raised at WARNING or above (C8-18; it was
    CRITICAL only): the webcam for the candidate and the room, the screen for the computer.
    Evidence taken at the time, not reconstructed later: the request reaches the desktop in the
    heartbeat's answer and expires after two minutes (an old picture proves nothing). Returns how
    many were asked for (0 or 1). The event must already have its id."""
    settings = (proctor.policy.get("evidence") or {}).get("snapshots") or {}
    state = dict(proctor.nudges or {})
    captures = snapshot_wanted(
        settings,
        state,
        event=event.event,
        severity=event.severity,
        source=event.source,
        now=now,
        third_eye=str(proctor.policy.get("third_eye") or "off") != "off",
        to_judge=POSSIBLE_PHONE in ((event.details or {}).get("server") or {}).get("reasons", ()),
        declined=proctor.policy.get("declined") or (),
    )
    for capture in captures:
        session.add(
            ProctorEvidence(
                organization_id=proctor.organization_id,
                proctor_session_id=proctor.id,
                interview_id=proctor.interview_id,
                proctor_event_id=event.id,
                kind="screenshot",
                origin="server",
                ref={"capture": capture, "status": "requested", "requested_at": now.isoformat()},
            )
        )
    if captures:
        state["snapshots"] = int(state.get("snapshots", 0)) + len(captures)
        state["snapshot_last"] = {
            **(state.get("snapshot_last") or {}),
            event.event: now.isoformat(),
        }
        proctor.nudges = state
    return len(captures)


async def pending_requests(
    session: AsyncSession, proctor: ProctorSession, now: datetime
) -> list[ProctorEvidence]:
    """The snapshot requests the desktop should still answer (newest two minutes, oldest first):
    the screen and the webcam; the phone's are the vision agent's (C8-20)."""
    rows = await session.scalars(
        select(ProctorEvidence)
        .where(
            ProctorEvidence.proctor_session_id == proctor.id,
            ProctorEvidence.origin == "server",
            ProctorEvidence.blob_path.is_(None),
            ProctorEvidence.ref["status"].astext == "requested",
            ProctorEvidence.ref["capture"].astext.in_(DESKTOP_CAPTURES),
            ProctorEvidence.created_at >= now - SNAPSHOT_TTL,
        )
        .order_by(ProctorEvidence.created_at)
        .limit(MAX_PENDING)
    )
    return list(rows.all())


async def third_eye_requests(
    session: AsyncSession, interview_id: UUID, now: datetime
) -> list[ProctorEvidence]:
    """The phone pictures asked for and not yet taken (newest two minutes, oldest first): the
    vision agent takes them from the frame it is looking at (C8-20)."""
    rows = await session.scalars(
        select(ProctorEvidence)
        .where(
            ProctorEvidence.interview_id == interview_id,
            ProctorEvidence.origin == "server",
            ProctorEvidence.blob_path.is_(None),
            ProctorEvidence.ref["status"].astext == "requested",
            ProctorEvidence.ref["capture"].astext == "third_eye",
            ProctorEvidence.created_at >= now - SNAPSHOT_TTL,
        )
        .order_by(ProctorEvidence.created_at)
        .limit(MAX_PENDING)
    )
    return list(rows.all())


async def answer_third_eye(
    session: AsyncSession,
    interview_id: UUID,
    request_id: UUID,
    *,
    blob_path: str,
    size: int,
    digest: str,
    now: datetime,
) -> bool:
    """Files the vision agent's picture against its request; False when the request is gone
    (answered already, or another interview's)."""
    row = await session.scalar(
        select(ProctorEvidence)
        .where(
            ProctorEvidence.id == request_id,
            ProctorEvidence.interview_id == interview_id,
            ProctorEvidence.origin == "server",
            ProctorEvidence.blob_path.is_(None),
            ProctorEvidence.ref["capture"].astext == "third_eye",
        )
        .with_for_update()
    )
    if row is None:
        return False
    row.blob_path, row.content_type, row.bytes, row.sha256 = blob_path, "image/jpeg", size, digest
    row.ref = {**row.ref, "status": "uploaded", "uploaded_at": now.isoformat()}
    return True


async def _answer_request(
    session: AsyncSession,
    proctor: ProctorSession,
    storage: Uploads,
    request_id: UUID,
    kind: str,
    extension: str,
    content_type: str,
    size: int,
    digest: str,
) -> UploadSlot:
    row = await session.scalar(
        select(ProctorEvidence)
        .where(
            ProctorEvidence.id == request_id,
            ProctorEvidence.proctor_session_id == proctor.id,
            ProctorEvidence.origin == "server",
            ProctorEvidence.ref["status"].astext.in_(("requested", "issued")),
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound("snapshot-request-not-found", "No such snapshot request")
    if row.ref.get("capture") != kind:
        raise Invalid("invalid-evidence", "That isn't the kind of snapshot that was asked for")
    if row.ref["status"] == "issued" and row.sha256 != digest:
        raise Conflict("evidence-locked", "That snapshot request was already answered")
    path = interview_blob(
        proctor.organization_id,
        proctor.interview_id,
        "evidence",
        f"{request_id.hex[:16]}-{kind}.{extension}",
    )
    row.blob_path, row.content_type, row.bytes, row.sha256 = str(path), content_type, size, digest
    row.ref = {**row.ref, "status": "issued", "issued_at": datetime.now(UTC).isoformat()}
    return UploadSlot(
        str(path),
        storage.upload_url(proctor.organization_id, path, UPLOAD_TTL),
        {"x-ms-blob-type": "BlockBlob"},
    )


async def link(
    session: AsyncSession,
    proctor: ProctorSession,
    event: ProctorEvent,
    references: Sequence[Mapping[str, str]],
) -> list[str]:
    """Attaches the snapshots an event names. Returns the references it refused: a blob this
    session was never given a slot for, or one another event already holds."""
    refused: list[str] = []
    for reference in references:
        path = reference["blob_path"]
        row = await session.scalar(
            select(ProctorEvidence).where(
                ProctorEvidence.proctor_session_id == proctor.id,
                ProctorEvidence.blob_path == path,
            )
        )
        if row is None or row.proctor_event_id not in (None, event.id):
            refused.append(path)
            continue
        kind = TYPE_ALIASES.get(reference["type"], reference["type"])
        row.proctor_event_id = event.id
        if kind in EVIDENCE_KINDS and kind != row.kind:
            row.kind = kind
    return refused


def server_references(
    event: ProctorEvent,
    policy: Mapping[str, Any],
    *,
    interview_started_at: datetime | None,
) -> list[ProctorEvidence]:
    """The references the server adds for an event at WARNING or above (not yet saved)."""
    if RANK[event.severity] < RANK["WARNING"]:
        return []
    start = event.started_at - WINDOW_BEFORE
    end = event.started_at + timedelta(milliseconds=event.duration_ms or 0) + WINDOW_AFTER

    def row(kind: str, **fields: Any) -> ProctorEvidence:
        return ProctorEvidence(
            organization_id=event.organization_id,
            proctor_session_id=event.proctor_session_id,
            interview_id=event.interview_id,
            proctor_event_id=event.id,
            kind=kind,
            origin="server",
            **fields,
        )

    rows: list[ProctorEvidence] = []
    if event.event == "BLOCKED_PROCESS_DETECTED":
        metadata = {key: event.details[key] for key in PROCESS_FIELDS if key in event.details}
        if metadata:
            rows.append(row("process_metadata", ref=metadata))
    recording = policy.get("recording") or {}
    if recording.get("screen"):
        rows.append(row("screen_segment", window_start=start, window_end=end))
    if recording.get("camera") and event.source in ("camera", "third_eye", "native", "interview"):
        rows.append(row("camera_segment", window_start=start, window_end=end))
    if event.source == "third_eye":
        rows.append(row("third_eye_segment", window_start=start, window_end=end))
    if interview_started_at is not None:
        offset = int((event.started_at - interview_started_at).total_seconds() * 1000)
        rows.append(
            row(
                "transcript_segment",
                window_start=start,
                window_end=end,
                ref={"from_ms": max(0, offset - 10_000), "to_ms": max(0, offset) + 20_000},
            )
        )
    return rows


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
