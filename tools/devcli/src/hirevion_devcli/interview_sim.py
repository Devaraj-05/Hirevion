"""`hv interview-sim` (SP-09): one simulated candidate through a real interview on the running
API. It seeds a synthetic job, candidate and library in the development organisation (`hv
seed-identity` first), signs in like the desktop app and answers as the chosen persona. It also
plays the interviewer, with the voice agent's own engine calls, and holds the agent's key so no
real agent joins; the transcript is then on the interview's page."""

from __future__ import annotations

import secrets
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import httpx
from redis.asyncio import Redis

from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import load_ai_settings
from hirevion_core.db.session import create_database
from hirevion_core.identity.settings import load_identity_settings
from hirevion_core.ids import uuid7
from hirevion_core.interview_session.conductor import Conductor, agent_key
from hirevion_core.interview_session.held_key import HeldKey
from hirevion_core.models import Recording
from hirevion_core.recordings import tracks
from hirevion_core.settings import load_core_settings
from hirevion_core.storage.paths import interview_blob, safe_filename
from hirevion_core.storage.service import StorageService, load_optional_storage
from hirevion_core.third_eye import egress
from hirevion_interview_simulator import media
from hirevion_interview_simulator.client import DesktopClient
from hirevion_interview_simulator.interviewer import Interviewer
from hirevion_interview_simulator.personas import persona
from hirevion_interview_simulator.run import SimulationReport, simulate
from hirevion_interview_simulator.seed import NotSeeded, seed_development_interview
from hirevion_interview_simulator.telemetry import (
    TRACKS,
    TelemetryReport,
    send_segment,
    send_telemetry,
)

ANSWERS = 24
"""What a simulated candidate answers before they are done: every stage, and enough to score."""

__all__ = ["NoFfmpeg", "NotSeeded", "SimulationRun", "run_simulation"]


class NoFfmpeg(Exception):
    """Hard recordings are real media, which only ffmpeg can make."""


@dataclass(frozen=True)
class SimulationRun:
    report: SimulationReport
    interview_id: UUID
    interview_url: str
    telemetry: TelemetryReport | None = None
    candidate_email: str = ""


@asynccontextmanager
async def interviewer(organization_id: UUID, interview_id: UUID) -> AsyncIterator[Interviewer]:
    """The interviewer of a simulated interview, on this machine's database, Valkey and AI."""
    core = load_core_settings()
    db, redis = create_database(core, "app"), Redis.from_url(core.valkey_url())
    ai = build_ai(load_ai_settings(), db)
    key = HeldKey(redis, agent_key(interview_id), "simulator")
    try:
        await key.acquire(wait=0)
        conductor = Conductor(db, redis, llm=ai.llm, origin="agent:simulator")
        yield Interviewer(conductor, organization_id, interview_id)
    finally:
        await key.release()
        await ai.aclose()
        await redis.aclose()
        await db.dispose()


async def _phone_recording(
    storage: StorageService,
    organization_id: UUID,
    interview_id: UUID,
    made: media.HardRecordings,
    began: datetime,
) -> None:
    """The phone's camera, as LiveKit's Egress leaves it: a whole file in the folder it shares
    with the worker, registered by the worker's own code (`third_eye.egress.collect`)."""
    track = tracks.egress_track(egress.THIRD_EYE, 1)
    path = interview_blob(
        organization_id,
        interview_id,
        tracks.EGRESS_FOLDERS[egress.THIRD_EYE],
        safe_filename(f"{track}-full.{egress.CONTAINERS[egress.THIRD_EYE]}"),
    )
    row = Recording(
        id=uuid7(),
        organization_id=organization_id,
        interview_id=interview_id,
        track=track,
        source="egress",
        status="assembly-pending",
        container=egress.CONTAINERS[egress.THIRD_EYE],
        blob_path=str(path),
        started_at=began + timedelta(milliseconds=made.phone_offset_ms),
        duration_ms=made.phone_duration_ms,
    )
    with tempfile.TemporaryDirectory(prefix="hv-egress-") as folder:
        written = Path(folder) / str(path)
        written.parent.mkdir(parents=True)
        written.write_bytes(made.phone)
        output = egress.SharedVolumeOutput(Path(folder), "/out", storage)
        payload = {"interview_id": str(interview_id), "recording_id": str(row.id)}
        db = create_database(load_core_settings(), "app")
        try:
            async with db.tenant(organization_id) as session:
                session.add(row)
            await egress.collect(db, None, output, storage, organization_id, payload)
        finally:
            await db.dispose()


@asynccontextmanager
async def _blob_storage() -> AsyncIterator[StorageService | None]:
    storage = load_optional_storage()
    try:
        yield storage
    finally:
        if storage is not None:
            await storage.aclose()


async def run_simulation(
    name: str,
    api_url: str,
    *,
    telemetry: bool = True,
    password: str | None = None,
    coding: bool = False,
    hard_recordings: bool = False,
    before_late_segment: Callable[[UUID], Awaitable[None]] | None = None,
) -> SimulationRun:
    """One simulated interview. With `telemetry` (the default) the desktop's proctoring events and
    recording segments are sent too, so the run has data for every part of the reports.

    The segments are real recordings where this machine has ffmpeg. `hard_recordings` sends the
    ones with a gap, a file nothing can play, a phone that joined late and a segment that arrives
    after the interview (`media.hard_recordings`), once `before_late_segment` returns."""
    candidate = persona(name)
    ffmpeg = media.find_ffmpeg() if telemetry else None
    hard: media.HardRecordings | None = None
    segments: list[media.Segment] | None = None
    # Made before the interview: encoding takes longer than the simulated candidate does.
    if hard_recordings:
        if ffmpeg is None:
            raise NoFfmpeg
        hard = media.hard_recordings(ffmpeg)
        segments = list(hard.segments)
    elif ffmpeg is not None:
        segments = [media.segment(ffmpeg, track, slot) for track, *_ in TRACKS for slot in (0, 1)]
    seed = await seed_development_interview(
        password=password or secrets.token_urlsafe(18), coding=coding
    )
    candidate.knowledge = dict(seed.knowledge)
    interview = str(seed.interview_id)
    sent: list[TelemetryReport] = []
    began: datetime | None = None
    async with httpx.AsyncClient(timeout=30) as http, _blob_storage() as storage:
        desktop = DesktopClient(http, base_url=api_url)
        await desktop.login(seed.email, seed.password)
        urls = (
            (storage.settings.public_endpoint, storage.settings.internal_endpoint)
            if storage is not None
            else None
        )

        async def after_start(client: DesktopClient, interview_id: str) -> None:
            nonlocal began
            if hard is not None:
                began = datetime.now(UTC)
            sent.append(
                await send_telemetry(
                    client,
                    interview_id,
                    uploader=http,
                    storage_urls=urls,
                    segments=segments,
                    recording_began=began,
                )
            )

        async with interviewer(seed.organization_id, seed.interview_id) as voice:
            report = await simulate(
                desktop,
                interview,
                candidate,
                voice,
                after_start=after_start if telemetry else None,
                ends_after=ANSWERS,
                coding=coding,
            )
        if hard is not None and began is not None and storage is not None:
            await _phone_recording(storage, seed.organization_id, seed.interview_id, hard, began)
            if before_late_segment is not None:
                await before_late_segment(seed.interview_id)
            await send_segment(
                desktop, interview, hard.late, began, uploader=http, storage_urls=urls
            )
    url = f"{load_identity_settings().web_origin.rstrip('/')}/evaluation?interview={interview}"
    return SimulationRun(report, seed.interview_id, url, sent[0] if sent else None, seed.email)
