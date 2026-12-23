"""What refusing an optional purpose does to the interview's rules (Q149, ADR-0128)."""

from __future__ import annotations

from typing import Any

import pytest

from hirevion_core.interview_session.briefing import (
    CONSENT_PURPOSES,
    notice_items,
    third_eye_mode,
    watches_third_eye,
)
from hirevion_core.interview_session.choices import (
    GROUP_OF,
    GROUPS,
    declined,
    offered,
    optional_recordings,
    with_choices,
)
from hirevion_core.interviews.templates import BUILT_IN_DEFAULTS
from hirevion_core.recordings.tracks import expected_tracks, is_recorded
from hirevion_core.third_eye.egress import AUDIO, THIRD_EYE, _records

POLICY: dict[str, Any] = {
    "proctoring_level": "standard",
    "third_eye": "optional",
    "recording": {"screen": True, "camera": True, "audio": True, "optional": ["audio", "camera"]},
    "coding": {"enabled": True},
    "accommodations": [],
}


def required(policy: dict[str, Any]) -> dict[str, bool]:
    return {item.purpose: item.required for item in notice_items(policy)}


def test_every_purpose_belongs_to_one_group() -> None:
    assert set(GROUP_OF) == set(CONSENT_PURPOSES)
    assert set(GROUP_OF.values()) == set(GROUPS)
    for item in notice_items(POLICY):
        assert item.group == GROUP_OF[item.purpose] and item.text


def test_only_what_the_team_made_optional_may_be_refused() -> None:
    found = required(POLICY)
    assert {name for name, needed in found.items() if not needed} == {"audio", "video", "third_eye"}
    assert found["screen"] and found["transcript"] and found["ai_evaluation"]


def test_an_interview_from_before_the_setting_lets_the_voice_recording_go() -> None:
    old = {**POLICY, "recording": {"screen": True, "camera": True, "audio": True}}
    assert optional_recordings(old["recording"]) == ("audio",)
    assert not required(old)["audio"] and required(old)["video"]
    # A recording the interview doesn't make isn't asked about at all.
    silent = {**POLICY, "recording": {"screen": True, "camera": True, "audio": False}}
    assert optional_recordings(silent["recording"]) == () and "audio" not in required(silent)


def test_refusing_switches_every_collection_off() -> None:
    policy = with_choices(POLICY, {"audio", "video", "third_eye"})
    assert expected_tracks(policy) == ["screen-1"]  # what the desktop records and uploads
    assert not is_recorded(policy, "camera") and not is_recorded(policy, "mic")
    assert not _records(policy, AUDIO)  # LiveKit's recording of the conversation
    assert not _records(policy, THIRD_EYE)
    assert third_eye_mode(policy) == "off" and not watches_third_eye(policy)
    assert declined(policy) == ("third_eye", "video", "audio")


def test_refusing_the_camera_recording_leaves_the_phone_unrecorded_too() -> None:
    policy = with_choices(POLICY, {"video"})
    assert third_eye_mode(policy) == "optional" and not _records(policy, THIRD_EYE)
    assert is_recorded(policy, "mic") and is_recorded(policy, "screen-1")


def test_a_candidate_may_change_their_mind() -> None:
    once = with_choices(POLICY, {"audio", "third_eye"})
    assert required(offered(once)) == required(POLICY)  # still asked about both
    again = with_choices(once, {"audio"})
    assert third_eye_mode(again) == "optional" and not is_recorded(again, "mic")
    assert with_choices(again, set()) == POLICY


def test_an_adjustment_approved_later_keeps_the_choice() -> None:
    policy = {**with_choices(POLICY, {"third_eye"}), "accommodations": ["extended_time"]}
    assert third_eye_mode(policy) == "off"
    assert with_choices(policy, set())["accommodations"] == ["extended_time"]


@pytest.mark.parametrize("level", ["off", "basic", "standard", "strict"])
def test_the_defaults_let_the_voice_recording_and_the_phone_go(level: str) -> None:
    policy = {**BUILT_IN_DEFAULTS, "proctoring_level": level, "accommodations": []}
    assert {name for name, needed in required(policy).items() if not needed} == {
        "audio",
        "third_eye",
    }
