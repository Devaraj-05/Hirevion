"""The words reports use for events whose meaning changed."""

from typing import Any

from hirevion_core.models import ProctorEvent
from hirevion_core.reports.labels import EVENT_LABELS, app_check_words, event_name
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


def test_a_finding_about_the_app_says_what_was_found() -> None:
    def event(name: str, **details: Any) -> ProctorEvent:
        return ProctorEvent(event=name, details=details)

    gap = event("TELEMETRY_GAP", reason="events_withheld")
    assert event_name(gap) == "The interview app reported events it never sent"
    altered = event("CLIENT_INTEGRITY_WARNING", reason="app_altered")
    assert event_name(altered) == "The interview app isn't the one we released"
    # A gap for another reason keeps its own name.
    assert event_name(event("TELEMETRY_GAP", reason="heartbeat")) == "Monitoring data missing"
    unseen = event("CANDIDATE_LEFT_VIEW", never_seen=True)
    assert event_name(unseen) == "Candidate never seen by the phone camera"


def test_the_app_check_in_one_line() -> None:
    summary: dict[str, Any] = {
        "outcome": "verified",
        "reasons": [],
        "checks": 1,
        "changed": False,
    }
    assert app_check_words(None) == "Not checked"
    assert app_check_words(summary) == "Yes: the version we released (asked 1 time)"
    told = app_check_words(
        {**summary, "outcome": "altered", "reasons": ["debugger"], "checks": 5, "changed": True}
    )
    assert told == (
        "No: its program file differs from the one we released; a debugger was attached to it; "
        "its program file changed between two answers (asked 5 times)"
    )
