"""Platform health and security settings (D5-4c SP-22; ADR-0061).

- Health (`platform.health.view`): the database and Valkey answer and how fast, the event
  streams and their dead letters, the outbox backlog, AI failures in the last hour, file
  storage, and organisations by status. Counts only; no tenant's rows.
- Security settings (`platform.security.manage`): what this deployment enforces (sessions,
  step-up, lockout, password checks, link and token lifetimes, request limits). Read-only:
  they are set per deployment in its environment, like the AI routes (ADR-0034).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import Request
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import text

from hirevion_api.authz import Principal, requires
from hirevion_api.deps import get_db
from hirevion_api.routing import api_router
from hirevion_api.settings import load_api_settings
from hirevion_core.candidate_access.tokens import CandidateAuthSettings
from hirevion_core.identity.settings import IdentitySettings

router = api_router(tags=["platform"])

ViewsHealth = Annotated[Principal, requires("platform.health.view")]
ManagesSecurity = Annotated[Principal, requires("platform.security.manage")]

State = Literal["ok", "degraded", "down"]
TIMEOUT_SECONDS = 2.0
# The outbox relay publishes within seconds; a minute behind is worth a look, ten is an outage.
OUTBOX_SLOW_SECONDS = 60
OUTBOX_STALLED_SECONDS = 600
AI_MIN_CALLS = 10
AI_FAILURE_SHARE = 0.2


class Check(BaseModel):
    name: str
    state: State
    detail: str
    latency_ms: int | None = None


class Stream(BaseModel):
    name: str
    length: int


class Health(BaseModel):
    checked_at: datetime
    state: State
    checks: list[Check]
    streams: list[Stream]
    dead_letters: list[Stream]
    organizations: dict[str, int]


class Setting(BaseModel):
    key: str
    value: str


class SecurityGroup(BaseModel):
    key: str
    settings: list[Setting]


async def _timed(probe: Callable[[], Awaitable[None]]) -> tuple[bool, int]:
    started = time.perf_counter()
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            await probe()
    except Exception:
        return False, round((time.perf_counter() - started) * 1000)
    return True, round((time.perf_counter() - started) * 1000)


async def _stream_lengths(redis: Redis, pattern: str) -> list[Stream]:
    streams: list[Stream] = []
    async for key in redis.scan_iter(match=pattern, count=200, _type="stream"):
        name = key.decode() if isinstance(key, bytes) else str(key)
        streams.append(Stream(name=name, length=int(await redis.xlen(name))))
    return sorted(streams, key=lambda stream: stream.name)


def worst(states: list[State]) -> State:
    return "down" if "down" in states else "degraded" if "degraded" in states else "ok"


def judge(figures: dict[str, Any]) -> list[Check]:
    """The outbox and AI checks from the counts (pure, so the thresholds are testable)."""
    oldest = float(figures["outbox_oldest_seconds"] or 0)
    pending = int(figures["outbox_pending"])
    outbox: State = (
        "down"
        if pending and oldest >= OUTBOX_STALLED_SECONDS
        else "degraded"
        if (pending and oldest >= OUTBOX_SLOW_SECONDS) or int(figures["outbox_retrying"])
        else "ok"
    )
    calls, failures = int(figures["ai_calls_hour"]), int(figures["ai_failures_hour"])
    ai: State = (
        "degraded" if calls >= AI_MIN_CALLS and failures / calls >= AI_FAILURE_SHARE else "ok"
    )
    return [
        Check(
            name="outbox",
            state=outbox,
            detail=f"{pending} waiting, oldest {round(oldest)} s, "
            f"{int(figures['outbox_retrying'])} retried more than 5 times",
        ),
        Check(name="ai", state=ai, detail=f"{failures} of {calls} calls failed in the last hour"),
    ]


@router.get("/platform/health")
async def get_platform_health(request: Request, principal: ViewsHealth) -> Health:
    """How the platform's services are doing now; counts only."""
    db = get_db(request)
    redis: Redis = request.app.state.redis
    figures: dict[str, Any] = {}

    async def database() -> None:
        async with db.unscoped() as session:
            row = (await session.execute(text("SELECT * FROM platform_health()"))).mappings().one()
            figures.update(row)

    async def valkey() -> None:
        await redis.ping()

    db_ok, db_ms = await _timed(database)
    vk_ok, vk_ms = await _timed(valkey)
    checks = [
        Check(
            name="database",
            state="ok" if db_ok else "down",
            detail="answering" if db_ok else "not answering",
            latency_ms=db_ms,
        ),
        Check(
            name="valkey",
            state="ok" if vk_ok else "down",
            detail="answering" if vk_ok else "not answering",
            latency_ms=vk_ms,
        ),
        Check(
            name="storage",
            state="ok" if request.app.state.storage is not None else "degraded",
            detail="configured" if request.app.state.storage is not None else "not configured",
        ),
    ]
    streams: list[Stream] = []
    dead: list[Stream] = []
    if vk_ok:
        streams = await _stream_lengths(redis, "hv:events:*")
        dead = await _stream_lengths(redis, "hv:dead:*")
        if any(stream.length for stream in dead):
            checks.append(
                Check(
                    name="dead_letters",
                    state="degraded",
                    detail=f"{sum(s.length for s in dead)} events gave up after their retries",
                )
            )
    if db_ok:
        checks.extend(judge(figures))
    return Health(
        checked_at=datetime.now(UTC),
        state=worst([check.state for check in checks]),
        checks=checks,
        streams=streams,
        dead_letters=dead,
        organizations={
            "active": int(figures.get("organizations_active", 0)),
            "suspended": int(figures.get("organizations_suspended", 0)),
        },
    )


