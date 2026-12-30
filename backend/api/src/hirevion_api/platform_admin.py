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
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import Request
from pydantic import BaseModel
from redis.asyncio import Redis
from sqlalchemy import text

from hirevion_api.authz import Principal, requires
from hirevion_api.deps import get_db
from hirevion_api.routing import api_router
from hirevion_api.settings import ApiSettings
from hirevion_core.candidate_access.tokens import CandidateAuthSettings
from hirevion_core.identity.settings import IdentitySettings

log = logging.getLogger(__name__)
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
# A dead letter keeps the page degraded for a day; after that it's history (still listed).
DEAD_RECENT = timedelta(hours=24)
BACKUP_LATE = timedelta(hours=26)  # a daily backup, with two hours to spare


class Check(BaseModel):
    name: str
    state: State
    detail: str
    latency_ms: int | None = None


class Stream(BaseModel):
    name: str
    length: int
    newest_at: datetime | None = None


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


async def _timed(name: str, probe: Callable[[], Awaitable[None]]) -> tuple[str | None, int]:
    """None when the probe passed, else why it didn't ("timed out", or the error's type); the
    error itself is logged, never sent."""
    started = time.perf_counter()
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            await probe()
    except TimeoutError:
        log.warning("Health check %s timed out", name)
        return "timed out", round((time.perf_counter() - started) * 1000)
    except Exception as error:
        log.warning("Health check %s failed", name, exc_info=True)
        return f"failed ({type(error).__name__})", round((time.perf_counter() - started) * 1000)
    return None, round((time.perf_counter() - started) * 1000)


def _entry_time(entry_id: object) -> datetime | None:
    """A stream entry id is `<milliseconds>-<sequence>`."""
    text_id = entry_id.decode() if isinstance(entry_id, bytes) else str(entry_id)
    millis = text_id.split("-", 1)[0]
    return datetime.fromtimestamp(int(millis) / 1000, UTC) if millis.isdigit() else None


async def _streams(redis: Redis, pattern: str) -> list[Stream]:
    """Every stream matching `pattern`, its length and newest entry's time."""
    streams: list[Stream] = []
    async for key in redis.scan_iter(match=pattern, count=1000, _type="stream"):
        name = key.decode() if isinstance(key, bytes) else str(key)
        newest = await redis.xrevrange(name, count=1)
        streams.append(
            Stream(
                name=name,
                length=int(await redis.xlen(name)),
                newest_at=_entry_time(newest[0][0]) if newest else None,
            )
        )
    return sorted(streams, key=lambda stream: stream.name)


def dead_letter_check(dead: list[Stream], now: datetime) -> Check | None:
    """Degraded while an event gave up in the last day; older ones are history, still listed."""
    recent = [s for s in dead if s.newest_at is not None and now - s.newest_at < DEAD_RECENT]
    if not recent:
        return None
    return Check(
        name="dead_letters",
        state="degraded",
        detail=f"events gave up in the last 24 hours on {', '.join(s.name for s in recent)}",
    )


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


def _ago(at: datetime, now: datetime) -> str:
    hours = max(0, round((now - at).total_seconds() / 3600))
    return f"{hours} h ago" if hours < 72 else f"{hours // 24} days ago"


def judge_operations(figures: dict[str, Any], now: datetime) -> list[Check]:
    """AI calls without a price (ADR-0138), and the backups with their tested restore
    (ADR-0139), from `operations_health()`; pure, as `judge`."""
    unpriced = int(figures["unpriced_calls_day"])
    models = ", ".join(figures["unpriced_models"])
    prices = Check(
        name="ai_prices",
        state="degraded" if unpriced else "ok",
        detail=f"{unpriced} calls without a price in the last day: {models}"
        if unpriced
        else "every call has a price",
    )
    backed_up, tested = figures["backup_at"], figures["restore_test_at"]
    failed = figures["restore_test_failed_at"]
    if backed_up is None:
        return [prices, Check(name="backups", state="degraded", detail="no backup yet")]
    late = now - backed_up > BACKUP_LATE
    broken = tested is None or (failed is not None and failed > tested)
    detail = f"last good one {_ago(backed_up, now)}, "
    detail += (
        "a restore was never tested"
        if tested is None and failed is None
        else "the last tested restore failed"
        if broken or tested is None
        else f"restore tested {_ago(tested, now)} in {round(figures['restore_test_seconds'])} s"
    )
    state: State = "down" if late else "degraded" if broken else "ok"
    return [prices, Check(name="backups", state=state, detail=detail)]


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

    operations: dict[str, Any] = {}

    async def database_operations() -> None:
        async with db.unscoped() as session:
            row = (await session.execute(text("SELECT * FROM operations_health()"))).mappings()
            operations.update(row.one())

    db_error, db_ms = await _timed("database", database)
    vk_error, vk_ms = await _timed("valkey", valkey)
    checks = [
        Check(
            name="database",
            state="down" if db_error else "ok",
            detail=db_error or "answering",
            latency_ms=db_ms,
        ),
        Check(
            name="valkey",
            state="down" if vk_error else "ok",
            detail=vk_error or "answering",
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
    if not vk_error:

        async def listed() -> None:
            streams.extend(await _streams(redis, "hv:events:*"))
            dead.extend(await _streams(redis, "hv:dead:*"))

        list_error, _ = await _timed("streams", listed)
        if list_error:
            checks.append(Check(name="streams", state="degraded", detail=f"listing {list_error}"))
        elif (late := dead_letter_check(dead, datetime.now(UTC))) is not None:
            checks.append(late)
    if not db_error:
        checks.extend(judge(figures))
        late_error, _ = await _timed("operations", database_operations)
        if not late_error:
            checks.extend(judge_operations(operations, datetime.now(UTC)))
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
    api: ApiSettings = request.app.state.api_settings
    return security_groups(
        request.app.state.identity,
        request.app.state.candidate_auth,
        {
            "rate_limit_per_ip": f"{api.ip_rate_limit} per {api.ip_rate_window_seconds} s",
            "max_body_bytes": api.max_body_bytes,
            "max_upload_bytes": api.max_upload_bytes,
            "max_archive_upload_bytes": api.max_archive_upload_bytes,
        },
    )
