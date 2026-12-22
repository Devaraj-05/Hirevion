"""When a look away may count (C9, ADR-0112): only against a good, fresh eye check made with the
same camera and screen, and never when the session agreed not to measure gaze. No database."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest

from hirevion_core.proctoring import gaze
from hirevion_core.proctoring.policy import base_policy

CONTRACT = Path(__file__).parents[4] / "docs/api/contracts/gaze-calibration-cases.json"
CASES: list[dict[str, Any]] = json.loads(CONTRACT.read_text(encoding="utf-8"))["cases"]
T0 = datetime(2026, 12, 22, 5, 0, tzinfo=UTC)
POLICY = base_policy("standard")


@dataclass
class Event:
    event: str
    started_at: datetime = T0
    origin: str = "client"
    details: dict[str, Any] = field(default_factory=dict)


def readings(name: str = "a steady look at every point") -> dict[str, Any]:
    case = next(case for case in CASES if case["name"] == name)
    return {"corners": case["corners"], "centre": case["centre"]}


def check(taken_at: datetime | str | None = T0 - timedelta(minutes=5), **details: Any) -> Event:
    taken = taken_at.isoformat() if isinstance(taken_at, datetime) else taken_at
    return Event("GAZE_CALIBRATED", details={**readings(), "taken_at": taken, **details})


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_server_scores_an_eye_check_like_the_desktop(case: dict[str, Any]) -> None:
    details = {"corners": case["corners"], "centre": case["centre"], "taken_at": T0.isoformat()}
    score = gaze.quality(details)
    complete = "samples" in case["centre"]
    # Readings that don't say how still the eyes were aren't taken at their word.
    assert score == (pytest.approx(case["quality"], abs=0.0011) if complete else None)
    result = gaze.measured_at(POLICY, [Event("GAZE_CALIBRATED", details=details)], T0)
    # The device's own "passed" isn't enough, and it isn't needed for a "no".
    assert result.ok is case["measured"]


def test_a_look_away_counts_against_a_good_fresh_eye_check() -> None:
    result = gaze.measured_at(POLICY, [check()], T0 + timedelta(minutes=40))
    assert result.ok and result.reason is None and result.quality == pytest.approx(0.917)


@pytest.mark.parametrize(
    ("events", "reason"),
    [
        ([], "no_check"),
        ([Event("GAZE_CALIBRATION_FAILED", details={"reason": "skipped"})], "failed"),
        # The latest check decides.
        ([check(), Event("GAZE_CALIBRATION_FAILED")], "failed"),
        ([check(corners=None)], "weak"),
        ([check(centre={"yaw": "0", "pitch": 0.5, "eyeX": 0, "eyeY": 0})], "weak"),
        ([check(**readings("eyes that didn't hold still at one point"))], "weak"),
        ([check(None)], "stale"),
        ([check(taken_at="yesterday")], "stale"),
        ([check(T0 - timedelta(hours=20))], "stale"),
        ([check(T0 + timedelta(hours=1))], "stale"),
        ([check(), Event("EXTERNAL_DISPLAY_CHANGE", T0 - timedelta(minutes=1))], "changed"),
        ([check(), Event("CAMERA_DISCONNECTED", T0 - timedelta(minutes=1))], "changed"),
        ([check(), Event("DEVICE_CHANGE", T0 - timedelta(minutes=1))], "changed"),
    ],
)
def test_a_missing_weak_or_stale_eye_check_measures_nothing(
    events: list[Event], reason: str
) -> None:
    result = gaze.measured_at(POLICY, events, T0)
    assert not result.ok and result.reason == reason
    assert gaze.REASONS[reason]


@pytest.mark.parametrize(
    "event",
    [
        # Before the check, or after the look away: the check still describes the scene.
        Event("EXTERNAL_DISPLAY_CHANGE", T0 - timedelta(minutes=30)),
        Event("EXTERNAL_DISPLAY_CHANGE", T0 + timedelta(minutes=1)),
        # A lost connection, not a moved camera; another microphone.
        Event("CAMERA_DISCONNECTED", T0 - timedelta(minutes=1), origin="server"),
        Event("DEVICE_CHANGE", T0 - timedelta(minutes=1), details={"kind": "microphone"}),
    ],
)
def test_what_does_not_move_the_camera_or_the_screen_changes_nothing(event: Event) -> None:
    assert gaze.measured_at(POLICY, [check(), event], T0).ok


def test_an_accommodation_or_an_unchecked_level_measures_nothing() -> None:
    relaxed = base_policy("standard", accommodations=["relaxed_gaze"])
    assert gaze.measured_at(relaxed, [check()], T0).reason == "accommodation"
    assert gaze.measured_at(base_policy("basic"), [check()], T0).reason == "check_off"


@dataclass
class Session:
    policy: dict[str, Any] = field(default_factory=lambda: dict(POLICY))
    observed: dict[str, Any] = field(default_factory=dict)
    opened_at: datetime = T0


def said(session: Session | None, *events: Event) -> str | None:
    return gaze.not_measured(cast(Any, session), list(events))


def test_the_report_says_when_eye_movement_was_not_measured() -> None:
    assert said(Session(), check()) is None
    assert said(None) == (
        "Eye movement was not measured: this interview's proctoring level doesn't check it."
    )
    assert said(Session(), check(corners=None)) == (
        "Eye movement was not measured: the eye check was not precise enough to rely on."
    )
    moved = Session(observed={"gaze": {"dropped": 1, "reason": "moved"}})
    expected = (
        "Eye movement was not measured all the time: the candidate sat differently from how they "
        "did at the eye check."
    )
    assert said(moved, check()) == expected
    assert said(moved, check(), Event("GAZE_DEVIATION")) == expected
