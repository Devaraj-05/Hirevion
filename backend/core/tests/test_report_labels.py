"""The words reports use for events whose meaning changed."""

from typing import Any

from hirevion_core.models import ProctorEvent
from hirevion_core.reports.labels import EVENT_LABELS, event_name
from hirevion_core.reports.proctoring import explain


def test_a_possible_phone_isnt_called_a_phone() -> None:
    def event(name: str, **details: Any) -> ProctorEvent:
        return ProctorEvent(event=name, details=details)

    assert event_name(event("PHONE_DETECTED", sure=True)) == "Phone seen in the camera"
    assert event_name(event("PHONE_DETECTED")) == "Phone seen in the camera"
    for unsure in ({"sure": False}, {"third_eye": {"sure": False}}):
        assert event_name(event("PHONE_DETECTED", **unsure)) == "Something that may be a phone"
    assert event_name(event("FACE_ABSENT", sure=False)) == "Face not visible"
    assert "not sure it is a phone" in explain(["duration:2000ms", "capped:possible-phone"])


def test_a_failed_eye_check_names_no_single_cause() -> None:
    # It covers a centre not looked at, corners too close, no camera, points that couldn't be
    # read and a skipped check (C8-42): the event's `reason` says which.
    assert EVENT_LABELS["GAZE_CALIBRATION_FAILED"] == "Eye check failed or skipped"