def security_groups(
    identity: IdentitySettings, candidates: CandidateAuthSettings, limits: dict[str, Any]
) -> list[SecurityGroup]:
    def group(key: str, **values: object) -> SecurityGroup:
        return SecurityGroup(
            key=key, settings=[Setting(key=k, value=str(v)) for k, v in values.items()]
        )

    return [
        group(
            "staff_sessions",
            idle_minutes=identity.session_idle_minutes,
            absolute_hours=identity.session_absolute_hours,
            step_up_minutes=identity.step_up_minutes,
        ),
        group(
            "sign_in",
            lockout_after_failures=identity.lockout_threshold,
            lockout_first_seconds=identity.lockout_base_seconds,
            lockout_longest_seconds=identity.lockout_max_seconds,
            breached_password_check="on" if identity.hibp_enabled else "bundled list only",
        ),
        group(
            "links",
            reset_password_minutes=identity.reset_token_minutes,
            verify_email_hours=identity.verify_token_hours,
            set_password_hours=identity.set_password_token_hours,
            candidate_invitation_hours=identity.candidate_link_hours,
        ),
        group(
            "candidates",
            desktop_access_minutes=candidates.candidate_access_minutes,
            desktop_refresh_hours=candidates.candidate_refresh_hours,
            portal_session_hours=candidates.candidate_session_hours,
            code_minutes=candidates.candidate_otp_minutes,
            code_attempts=candidates.candidate_otp_attempts,
        ),
        group("requests", **limits),
    ]


@router.get("/platform/security")
async def get_platform_security(
    request: Request, principal: ManagesSecurity
) -> list[SecurityGroup]:
    """What this deployment enforces; set in its environment, so read-only here."""
    api = load_api_settings()
    return security_groups(
        request.app.state.identity,
        request.app.state.candidate_auth,
        {
            "rate_limit_per_ip": f"{api.ip_rate_limit} per {api.ip_rate_window_seconds} s",
            "max_body_bytes": api.max_body_bytes,
            "max_upload_bytes": api.max_upload_bytes,
        },
    )
