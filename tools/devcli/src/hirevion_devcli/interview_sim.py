"""`hv interview-sim` (SP-09): one simulated candidate through a real interview on the running
API. It seeds a synthetic job, candidate and library in the development organisation (`hv
seed-identity` first), signs in like the desktop app and answers as the chosen persona. It also
plays the interviewer, with the voice agent's own engine calls, and holds the agent's key so no
real agent joins; the transcript is then on the interview's page."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

import httpx
from redis.asyncio import Redis

from hirevion_core.ai import build_ai
from hirevion_core.ai.settings import load_ai_settings
from hirevion_core.db.session import create_database
from hirevion_core.identity.settings import load_identity_settings
from hirevion_core.interview_session.conductor import Conductor, agent_key
from hirevion_core.interview_session.held_key import HeldKey
from hirevion_core.settings import load_core_settings
from hirevion_core.storage.service import load_optional_storage
from hirevion_interview_simulator.client import DesktopClient
from hirevion_interview_simulator.interviewer import Interviewer
from hirevion_interview_simulator.personas import persona
from hirevion_interview_simulator.run import SimulationReport, simulate
from hirevion_interview_simulator.seed import NotSeeded, seed_development_interview
from hirevion_interview_simulator.telemetry import TelemetryReport, send_telemetry

__all__ = ["NotSeeded", "SimulationRun", "run_simulation"]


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


async def run_simulation(
    name: str,
    api_url: str,
    *,
    telemetry: bool = True,
    password: str | None = None,
    coding: bool = False,
) -> SimulationRun:
    """One simulated interview. With `telemetry` (the default) the desktop's proctoring events and
    recording segments are sent too, so the run has data for every part of the reports."""
    candidate = persona(name)
    seed = await seed_development_interview(
        password=password or secrets.token_urlsafe(18), coding=coding
    )
    candidate.knowledge = dict(seed.knowledge)
    sent: list[TelemetryReport] = []
    async with httpx.AsyncClient(timeout=30) as http:
        desktop = DesktopClient(http, base_url=api_url)
        await desktop.login(seed.email, seed.password)

        async def after_start(client: DesktopClient, interview_id: str) -> None:
            storage = load_optional_storage()
            urls = (
                (storage.settings.public_endpoint, storage.settings.internal_endpoint)
                if storage is not None
                else None
            )
            sent.append(
                await send_telemetry(client, interview_id, uploader=http, storage_urls=urls)
            )
            if storage is not None:
                await storage.aclose()

        async with interviewer(seed.organization_id, seed.interview_id) as voice:
            report = await simulate(
                desktop,
                str(seed.interview_id),
                candidate,
                voice,
                after_start=after_start if telemetry else None,
            )
    url = f"{load_identity_settings().web_origin.rstrip('/')}/interviews/{seed.interview_id}"
    return SimulationRun(report, seed.interview_id, url, sent[0] if sent else None, seed.email)
