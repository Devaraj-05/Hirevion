"""What a candidate may refuse without losing the interview (Q149; ADR-0128).

An interview collects data for three purposes: to hold and assess it, to check it is fair, and to
keep recordings for the people who review it. The interview can't be held without some of it; the
rest is the candidate's own choice, and refusing it must really switch it off.

So a refusal changes the interview's own rules (`Interview.policy`), which every reader already
follows: the desktop's recorders, the upload check, LiveKit's Egress, the phone's pairing, the
vision agent and the evidence. The team's own setting is kept in `policy["offered"]`, so the
candidate can change their mind until the interview starts, and `policy["declined"]` names what
they refused.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any, Literal

Group = Literal["hold", "fair", "record"]
GROUPS: tuple[Group, ...] = ("hold", "fair", "record")
GROUP_OF: dict[str, Group] = {
    "microphone": "hold",
    "transcript": "hold",
    "coding_activity": "hold",
    "ai_evaluation": "hold",
    "camera": "fair",
    "system_telemetry": "fair",
    "proctoring_events": "fair",
    "third_eye": "fair",
    "identity_photo": "fair",
    "identity_document": "fair",
    "screen": "record",
    "video": "record",
    "audio": "record",
}
# The recordings a team may let candidates refuse, by the key of `policy["recording"]`.
RECORDED_AS: dict[str, str] = {"screen": "screen", "video": "camera", "audio": "audio"}
Recorded = Literal["screen", "camera", "audio"]
REFUSABLE_RECORDINGS: tuple[Recorded, ...] = ("screen", "camera", "audio")
DEFAULT_OPTIONAL: tuple[Recorded, ...] = ("audio",)
"""The voice recording: the interview is assessed from its transcript, so the recording is a
convenience for whoever checks it. The screen and the camera are what a reviewer checks a
reported event against, so a team makes those optional only by choosing to."""


def optional_recordings(recording: Mapping[str, Any]) -> tuple[str, ...]:
    """The recordings that may be refused; an interview from before the setting has the default."""
    chosen = recording.get("optional")
    if not isinstance(chosen, list | tuple):
        chosen = DEFAULT_OPTIONAL
    return tuple(key for key in REFUSABLE_RECORDINGS if key in chosen and recording.get(key))


def offered(policy: Mapping[str, Any]) -> dict[str, Any]:
    """The interview's rules as the team set them, whatever the candidate refused since."""
    rules = {key: value for key, value in policy.items() if key not in ("offered", "declined")}
    return {**rules, **dict(policy.get("offered") or {})}


def declined(policy: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(str(purpose) for purpose in policy.get("declined") or ())


def with_choices(policy: Mapping[str, Any], refused: Collection[str]) -> dict[str, Any]:
    """The rules once the candidate refused `refused` (optional purposes only: the caller checks
    that). A later answer starts again from what the team set, so agreeing brings it back."""
    rules = offered(policy)
    kept: dict[str, Any] = {}
    changed: dict[str, Any] = {}
    recordings = [key for purpose, key in RECORDED_AS.items() if purpose in refused]
    if recordings:
        kept["recording"] = rules.get("recording") or {}
        changed["recording"] = {**kept["recording"], **dict.fromkeys(recordings, False)}
    if "third_eye" in refused:
        kept["third_eye"] = rules.get("third_eye")
        changed["third_eye"] = "off"
    check = rules.get("identity_check") or {}
    if check and ("identity_photo" in refused or "identity_document" in refused):
        # An ID with no face to compare it with is of no use: without the photo there is no check
        # here, and a person looks at the ID instead (ADR-0162).
        mode = "off" if "identity_photo" in refused else "photo"
        kept["identity_check"] = dict(check)
        changed["identity_check"] = {**check, "mode": mode, "documents": []}
    if not kept:
        return rules
    named = [purpose for purpose in GROUP_OF if purpose in refused]
    return {**rules, **changed, "offered": kept, "declined": named}
