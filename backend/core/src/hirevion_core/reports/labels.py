"""Words for what reports show: proctoring events in plain English and which of PRD §68's
sections each belongs to. Every event the catalogue knows is here (a test keeps them in step), so
a new event can't silently vanish from the proctoring report."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from hirevion_core.models import ProctorEvent
from hirevion_core.proctoring.rules import PHONE, phone_sure

EVENT_LABELS: dict[str, str] = {
    "FACE_ABSENT": "Face not visible",
    "MULTIPLE_FACES": "More than one face in view",
    "FACE_TOO_FAR": "Face too far from the camera",
    "FACE_TOO_CLOSE": "Face too close to the camera",
    "GAZE_DEVIATION": "Looked away from the screen",
    "GAZE_CALIBRATED": "Eye check passed before the interview",
    "GAZE_CALIBRATION_FAILED": "Eye check failed or skipped",
    "CAMERA_OBSTRUCTED": "Camera covered or obstructed",
    "PHONE_DETECTED": "Phone seen in the camera",
    "UNEXPECTED_PERSON_DETECTED": "Another person in view",
    "CAMERA_DISCONNECTED": "Camera disconnected",
    "MIC_DISCONNECTED": "Microphone disconnected",
    "SCREEN_CAPTURE_STOPPED": "Screen capture stopped",
    "DEVICE_CHANGE": "Camera or microphone changed",
    "APPLICATION_FOCUS_CHANGE": "Switched to another application",
    "WINDOW_MINIMIZED": "Interview window minimised",
    "UNEXPECTED_WINDOW": "Another window appeared on top",
    "BLOCKED_PROCESS_DETECTED": "Blocked application running",
    "EXTERNAL_DISPLAY_CHANGE": "Display connected or disconnected",
    "CAPTURE_EXCLUDED_WINDOW": "A window hidden from screen capture",
    "REMOTE_SESSION_DETECTED": "Remote session detected",
    "VIRTUAL_DEVICE_DETECTED": "Virtual camera or microphone",
    "VM_DETECTED": "Virtual machine detected",
    "CLIENT_INTEGRITY_WARNING": "Interview app integrity warning",
    "ADDITIONAL_SPEAKER_DETECTED": "Another voice heard",
    "CAMERA_RECONNECTED": "Camera reconnected",
    "MIC_RECONNECTED": "Microphone reconnected",
    "SESSION_INTERRUPTED": "Session interrupted",
    "SESSION_RESUMED": "Session resumed",
    "EDITOR_PASTE": "Pasted into the code editor",
    "EDITOR_FOCUS_CHANGE": "Left the code editor",
    "PROCESS_INVENTORY": "Apps running when monitoring started",
    "APPLICATION_OPENED": "App opened",
    "APPLICATION_CLOSED": "App closed",
    "THIRD_EYE_DISCONNECTED": "Third-eye camera disconnected",
    "THIRD_EYE_RECONNECTED": "Third-eye camera reconnected",
    "TELEMETRY_GAP": "Monitoring data missing",
    "SECONDARY_SCREEN_DETECTED": "Another screen in the side camera's view",
    "CANDIDATE_LEFT_VIEW": "Candidate out of the side camera's view",
    "HANDS_OUT_OF_VIEW": "Hands out of the side camera's view",
    "UNUSUAL_MOVEMENT": "Unusual movement in the side camera's view",
    "THIRD_EYE_VIEW_CHANGED": "Side camera moved or turned away",
}

# PRD §68's sections an event belongs to; every event is in exactly one.
EVENT_SECTIONS: dict[str, tuple[str, ...]] = {
    "camera_status": ("CAMERA_DISCONNECTED", "CAMERA_RECONNECTED"),
    "microphone_status": ("MIC_DISCONNECTED", "MIC_RECONNECTED", "ADDITIONAL_SPEAKER_DETECTED"),
    "screen_status": ("SCREEN_CAPTURE_STOPPED", "EXTERNAL_DISPLAY_CHANGE"),
    "third_eye_status": (
        "THIRD_EYE_DISCONNECTED",
        "THIRD_EYE_RECONNECTED",
        "THIRD_EYE_VIEW_CHANGED",
        "HANDS_OUT_OF_VIEW",
        "UNUSUAL_MOVEMENT",
    ),
    "application_events": (
        "APPLICATION_FOCUS_CHANGE",
        "WINDOW_MINIMIZED",
        "UNEXPECTED_WINDOW",
        "EDITOR_FOCUS_CHANGE",
        "EDITOR_PASTE",
    ),
    "process_events": (
        "BLOCKED_PROCESS_DETECTED",
        "PROCESS_INVENTORY",
        "APPLICATION_OPENED",
        "APPLICATION_CLOSED",
        "REMOTE_SESSION_DETECTED",
        "VM_DETECTED",
        "VIRTUAL_DEVICE_DETECTED",
        "CAPTURE_EXCLUDED_WINDOW",
        "CLIENT_INTEGRITY_WARNING",
        "DEVICE_CHANGE",
    ),
    "face_events": (
        "FACE_ABSENT",
        "MULTIPLE_FACES",
        "FACE_TOO_FAR",
        "FACE_TOO_CLOSE",
        "CAMERA_OBSTRUCTED",
        "UNEXPECTED_PERSON_DETECTED",
        "CANDIDATE_LEFT_VIEW",
    ),
    "gaze_events": ("GAZE_DEVIATION", "GAZE_CALIBRATED", "GAZE_CALIBRATION_FAILED"),
    "object_events": ("PHONE_DETECTED", "SECONDARY_SCREEN_DETECTED"),
    "session_summary": ("SESSION_INTERRUPTED", "SESSION_RESUMED", "TELEMETRY_GAP"),
}
SECTION_OF_EVENT = {
    event: section for section, events in EVENT_SECTIONS.items() for event in events
}

REVIEW_LABELS = {
    "pending": "Not yet reviewed",
    "confirmed": "Confirmed by a reviewer",
    "false_positive": "Marked a false positive",
    "not_relevant": "Marked not relevant",
}
SEVERITY_LABELS = {"INFO": "Information", "WARNING": "Warning", "CRITICAL": "Critical"}
SOURCE_LABELS = {
    "camera": "Camera",
    "third_eye": "Third-eye camera",
    "screen": "Screen",
    "native": "Interview app",
    "editor": "Code editor",
    "audio": "Microphone",
    "interview": "Interview",
}
STATUS_LABELS = {
    "scheduled": "Scheduled",
    "invited": "Invited",
    "in_progress": "In progress",
    "interrupted": "Interrupted",
    "completed": "Completed",
    "evaluating": "Being evaluated",
    "evaluated": "Evaluated",
    "expired": "Expired",
    "cancelled": "Cancelled",
    "abandoned": "Abandoned",
}
HIRING_LABELS = {
    "under_review": "Under review",
    "shortlisted": "Shortlisted",
    "interview_invited": "Interview invited",
    "interview_started": "Interview started",
    "interview_completed": "Interview completed",
    "additional_review": "Additional review",
    "selected": "Selected",
    "rejected": "Rejected",
    "on_hold": "On hold",
}
RECOMMENDATION_LABELS = {
    "strong_hire": "Strong yes",
    "hire": "Yes",
    "hold": "Undecided",
    "no_hire": "No",
    "strong_no_hire": "Strong no",
}
DIMENSION_LABELS = {
    "relevance": "Relevance",
    "correctness": "Correctness",
    "completeness": "Completeness",
    "technical_depth": "Technical depth",
    "reasoning": "Reasoning",
    "clarity": "Clarity",
    "communication": "Communication",
    "evidence": "Evidence",
}


def event_label(event: str) -> str:
    return EVENT_LABELS.get(event, event.replace("_", " ").capitalize())


# What the server found by comparing what the app says with what it sees (ADR-0115), by the
# finding's reason.
FINDING_LABELS = {
    "app_altered": "The interview app isn't the one we released",
    "app_replaced": "The interview app changed during the interview",
    "app_unanswered": "The interview app didn't say what it is when asked",
    "events_withheld": "The interview app reported events it never sent",
    "recording_repeats": "The camera recording repeats itself",
    "no_process_list": "The interview app never listed the open programs",
    "display_not_recorded": "A connected display isn't in the recording",
}


def event_name(event: ProctorEvent) -> str:
    """A stored event's name: what may be a phone isn't called one (C9, ADR-0112), and a finding
    says what was found."""
    details = event.details or {}
    if event.event == PHONE and phone_sure(details) is False:
        return "Something that may be a phone"
    if event.event == "CANDIDATE_LEFT_VIEW" and details.get("never_seen") is True:
        return "Candidate never seen by the phone camera"
    found = FINDING_LABELS.get(str(details.get("reason")))
    return found or event_label(event.event)


APP_CHECK_LABELS = {
    "verified": "Yes: the version we released",
    "outdated": "An older version than the ones allowed",
    "unknown_build": "Not known: this version isn't a published release with a fingerprint",
    "altered": "No: its program file differs from the one we released",
    "unanswered": "Not known: the app didn't answer when it was asked",
}
APP_CHECK_REASONS = {
    "debugger": "a debugger was attached to it",
    "webview_overrides": "its browser was started with changed settings",
    "signature_broken": "Windows found its signature broken",
}


def app_check_words(summary: Mapping[str, Any] | None) -> str:
    """The app check in one line (`desktop.app_check.summary`)."""
    if summary is None:
        return "Not checked"
    words = [APP_CHECK_LABELS[summary["outcome"]]]
    words += [APP_CHECK_REASONS[code] for code in summary["reasons"] if code in APP_CHECK_REASONS]
    if summary["changed"]:
        words.append("its program file changed between two answers")
    asked = summary["checks"]
    return f"{'; '.join(words)} (asked {asked} time{'' if asked == 1 else 's'})"


# An interview taken in a browser (ADR-0164).
NOT_CHECKED_LABELS = {
    "running_apps": "which programs were open",
    "hidden_windows": "whether a window was hidden from the recording",
    "app_integrity": "whether the page was changed",
    "remote_session": "whether someone else was connected to the computer",
    "virtual_machine": "whether it was a virtual machine",
    "virtual_devices": "whether the camera or microphone was a program",
    "displays": "whether there was a second screen",
    "whole_screen": "whether the whole screen was shared",
}


def not_checked_words(items: Iterable[str]) -> str:
    """What a browser couldn't look at, in one line. It never reads as a pass."""
    named = [NOT_CHECKED_LABELS[item] for item in items if item in NOT_CHECKED_LABELS]
    return f"Not checked in a browser: {'; '.join(named)}"


