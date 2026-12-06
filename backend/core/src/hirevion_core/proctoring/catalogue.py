"""What the proctoring engine knows about events (PRD §55, §60 to §63, master plan §6.12): their
names, where they come from, which policy check switches them on, and how to clean the free-form
`details` a device sends. The desktop's `docs/api/contracts/proctoring.md` lists the same names."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

SEVERITIES = ("INFO", "WARNING", "CRITICAL")
RANK = {name: index for index, name in enumerate(SEVERITIES)}
SOURCES = ("camera", "third_eye", "screen", "native", "editor", "audio", "interview")
PHASES = ("started", "escalated", "ended")
PHASE_RANK = {name: index for index, name in enumerate(PHASES)}
REVIEW_OUTCOMES = ("confirmed", "false_positive", "not_relevant")
REVIEW_STATUSES = ("pending", *REVIEW_OUTCOMES)
# §67's seven kinds of evidence.
EVIDENCE_KINDS = (
    "screenshot",
    "video_segment",
    "camera_segment",
    "third_eye_segment",
    "screen_segment",
    "transcript_segment",
    "process_metadata",
)
# The checks a proctoring level can switch on (templates.PROCTORING_PRESETS).
CHECKS = ("face", "focus", "gaze", "phone", "processes", "displays", "audio", "third_eye")


@dataclass(frozen=True, slots=True)
class EventKind:
    name: str
    source: str
    """Where it usually comes from; a device may report another source."""
    check: str | None = None
    """The policy check that switches it on; None for what always runs because it protects the
    interview itself (devices, the environment, the session's own lifecycle)."""
    client: bool = True
    """False for events only the server raises."""


def _kinds(*items: EventKind) -> dict[str, EventKind]:
    return {item.name: item for item in items}


EVENTS: dict[str, EventKind] = _kinds(
    # Camera.
    EventKind("FACE_ABSENT", "camera", "face"),
    EventKind("MULTIPLE_FACES", "camera", "face"),
    EventKind("FACE_TOO_FAR", "camera", "face"),
    EventKind("FACE_TOO_CLOSE", "camera", "face"),
    EventKind("GAZE_DEVIATION", "camera", "gaze"),
    EventKind("CAMERA_OBSTRUCTED", "camera", "face"),
    EventKind("PHONE_DETECTED", "camera", "phone"),
    EventKind("UNEXPECTED_PERSON_DETECTED", "camera", "face"),
    # The eye check before Start (C8-16, owner 2026-12-02): whatever the level checks, since it
    # sets how the interview judges where the candidate looks.
    EventKind("GAZE_CALIBRATED", "camera"),
    EventKind("GAZE_CALIBRATION_FAILED", "camera"),
    # Devices.
    EventKind("CAMERA_DISCONNECTED", "camera"),
    EventKind("MIC_DISCONNECTED", "audio"),
    EventKind("SCREEN_CAPTURE_STOPPED", "screen"),
    EventKind("DEVICE_CHANGE", "native"),
    # Focus and processes.
    EventKind("APPLICATION_FOCUS_CHANGE", "native", "focus"),
    EventKind("WINDOW_MINIMIZED", "native", "focus"),
    EventKind("UNEXPECTED_WINDOW", "native", "focus"),
    EventKind("BLOCKED_PROCESS_DETECTED", "native", "processes"),
    # Every process running when the interview starts (owner, 2026-11-21; ADR-0046).
    EventKind("PROCESS_INVENTORY", "native", "processes"),
    # Each app with a window that opens or closes during the interview (owner, 2026-12-06;
    # C8-27): the recruiter's list of background apps.
    EventKind("APPLICATION_OPENED", "native", "processes"),
    EventKind("APPLICATION_CLOSED", "native", "processes"),
    EventKind("EXTERNAL_DISPLAY_CHANGE", "native", "displays"),
    # The environment.
    EventKind("CAPTURE_EXCLUDED_WINDOW", "native"),
    EventKind("REMOTE_SESSION_DETECTED", "native"),
    EventKind("VIRTUAL_DEVICE_DETECTED", "native"),
    EventKind("VM_DETECTED", "native"),
    EventKind("CLIENT_INTEGRITY_WARNING", "native"),
    # Audio.
    EventKind("ADDITIONAL_SPEAKER_DETECTED", "audio", "audio"),
    # Lifecycle.
    EventKind("CAMERA_RECONNECTED", "camera"),
    EventKind("MIC_RECONNECTED", "audio"),
    EventKind("SESSION_INTERRUPTED", "interview"),
    EventKind("SESSION_RESUMED", "interview"),
    # The coding editor.
    EventKind("EDITOR_PASTE", "editor"),
    EventKind("EDITOR_FOCUS_CHANGE", "editor"),
    # Only the server raises these (from LiveKit, heartbeats and upload continuity).
    EventKind("THIRD_EYE_DISCONNECTED", "third_eye", client=False),
    EventKind("THIRD_EYE_RECONNECTED", "third_eye", client=False),
    # What the vision agent sees on the third eye besides a person and a phone (PRD §53, C7-2).
    EventKind("SECONDARY_SCREEN_DETECTED", "third_eye", "displays", client=False),
    EventKind("CANDIDATE_LEFT_VIEW", "third_eye", "face", client=False),
    EventKind("HANDS_OUT_OF_VIEW", "third_eye", "third_eye", client=False),
    EventKind("UNUSUAL_MOVEMENT", "third_eye", "third_eye", client=False),
    # The phone moved or turned away defeats the third eye itself: checked whenever it is on.
    EventKind("THIRD_EYE_VIEW_CHANGED", "third_eye", client=False),
    EventKind("TELEMETRY_GAP", "interview", client=False),
)
CLIENT_EVENTS = frozenset(name for name, kind in EVENTS.items() if kind.client)
# What the interview's apps were: kept for the apps list, never a finding, so no count of
# detections includes them.
RECORDS = frozenset({"PROCESS_INVENTORY", "APPLICATION_OPENED", "APPLICATION_CLOSED"})

# Keys that could carry what a key typed or what was copied: never stored (PRD §60 forbids key
# logging). The desktop never sends them; this keeps a faulty or hostile client from filling the
# report with them.
FORBIDDEN_KEYS = frozenset(
    {
        "key",
        "keys",
        "keycode",
        "keycodes",
        "key_codes",
        "keystroke",
        "keystrokes",
        "typed",
        "typed_text",
        "text",
        "input",
        "clipboard",
        "content",
        "pasted",
        "pasted_text",
    }
)
MAX_STRING = 300
MAX_DEPTH = 4
MAX_ITEMS = 40
MAX_DETAILS_BYTES = 8192


def _clean(value: Any, depth: int) -> Any:
    if isinstance(value, str):
        return value[:MAX_STRING]
    if isinstance(value, bool) or value is None or isinstance(value, int | float):
        return value
    if depth >= MAX_DEPTH:
        return None
    if isinstance(value, Mapping):
        return {
            str(key)[:60]: _clean(item, depth + 1)
            for key, item in list(value.items())[:MAX_ITEMS]
            if str(key).lower() not in FORBIDDEN_KEYS
        }
    if isinstance(value, list | tuple):
        return [_clean(item, depth + 1) for item in value[:MAX_ITEMS]]
    return None


# A PROCESS_INVENTORY's list leaves its details (bounded to MAX_ITEMS) for the event's
# `process_metadata` evidence, kept whole: each process with these fields only.
INVENTORY_FIELDS = ("name", "path", "publisher", "window_titles")
MAX_INVENTORY = 2000
MAX_WINDOW_TITLES = 5


def split_inventory(raw: Mapping[str, Any] | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A PROCESS_INVENTORY's details without its process list, plus the names of the processes
    with a window (`windows`), and the list: each process with INVENTORY_FIELDS only, strings
    bounded, forbidden keys never kept."""
    details = dict(raw or {})
    listed = details.pop("processes", None)
    processes: list[dict[str, Any]] = []
    for entry in listed if isinstance(listed, list) else []:
        if not isinstance(entry, Mapping) or not isinstance(entry.get("name"), str):
            continue
        kept: dict[str, Any] = {}
        for field in INVENTORY_FIELDS:
            value = entry.get(field)
            if field == "window_titles":
                titles = value if isinstance(value, list) else []
                kept[field] = [str(t)[:MAX_STRING] for t in titles[:MAX_WINDOW_TITLES]]
            elif isinstance(value, str):
                kept[field] = value[:MAX_STRING]
        processes.append(kept)
        if len(processes) == MAX_INVENTORY:
            break
    details["windows"] = [p["name"] for p in processes if p.get("window_titles")]
    return details, processes


def clean_details(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """The device's details without forbidden keys, bounded in depth, length and size."""
    cleaned = _clean(dict(raw or {}), 0)
    if not isinstance(cleaned, dict):
        return {}
    while len(json.dumps(cleaned, ensure_ascii=False)) > MAX_DETAILS_BYTES and cleaned:
        biggest = max(cleaned, key=lambda key: len(json.dumps(cleaned[key], ensure_ascii=False)))
        del cleaned[biggest]
        cleaned["truncated"] = True
    return cleaned


def check_enabled(event: str, checks: list[str] | tuple[str, ...]) -> bool:
    """Whether the policy's checks cover the event (always-on events are covered)."""
    kind = EVENTS.get(event)
    return kind is None or kind.check is None or kind.check in checks
