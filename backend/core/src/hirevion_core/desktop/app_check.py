"""Is the app on the candidate's PC the one we released (PRD §28, §60; ADR-0115)?

The server asks and the app answers: a number used once, the app's version, the SHA-256 of its own
program file, its Windows signature and whether a debugger is attached, signed with the device's
key. The server compares the fingerprint with the releases it knows. It asks before the interview
and every ten minutes during it (the question travels in the heartbeat's answer).

**What this proves, and what not.** A program that was changed has another fingerprint, so a
modified copy of the app is noticed. Somebody who writes a whole new program that knows the right
fingerprint can still lie: nothing that runs on another person's computer can rule that out. That
is why the server also checks what the app reports against what it sees itself
(`proctoring/crosscheck.py`), and why the outcome is a statement for a person and never ends an
interview.

- `verified`: a published release, with the fingerprint we registered for it.
- `outdated`: older than its channel still allows. The app must update first.
- `unknown_build`: a version we have no fingerprint for (a developer's build, or a release that
  was registered without one, or withdrawn).
- `altered`: a version we know, with another fingerprint; or the program file was changed after it
  was signed.
- `unanswered`: the app didn't answer.

A production server starts an interview only with `verified`, whatever `HV_APP_CHECK` says; a
development server lets any build in and records what it was.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import jwt
from jwt.algorithms import ECAlgorithm
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.candidate_access.dpop import DpopError, jwk_thumbprint, public_p256
from hirevion_core.desktop.releases import TAURI_ARCHES, Version, get_channel
from hirevion_core.models import AppCheck, DesktopRelease, Interview
from hirevion_core.settings import repo_env_file

TYP = "hv-app-check+jwt"
NONCE_SECONDS = 180
MAX_SKEW_SECONDS = 120
EVERY = timedelta(minutes=10)
"""How often a running interview's app is asked again."""
ANSWER_WITHIN = timedelta(minutes=2)
FRESH = timedelta(minutes=30)
"""How old a check may be when the interview starts: the candidate reads and signs after it."""
CLOCK_NOTE = timedelta(minutes=2)

Outcome = Literal["verified", "outdated", "unknown_build", "altered", "unanswered"]
Policy = Literal["require", "record"]


class AppCheckSettings(BaseSettings):
    # An empty value (as `.env.example` lists it) is unset.
    model_config = SettingsConfigDict(env_prefix="HV_", extra="ignore", env_ignore_empty=True)

    app_check: Policy | None = None
    """`HV_APP_CHECK`: `require` or `record`; unset, development and test servers record and any
    other requires."""
    environment: str = "development"


def load_app_check_settings() -> AppCheckSettings:
    return AppCheckSettings(_env_file=repo_env_file())  # type: ignore[call-arg]


def app_check_policy(settings: AppCheckSettings) -> Policy:
    if settings.environment == "production":
        return "require"
    if settings.app_check is not None:
        return settings.app_check
    return "record" if settings.environment in ("development", "test") else "require"


class Statement(BaseModel):
    """What the app says about itself, signed with the device's key."""

    model_config = ConfigDict(extra="forbid")

    nonce: str = Field(max_length=100)
    interview_id: UUID
    version: str = Field(max_length=40)
    channel: Literal["stable", "beta"] = "stable"
    arch: str = Field(max_length=10)
    executable_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    signature: Literal["valid", "none", "invalid", "unknown"]
    """What Windows says of the program file's own signature."""
    debugger: bool
    environment: list[str] = Field(default_factory=list, max_length=10)
    """The names of WebView2 override variables that were set at the start; never their values."""
    iat: float
    clock: float
    """The PC's own clock, uncorrected."""


@dataclass(frozen=True, slots=True)
class Checked:
    outcome: Outcome
    reasons: tuple[str, ...]
    may_start: bool
    minimum_version: str | None = None
    download_url: str | None = None


def _key(interview_id: UUID, nonce: str) -> str:
    return f"hv:appcheck:{interview_id}:{hashlib.sha256(nonce.encode()).hexdigest()}"