# The evaluation's words (ADR-0107).

NOT_ENOUGH = "Not enough to score"
"""What shows in place of an overall score that is held back."""
WITHHELD_LABELS = {
    "low_coverage": "Too little of what was planned could be assessed to give one score.",
    "required_skill_not_assessed": "A required skill was never assessed, so there is no one score.",
    "too_few_answers": "Too few questions were answered to give a score.",
}
UNANSWERED_LABELS = {
    "timed_out": "No answer in the time given",
    "silence": "No answer",
    "skipped": "Skipped",
    "open": "Still open when the interview ended",
    "not_recorded": "An answer was given, but its words were not kept",
}
EXCUSED_LABELS = {
    "interview_ended": "Not counted: the interview ended while it was open",
    "technical": "Not counted: a technical problem ended the interview",
    "candidate_unwell": "Not counted: the candidate was unwell",
    "last_moments": "Not counted: it was asked in the last moments",
    "not_recorded": "Not counted: the gap is ours, not the candidate's",
    "already_counted": "Counted once, with the question it follows",
}
COUNTS_ZERO = "Counts 0"
FLAG_LABELS = {
    "no_scored_answers": "No answer could be scored",
    "skill_not_assessed": "Skill never assessed",
    "skill_not_answered": "No question on this skill was answered",
    "unsupported_skill": "No quote from the candidate backs this skill's score",
    "coding_not_answered": "The coding question was left empty",
    "coding_interrupted": "The coding question was cut short",
    "coding_unsupported": "Some coding scores have no line of code behind them",
    "coding_not_traced": "The code review did not follow at least two inputs",
    "coding_defect": "The code gives a wrong result for an ordinary input",
    "coding_defect_unproven": "The code review named a mistake without the line that shows it",
    "low_transcript_confidence": "Speech recognition was unsure: a person should listen",
    "speech_style_mentioned": "A remark about how the candidate speaks was removed",
    "manipulation_attempt": "The answer tried to instruct the AI",
    "manipulation": "The answer tried to instruct the AI",
    "not_answered": "Not answered",
    "late": "Answered after the time was up",
    "off_topic": "Off the question",
    "ai_text_suspected": "Reads like prepared or generated text",
    "repeated_answer": "Repeats an earlier answer",
    "integrity_review": "Several signs of help with an answer",
    "late_transcript": "Some words arrived after the interviewer had moved on",
}


def flag_label(flag: str) -> str:
    """An evaluation flag in words; `skill_not_assessed:Go` names the skill."""
    name, _, subject = flag.partition(":")
    words = FLAG_LABELS.get(name, name.replace("_", " ").capitalize())
    return f"{words}: {subject}" if subject else words
