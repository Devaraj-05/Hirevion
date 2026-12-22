"""A picture for every proctoring event (C8-18, owner 2026-12-04: "you have not been capturing
the images when the candidate is looking away from the screen; capture all the proctoring
events"), and three for a look-away (C8-20: "capture the full screen and the main camera and also
the third eye at the same time"): which pictures, and when to ask for them."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from hirevion_core.proctoring.evidence import captures_for, snapshot_wanted

NOW = datetime(2026, 12, 4, 5, 0, tzinfo=UTC)


def wanted(
    event: str = "FACE_ABSENT",
    severity: str = "WARNING",
    source: str = "camera",
    *,
    settings: dict[str, Any] | None = None,
    state: dict[str, Any] | None = None,
    now: datetime = NOW,
    third_eye: bool = True,
    to_judge: bool = False,
) -> tuple[str, ...]:
    return snapshot_wanted(
        settings or {},
        state or {},
        event=event,
        severity=severity,
        source=source,
        now=now,
        third_eye=third_eye,
        to_judge=to_judge,
    )


@pytest.mark.parametrize(
    ("event", "source", "captures"),
    [
        ("FACE_ABSENT", "camera", ("camera",)),
        ("ADDITIONAL_SPEAKER_DETECTED", "audio", ("camera",)),
        ("APPLICATION_FOCUS_CHANGE", "native", ("screen",)),
        ("SCREEN_CAPTURE_STOPPED", "screen", ("screen",)),
        ("EDITOR_FOCUS_CHANGE", "editor", ("screen",)),
        ("CANDIDATE_LEFT_VIEW", "third_eye", ()),
        ("TELEMETRY_GAP", "interview", ()),
        # A look-away: the screen, the webcam and the phone at the same moment.
        ("GAZE_DEVIATION", "camera", ("screen", "camera", "third_eye")),
    ],
)
def test_the_pictures_follow_what_the_event_is_about(
    event: str, source: str, captures: tuple[str, ...]
) -> None:
    assert captures_for(event, source) == captures


def test_a_possible_phone_gets_its_picture_though_it_warns_nobody() -> None:
    assert wanted("PHONE_DETECTED", "INFO") == ()
    assert wanted("PHONE_DETECTED", "INFO", to_judge=True) == ("camera",)
    assert wanted("PHONE_DETECTED", "INFO", settings={"enabled": False}, to_judge=True) == ()
    assert wanted("PHONE_DETECTED", "INFO", state={"snapshots": 120}, to_judge=True) == ()


def test_a_warning_gets_its_pictures_and_information_none() -> None:
    assert wanted() == ("camera",)
    assert wanted("APPLICATION_FOCUS_CHANGE", source="native") == ("screen",)
    assert wanted("GAZE_DEVIATION") == ("screen", "camera", "third_eye")
    assert wanted("PHONE_DETECTED", "CRITICAL") == ("camera",)
    assert wanted("VM_DETECTED", "INFO", "native") == ()
    assert wanted("TELEMETRY_GAP", source="interview") == ()


def test_the_phone_is_asked_only_when_the_interview_uses_one() -> None:
    assert wanted("GAZE_DEVIATION", third_eye=False) == ("screen", "camera")


def test_the_same_event_waits_30_seconds_but_another_doesnt() -> None:
    state: dict[str, Any] = {"snapshot_last": {"FACE_ABSENT": NOW.isoformat()}}
    assert wanted(state=state, now=NOW + timedelta(seconds=29)) == ()
    assert wanted(state=state, now=NOW + timedelta(seconds=30)) == ("camera",)
    assert wanted("MULTIPLE_FACES", state=state, now=NOW + timedelta(seconds=5)) == ("camera",)


def test_the_interviews_cap_counts_each_picture() -> None:
    assert wanted(state={"snapshots": 120}) == ()
    assert wanted(state={"snapshots": 119}) == ("camera",)
    # Two left: the look-away keeps the first two of its three.
    assert wanted("GAZE_DEVIATION", state={"snapshots": 118}) == ("screen", "camera")
    assert wanted(settings={"max": 10}, state={"snapshots": 10}) == ()


def test_the_policy_is_kept() -> None:
    assert wanted(settings={"enabled": False}) == ()
    assert wanted(settings={"min_severity": "CRITICAL"}) == ()
    assert wanted("PHONE_DETECTED", "CRITICAL", settings={"min_severity": "CRITICAL"}) == (
        "camera",
    )
    last = {"snapshot_last": {"FACE_ABSENT": NOW.isoformat()}}
    assert wanted(settings={"cooldown_seconds": 0}, state=last) == ("camera",)
