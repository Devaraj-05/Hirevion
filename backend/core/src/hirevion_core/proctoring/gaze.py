"""Whether a look away may be held against anybody (C9, ADR-0112, PRD §57).

The desktop reads where the candidate looks from their eye check: five numbers they click before
Start. A check that was skipped, failed, too rough, too old or made with another camera or display
says nothing, and so does any look away judged against it. The desktop then claims nothing; the
server doesn't rely on that. It scores the check again from the readings the device sent, and a
look away without a good, fresh check is acknowledged and not stored: there is no event, warning,
picture or line in the report to misread. What is kept is why gaze wasn't measured and how many
reports were dropped (`proctor_sessions.observed["gaze"]`). A look away the device takes back
later stays in the log and stops counting (`taken_back`).

`quality` is the same formula as the desktop's `src/vision/calibration.ts`; both are held to
`docs/api/contracts/gaze-calibration-cases.json`.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.models import ProctorEvent, ProctorSession
from hirevion_core.proctoring.rules import GAZE

CALIBRATED = "GAZE_CALIBRATED"
FAILED = "GAZE_CALIBRATION_FAILED"
CHECKS = (CALIBRATED, FAILED)
# After one of these the eye check describes another picture or another screen.
MOVES = ("CAMERA_DISCONNECTED", "DEVICE_CHANGE", "EXTERNAL_DISPLAY_CHANGE")

MIN_QUALITY = 0.5
"""The desktop's floor too; how it was chosen is in ADR-0112."""
MIN_SAMPLES = 2
MAX_AGE = timedelta(hours=4)
"""Longer than any interview with extra time and breaks; an eye check from yesterday isn't one."""
CLOCK_SLACK = timedelta(minutes=2)

CORNERS = ("topLeft", "topRight", "bottomRight", "bottomLeft")

# Why gaze wasn't measured, in the words the report uses after "Eye movement was not measured:".
REASONS: dict[str, str] = {
    "accommodation": "the candidate has an agreed accommodation for it",
    "check_off": "this interview's proctoring level doesn't check it",
    "no_check": "there was no eye check before the interview",
    "failed": "the eye check was skipped or could not be read",
    "weak": "the eye check was not precise enough to rely on",
    "stale": "the eye check was too old",
    "changed": "the camera or a display changed after the eye check",
    "moved": "the candidate sat differently from how they did at the eye check",
}


class EventLike(Protocol):
    """What this module reads of a stored event."""

    @property
    def event(self) -> str: ...
    @property
    def started_at(self) -> datetime: ...
    @property
    def origin(self) -> str: ...
    @property
    def details(self) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class Measured:
    """Whether a look away at some moment could be measured, and how good the eye check was."""

    ok: bool
    reason: str | None = None
    """A key of `REASONS` when it couldn't."""
    quality: float | None = None


@dataclass(frozen=True, slots=True)
class _Point:
    across: float
    down: float
    samples: int
    spread: float


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _point(value: Any) -> _Point | None:
    """One point of the eye check as the device sent it; None when it isn't complete. A device
    that doesn't say how many readings a point is from, or how still they were (an older app), is
    not taken at its word."""
    if not isinstance(value, Mapping):
        return None
    yaw, pitch, eye_x, eye_y, samples, spread = (
        _number(value.get(key)) for key in ("yaw", "pitch", "eyeX", "eyeY", "samples", "spread")
    )
    if yaw is None or pitch is None or eye_x is None or eye_y is None:
        return None
    if samples is None or spread is None or spread < 0:
        return None
    # Head turn and eye look on one scale, as the desktop's `across` and `downwards`.
    return _Point(yaw / 0.12 + eye_x / 0.4, pitch / 0.1 + eye_y / 0.4, int(samples), spread)


def _clamp(value: float) -> float:
    return min(1.0, max(0.0, value))


def quality(details: Mapping[str, Any]) -> float | None:
    """How well an eye check describes the candidate's screen, 0 to 1, from its event's details:
    the worst of the corners' distance, their agreement, the centre's place and how still the eyes
    held. None when its readings are missing or incomplete."""
    corners = details.get("corners")
    centre = _point(details.get("centre"))
    if not isinstance(corners, Mapping) or centre is None:
        return None
    points = [_point(corners.get(name)) for name in CORNERS]
    if any(point is None for point in points):
        return None
    top_left, top_right, bottom_right, bottom_left = (p for p in points if p is not None)
    left = (top_left.across + bottom_left.across) / 2
    right = (top_right.across + bottom_right.across) / 2
    top = (top_left.down + top_right.down) / 2
    bottom = (bottom_left.down + bottom_right.down) / 2
    width, height = abs(left - right), abs(bottom - top)
    smallest = min(width, height)
    everything = (top_left, top_right, bottom_right, bottom_left, centre)
    if smallest <= 0 or min(point.samples for point in everything) < MIN_SAMPLES:
        return 0.0
    apart = max(
        abs(top_left.across - bottom_left.across) / width,
        abs(top_right.across - bottom_right.across) / width,
        abs(top_left.down - top_right.down) / height,
        abs(bottom_left.down - bottom_right.down) / height,
    )
    off = max(
        abs((centre.across - right) / (left - right) - 0.5),
        abs((centre.down - top) / (bottom - top) - 0.5),
    )
    shake = max(point.spread for point in everything) / smallest
    worst = min(
        _clamp((smallest - 0.4) / 0.8),
        _clamp(1 - apart / 0.8),
        _clamp(1 - off / 0.5),
        _clamp(1 - shake / 0.3),
    )
    return round(worst, 3)