async def challenge(redis: Redis, interview_id: UUID, jkt: str) -> str:
    """A number the app must sign within three minutes; good once, for this interview and key."""
    nonce = secrets.token_urlsafe(24)
    await redis.set(_key(interview_id, nonce), jkt, ex=NONCE_SECONDS)
    return nonce


def read_statement(token: str, *, jkt: str, interview_id: UUID, now: datetime) -> Statement:
    """The statement, if the device's own key signed it, now and for this interview."""
    try:
        header = jwt.get_unverified_header(token)
        if header.get("typ") != TYP or header.get("alg") != "ES256":
            raise Invalid("app-check-invalid", "Not an app statement", field="statement")
        jwk = public_p256(header.get("jwk"))
        if not hmac.compare_digest(jwk_thumbprint(jwk), jkt):
            raise Invalid("app-check-invalid", "Signed with another key", field="statement")
        claims = jwt.decode(
            token,
            key=ECAlgorithm.from_jwk(json.dumps(jwk)),  # type: ignore[arg-type]
            algorithms=["ES256"],
            options={"verify_aud": False, "verify_exp": False, "verify_iat": False},
        )
        said = Statement.model_validate(claims)
    except (jwt.PyJWTError, DpopError, ValidationError, ValueError) as error:
        raise Invalid(
            "app-check-invalid", "The app's statement can't be read", field="statement"
        ) from error
    skew = abs(now.timestamp() - said.iat)
    if not math.isfinite(skew) or skew > MAX_SKEW_SECONDS:
        raise Invalid("app-check-stale", "The app's statement is too old", field="statement")
    if said.interview_id != interview_id:
        raise Invalid("app-check-invalid", "It is for another interview", field="statement")
    return said


async def judge(
    session: AsyncSession, said: Statement
) -> tuple[Outcome, list[str], DesktopRelease | None]:
    """What the registry says about the build, with the reasons in codes the web app words."""
    reasons: list[str] = []
    if said.debugger:
        reasons.append("debugger")
    if said.environment:
        reasons.append("webview_overrides")
    try:
        version = Version.parse(said.version)
    except ValueError as error:
        raise Invalid("invalid-version", "Not a version", field="version") from error
    channel = await get_channel(session, said.channel)
    release = await session.scalar(
        select(DesktopRelease).where(
            DesktopRelease.channel == said.channel,
            DesktopRelease.arch == TAURI_ARCHES.get(said.arch, said.arch),
            DesktopRelease.version == said.version,
        )
    )
    if said.signature == "invalid":
        return "altered", [*reasons, "signature_broken"], release
    known = release.executable_sha256 if release is not None else None
    if known is not None and not hmac.compare_digest(known, said.executable_sha256):
        return "altered", [*reasons, "fingerprint_differs"], release
    if version < Version.parse(channel.minimum_version):
        return "outdated", [*reasons, "below_minimum"], release
    if release is None:
        return "unknown_build", [*reasons, "version_not_registered"], None
    if release.status != "published":
        return "unknown_build", [*reasons, f"release_{release.status}"], release
    if known is None:
        return "unknown_build", [*reasons, "no_fingerprint_registered"], release
    return "verified", reasons, release


