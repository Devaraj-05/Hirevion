"""The words reports use for events whose meaning changed."""

from hirevion_core.reports.labels import EVENT_LABELS


def test_a_failed_eye_check_names_no_single_cause() -> None:
    # It covers a centre not looked at, corners too close, no camera, points that couldn't be
    # read and a skipped check (C8-42): the event's `reason` says which.
    assert EVENT_LABELS["GAZE_CALIBRATION_FAILED"] == "Eye check failed or skipped"