def _taken_at(check: EventLike) -> datetime | None:
    raw = check.details.get("taken_at")
    if not isinstance(raw, str):
        return None
    try:
        taken = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return taken if taken.tzinfo else taken.replace(tzinfo=UTC)


def _moved(event: EventLike) -> bool:
    """Whether the event means the camera or the screen is no longer the one of the check. What
    the server alone saw of a camera is a lost connection, not a moved camera."""
    if event.event == "CAMERA_DISCONNECTED":
        return event.origin == "client" or bool(event.details.get("client_reported"))
    if event.event == "DEVICE_CHANGE":
        return str(event.details.get("kind") or "camera").lower() != "microphone"
    return event.event == "EXTERNAL_DISPLAY_CHANGE"


def measured_at(policy: Mapping[str, Any], events: Iterable[EventLike], at: datetime) -> Measured:
    """Whether a look away that began `at` could be measured. `events` are the session's eye
    checks and device changes, in the order they were stored."""
    if "relaxed_gaze" in (policy.get("accommodations") or []):
        return Measured(False, "accommodation")
    if "gaze" not in (policy.get("checks") or []):
        return Measured(False, "check_off")
    known = list(events)
    check = next((event for event in reversed(known) if event.event in CHECKS), None)
    if check is None:
        return Measured(False, "no_check")
    if check.event == FAILED:
        return Measured(False, "failed")
    score = quality(check.details)
    if score is None or score < MIN_QUALITY:
        return Measured(False, "weak", score)
    taken = _taken_at(check)
    if taken is None or not (at - MAX_AGE <= taken <= at + CLOCK_SLACK):
        return Measured(False, "stale", score)
    if any(_moved(event) and taken < event.started_at <= at for event in known):
        return Measured(False, "changed", score)
    return Measured(True, None, score)


async def measured(session: AsyncSession, proctor: ProctorSession, at: datetime) -> Measured:
    """`measured_at` for a stored session: its checks and changes are read as they are now,
    including what this batch added."""
    rows: Sequence[ProctorEvent] = (
        await session.scalars(
            select(ProctorEvent)
            .where(
                ProctorEvent.proctor_session_id == proctor.id,
                ProctorEvent.event.in_((*CHECKS, *MOVES)),
            )
            .order_by(ProctorEvent.received_at, ProctorEvent.seq, ProctorEvent.id)
        )
    ).all()
    return measured_at(proctor.policy, rows, at)


def taken_back(details: Mapping[str, Any]) -> bool:
    """Whether the device withdraws a look away it had reported: the candidate never came back to
    where the eye check says their screen is, so they had moved (the desktop's `look-aways.ts`)."""
    return details.get("unmeasured") is True


def note_dropped(proctor: ProctorSession, result: Measured, *, phase: str | None) -> None:
    """Remembers that a report of looking away was dropped, and why. An episode's later phases
    are the same report."""
    state = dict(proctor.observed or {})
    dropped = int((state.get("gaze") or {}).get("dropped", 0))
    if phase in (None, "started"):
        dropped += 1
    state["gaze"] = {"dropped": dropped, "reason": result.reason}
    proctor.observed = state


def counts() -> ColumnElement[bool]:
    """For a query of events: every event but a look away stored before C9, when nothing checked
    whether it could be measured. Since then the server notes the eye check's quality on each."""
    return or_(
        ProctorEvent.event != GAZE,
        ProctorEvent.details[("server", "gaze_quality")].astext.is_not(None),
    )


def not_measured(proctor: ProctorSession | None, events: Sequence[EventLike]) -> str | None:
    """What the report says when this interview's eye movement wasn't measured, or not all of it;
    None when it was. `events` are the ones that count (`counts`), so a look away among them was
    measured."""
    if proctor is None:
        return f"Eye movement was not measured: {REASONS['check_off']}."
    moved = ((proctor.observed or {}).get("gaze") or {}).get("reason") == "moved"
    at = max((event.started_at for event in events), default=proctor.opened_at)
    result = measured_at(proctor.policy or {}, events, at)
    if not result.ok and not any(event.event == GAZE for event in events):
        return f"Eye movement was not measured: {REASONS[result.reason or 'no_check']}."
    if moved:
        return f"Eye movement was not measured all the time: {REASONS['moved']}."
    return None
