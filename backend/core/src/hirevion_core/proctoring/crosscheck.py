"""What the server doesn't take the app's word for (PRD §28, §60; ADR-0115).

The interview app runs on the candidate's computer, so it may have been changed to say that all is
well. The server can't look inside it, but it can compare what the app says with what arrives:

- `app`: the question what the app is (`desktop/app_check.py`), asked again every ten minutes in
  the heartbeat's answer, and what the answers were;
- `story`: things an honest app can't say at the same time. An app that checks the open programs
  sends the list; one that says it has sent 40 events can't have sent 60; a camera never delivers
  the same ten seconds twice; every connected display is recorded.

What the server sees without the app is checked elsewhere: LiveKit's view of the camera and the
microphone (`observed`), recordings that stop arriving (`recordings/continuity.py`), missing
heartbeats and missing event numbers (`service`).

Each finding is raised once an interview, as an event for a person to judge. None ends it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.desktop import app_check
from hirevion_core.models import (
    AppCheck,
    Interview,
    ProctorEvent,
    ProctorSession,
    RecordingSegment,
)

EVERY_BEATS = 6
SETTLED = timedelta(minutes=3)
"""An app needs a while to send its first list, segment and display."""
ALTERED = "CLIENT_INTEGRITY_WARNING"
GAP = "TELEMETRY_GAP"


@dataclass(frozen=True, slots=True)
class Finding:
    event: str
    reason: str
    details: dict[str, Any] = field(default_factory=dict)


def _at(value: Any) -> datetime | None:
    return datetime.fromisoformat(str(value)) if value else None


def _iso(at: datetime) -> str:
    return at.astimezone(UTC).isoformat()


async def app(
    session: AsyncSession,
    redis: Redis,
    interview: Interview,
    state: dict[str, Any],
    *,
    jkt: str | None,
    now: datetime,
) -> tuple[str | None, list[Finding]]:
    """Reads the answers that came since the last heartbeat and asks again when it is time.
    Returns the number to sign, if any, and what the answers mean for the interview."""
    held: dict[str, Any] = dict(state.get("app_check") or {})
    through, asked = _at(held.get("through")), _at(held.get("asked_at"))
    query = select(AppCheck).where(
        AppCheck.interview_id == interview.id, AppCheck.outcome != "unanswered"
    )
    if jkt is not None:
        query = query.where(AppCheck.device_jkt == jkt)
    if through is not None:
        query = query.where(AppCheck.checked_at > through)
    found: list[Finding] = []
    for row in await session.scalars(query.order_by(AppCheck.checked_at, AppCheck.id)):
        found += _answer(held, row)
        held["through"] = _iso(row.checked_at)
        asked = None
    if asked is not None and now - asked > app_check.ANSWER_WITHIN:
        await app_check.unanswered(session, interview, now)
        # An app that never answered is an older one; the report says so. One that stops
        # answering has something to explain.
        if held.get("through") and "app_unanswered" not in _raised(state):
            found.append(Finding(GAP, "app_unanswered", {"asked_at": _iso(asked)}))
        asked = None
        held["last_at"] = _iso(now)
    nonce = None
    last = max(
        (at for at in (_at(held.get("through")), _at(held.get("last_at"))) if at), default=None
    )
    if jkt is not None and asked is None and (last is None or now - last >= app_check.EVERY):
        nonce = await app_check.challenge(redis, interview.id, jkt)
        asked = now
    held["asked_at"] = _iso(asked) if asked else None
    state["app_check"] = held
    return nonce, _once(state, found)


def _answer(held: dict[str, Any], row: AppCheck) -> list[Finding]:
    """What one answer adds: a changed program, or another one than before that we don't know."""
    before = held.get("sha256")
    held["sha256"] = row.executable_sha256
    about = {"app_version": row.app_version, "says": list(row.reasons)}
    if row.outcome == "altered":
        return [Finding(ALTERED, "app_altered", about)]
    if before and before != row.executable_sha256 and row.outcome != "verified":
        return [Finding(ALTERED, "app_replaced", about)]
    return []