async def answer(
    session: AsyncSession,
    redis: Redis,
    interview: Interview,
    token: str,
    *,
    jkt: str,
    policy: Policy,
    now: datetime | None = None,
) -> tuple[Checked, AppCheck]:
    """Checks the app's answer and keeps it with the interview."""
    now = now or datetime.now(UTC)
    said = read_statement(token, jkt=jkt, interview_id=interview.id, now=now)
    held = await redis.getdel(_key(interview.id, said.nonce))
    owner = held.decode() if isinstance(held, bytes) else held
    if owner is None or not hmac.compare_digest(owner, jkt):
        raise Invalid("app-check-stale", "Ask for a new number first", field="statement")
    outcome, reasons, release = await judge(session, said)
    offset = said.clock - now.timestamp()
    if abs(offset) > CLOCK_NOTE.total_seconds():
        reasons = [*reasons, "clock_differs"]
    begun = has_begun(interview)
    row = AppCheck(
        organization_id=interview.organization_id,
        interview_id=interview.id,
        checked_at=now,
        outcome=outcome,
        reasons=reasons,
        app_version=said.version,
        channel=said.channel,
        arch=TAURI_ARCHES.get(said.arch, said.arch),
        executable_sha256=said.executable_sha256,
        signature=said.signature,
        clock_offset_seconds=max(-(2**31), min(2**31 - 1, round(offset))),
        release_id=release.id if release else None,
        device_jkt=jkt,
        during_interview=begun,
    )
    session.add(row)
    await session.flush()
    minimum = download = None
    if outcome != "verified":
        channel = await get_channel(session, said.channel)
        minimum = channel.minimum_version if outcome == "outdated" else None
        download = channel.download_url or None
    may_start = begun or outcome == "verified" or (policy == "record" and outcome != "outdated")
    return Checked(outcome, tuple(reasons), may_start, minimum, download), row


def has_begun(interview: Interview) -> bool:
    """A begun interview is never ended or kept from being rejoined over its app: the finding is
    kept for a person."""
    return interview.status in ("in_progress", "interrupted")


async def unanswered(session: AsyncSession, interview: Interview, now: datetime) -> AppCheck:
    """The app was asked during the interview and didn't answer."""
    row = AppCheck(
        organization_id=interview.organization_id,
        interview_id=interview.id,
        checked_at=now,
        outcome="unanswered",
        reasons=["no_answer"],
        during_interview=True,
    )
    session.add(row)
    await session.flush()
    return row


async def checks(session: AsyncSession, interview_id: UUID) -> list[AppCheck]:
    rows = await session.scalars(
        select(AppCheck)
        .where(AppCheck.interview_id == interview_id)
        .order_by(AppCheck.checked_at, AppCheck.id)
    )
    return list(rows)


async def require_verified(
    session: AsyncSession, interview: Interview, jkt: str, *, now: datetime | None = None
) -> None:
    """Refuses to begin unless this device's app was verified in the last half hour."""
    if has_begun(interview):
        return
    now = now or datetime.now(UTC)
    last = await session.scalar(
        select(AppCheck)
        .where(AppCheck.interview_id == interview.id, AppCheck.device_jkt == jkt)
        .order_by(AppCheck.checked_at.desc(), AppCheck.id.desc())
        .limit(1)
    )
    if last is None or last.checked_at < now - FRESH:
        raise Conflict("app-check-needed", "The app has to be checked before the interview")
    if last.outcome == "outdated":
        raise Conflict("app-outdated", "Update the interview app before the interview")
    if last.outcome != "verified":
        raise Conflict(
            "app-not-verified", "This copy of the app isn't one we released. Install it again"
        )


_WORST: tuple[Outcome, ...] = ("altered", "unanswered", "outdated", "unknown_build", "verified")


def summary(rows: list[AppCheck]) -> dict[str, Any] | None:
    """One line for the recruiter: the worst answer, how many there were and what they said. A
    single unanswered question among answered ones is a dropped connection, not the result."""
    if not rows:
        return None
    outcomes = [row.outcome for row in rows]
    answered = [one for one in outcomes if one != "unanswered"]
    counted = answered if answered and outcomes.count("unanswered") <= len(answered) else outcomes
    worst = min(counted, key=lambda one: _WORST.index(one))
    told = [row for row in rows if row.app_version]
    offsets = [row.clock_offset_seconds for row in rows if row.clock_offset_seconds is not None]
    return {
        "outcome": worst,
        "reasons": sorted({code for row in rows if row.outcome == worst for code in row.reasons}),
        "checks": len(rows),
        "verified": outcomes.count("verified"),
        "unanswered": outcomes.count("unanswered"),
        "app_version": told[-1].app_version if told else None,
        "signature": told[-1].signature if told else None,
        "clock_offset_seconds": max(offsets, key=abs) if offsets else None,
        "changed": len({row.executable_sha256 for row in told}) > 1,
        "last_at": rows[-1].checked_at,
    }
