"""What an honest app can't say at the same time (C9, ADR-0115). No database."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from hirevion_core.proctoring.crosscheck import SETTLED, Told, story

HONEST = Told(
    open_for=timedelta(minutes=20),
    checks=frozenset({"face", "processes", "focus"}),
    process_list=True,
    seq_high=60,
    seq_before=60,
    displays=1,
    screens=1,
    camera_repeats=False,
)


def reasons(told: Told) -> list[str]:
    return [finding.reason for finding in story(told)]


def test_an_honest_app_raises_nothing() -> None:
    assert reasons(HONEST) == []
    # More events than had arrived at the last heartbeat: they are on their way.
    assert reasons(replace(HONEST, seq_high=75)) == []


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"process_list": False}, "no_process_list"),
        ({"seq_high": 40}, "events_withheld"),
        ({"camera_repeats": True}, "recording_repeats"),
        ({"displays": 2}, "display_not_recorded"),
    ],
)
def test_each_contradiction_is_named(changes: dict[str, object], reason: str) -> None:
    assert reasons(replace(HONEST, **changes)) == [reason]  # type: ignore[arg-type]


def test_an_app_gets_time_to_send_its_first_list_and_screens() -> None:
    young = replace(
        HONEST,
        open_for=SETTLED - timedelta(seconds=1),
        process_list=False,
        displays=2,
    )
    assert reasons(young) == []
    # What can't be true at any moment doesn't wait.
    assert reasons(replace(young, seq_high=1)) == ["events_withheld"]


def test_what_the_interview_doesnt_check_or_record_is_not_missing() -> None:
    assert reasons(replace(HONEST, checks=frozenset({"face"}), process_list=False)) == []
    # No screen at all is the recording monitor's to report (`recordings/continuity.py`).
    assert reasons(replace(HONEST, screens=0, displays=2)) == []