@dataclass(frozen=True, slots=True)
class Told:
    """What the app said and what arrived, at one heartbeat."""

    open_for: timedelta
    checks: frozenset[str]
    process_list: bool
    seq_high: int
    """The last event number the app says it has used."""
    seq_before: int
    """The highest number that had already arrived at an earlier heartbeat."""
    displays: int
    screens: int
    """How many different screens are in the recording."""
    camera_repeats: bool
    in_browser: bool = False
    """A page can't list programs and shares one screen, and says so (ADR-0164): neither is
    something it keeps from us."""


def story(told: Told) -> list[Finding]:
    """The findings of one moment (pure)."""
    found: list[Finding] = []
    if told.seq_high < told.seq_before:
        about = {"says": told.seq_high, "arrived": told.seq_before}
        found.append(Finding(GAP, "events_withheld", about))
    if told.camera_repeats:
        found.append(Finding(GAP, "recording_repeats", {"track": "camera"}))
    if told.open_for < SETTLED or told.in_browser:
        return found
    if "processes" in told.checks and not told.process_list:
        found.append(Finding(GAP, "no_process_list"))
    if 0 < told.screens < told.displays:
        about = {"displays": told.displays, "recorded": told.screens}
        found.append(Finding(GAP, "display_not_recorded", about))
    return found


async def compare(
    session: AsyncSession,
    proctor: ProctorSession,
    body: Mapping[str, Any],
    state: dict[str, Any],
    now: datetime,
    *,
    in_browser: bool = False,
) -> list[Finding]:
    """`story` of this heartbeat, for the interview's own rows. Every sixth heartbeat is enough."""
    held: dict[str, Any] = dict(state.get("story") or {})
    before = int(held.get("max_seq", 0))
    held["max_seq"] = proctor.max_seq
    displays = int(body.get("displays") or 1)
    if displays != held.get("displays"):
        # A display has to have been there for a while before it can be missing.
        held["displays"], held["displays_since"] = displays, _iso(now)
    since = _at(held["displays_since"]) or now
    state["story"] = held
    if proctor.heartbeats % EVERY_BEATS:
        return []
    mine = RecordingSegment.interview_id == proctor.interview_id
    screens = await session.scalar(
        select(func.count(func.distinct(RecordingSegment.track))).where(
            mine, RecordingSegment.track.like("screen-%")
        )
    )
    repeats = await session.scalar(
        select(RecordingSegment.sha256)
        .where(mine, RecordingSegment.track == "camera")
        .group_by(RecordingSegment.sha256)
        .having(func.count() > 1)
        .limit(1)
    )
    listed = await session.scalar(
        select(ProctorEvent.id)
        .where(
            ProctorEvent.proctor_session_id == proctor.id,
            ProctorEvent.event == "PROCESS_INVENTORY",
        )
        .limit(1)
    )
    told = Told(
        open_for=now - proctor.opened_at,
        checks=frozenset(proctor.policy.get("checks") or ()),
        process_list=listed is not None,
        seq_high=int(body.get("seq_high") or 0),
        seq_before=before,
        displays=displays if now - since >= SETTLED else 1,
        screens=int(screens or 0),
        camera_repeats=repeats is not None,
        in_browser=in_browser,
    )
    return _once(state, story(told))


def _raised(state: Mapping[str, Any]) -> list[str]:
    return list(state.get("findings") or ())


def _once(state: dict[str, Any], found: list[Finding]) -> list[Finding]:
    """Those not raised before in this interview; they count as raised from here on."""
    raised = _raised(state)
    fresh = []
    for one in found:
        if one.reason not in raised:
            raised.append(one.reason)
            fresh.append(one)
    if fresh:
        state["findings"] = raised
    return fresh
