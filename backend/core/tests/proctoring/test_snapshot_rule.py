"""A picture for every proctoring event (C8-18, owner 2026-12-04: "you have not been capturing
the images when the candidate is looking away from the screen; capture all the proctoring
events"): which picture, and when to ask for one."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from hirevion_core.proctoring.evidence import capture_for, snapshot_wanted

NOW = datetime(2026, 12, 4, 5, 0, tzinfo=UTC)


def wanted(
    event: str = "GAZE_DEVIATION",
    severity: str = "WARNING",
    source: str = "camera",
    *,
    settings: dict[str, Any] | None = None,
    state: dict[str, Any] | None = None,
    now: datetime = NOW,
) -> str | None:
    return snapshot_wanted(
        settings or {}, state or {}, event=event, severity=severity, source=source, now=now
    )


@pytest.mark.parametrize(
    ("source", "capture"),
    [
        ("camera", "camera"),
        ("audio", "camera"),
        ("native", "screen"),
        ("screen", "screen"),
        ("editor", "screen"),
        ("third_eye", None),
        ("interview", None),
    ],
)
def test_the_picture_follows_what_the_event_is_about(source: str, capture: str | None) -> None:
    assert capture_for(source) == capture


def test_a_warning_gets_a_picture_and_information_none() -> None:
    assert wanted() == "camera"
    assert wanted("APPLICATION_FOCUS_CHANGE", source="native") == "screen"
    assert wanted("ADDITIONAL_SPEAKER_DETECTED", source="audio") == "camera"
    assert wanted("PHONE_DETECTED", "CRITICAL") == "camera"
    assert wanted("VM_DETECTED", "INFO", "native") is None
    assert wanted("CANDIDATE_LEFT_VIEW", source="third_eye") is None
    assert wanted("TELEMETRY_GAP", source="interview") is None


def test_the_same_event_waits_30_seconds_but_another_doesnt() -> None:
    state: dict[str, Any] = {"snapshot_last": {"GAZE_DEVIATION": NOW.isoformat()}}
    assert wanted(state=state, now=NOW + timedelta(seconds=29)) is None
    assert wanted(state=state, now=NOW + timedelta(seconds=30)) == "camera"
    assert wanted("FACE_ABSENT", state=state, now=NOW + timedelta(seconds=5)) == "camera"


def test_the_interviews_cap_and_the_policy_are_kept() -> None:
    assert wanted(state={"snapshots": 120}) is None
    assert wanted(state={"snapshots": 119}) == "camera"
    assert wanted(settings={"max": 10}, state={"snapshots": 10}) is None
    assert wanted(settings={"enabled": False}) is None
    assert wanted(settings={"min_severity": "CRITICAL"}) is None
    assert wanted("PHONE_DETECTED", "CRITICAL", settings={"min_severity": "CRITICAL"}) == "camera"
    assert (
        wanted(
            settings={"cooldown_seconds": 0},
            state={"snapshot_last": {"GAZE_DEVIATION": NOW.isoformat()}},
        )
        == "camera"
    )
