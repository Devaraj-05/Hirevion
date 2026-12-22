"""What the candidate is told before the interview (PRD §29, §30, §83): the instructions, the
mandatory system checks, the itemised notice to consent to, the accommodations and the answer
mode, all derived from the interview's pinned policy and the approved accommodations.

`NOTICE_VERSION` names the notice's meaning; change it whenever a notice in any language pack
(`packs/<locale>.json`) changes what it says, so a consent given to older wording is refused
(`notice-outdated`). `test_locale_packs.py` pins the packs' notices to the version.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Invalid
from hirevion_core.governance.retention import get_policy
from hirevion_core.interview_session.open_apps import OpenApps
from hirevion_core.locales import DEFAULT_LOCALE, LOCALES, resolve_locale
from hirevion_core.models import (
    Accommodation,
    Interview,
    Organization,
    OrganizationSettings,
    ProctorSession,
)
from hirevion_core.proctoring.policy import build_policy

NOTICE_VERSION = "2026-10-09"
# PRD §29's eleven checks, plus the desktop contract's two.
CHECK_NAMES = (
    "camera",
    "microphone",
    "speaker",
    "screen_capture",
    "network",
    "cpu",
    "memory",
    "disk",
    "displays",
    "privacy",
    "third_eye",
    "media_foundation",
    "webview2",
)
CHECK_STATUSES = ("pass", "warn", "fail", "skipped")
# PRD §83's ten purposes.
CONSENT_PURPOSES = (
    "camera",
    "microphone",
    "screen",
    "audio",
    "video",
    "third_eye",
    "transcript",
    "coding_activity",
    "system_telemetry",
    "proctoring_events",
)
ACCOMMODATION_KINDS = (
    "extended_time",
    "breaks",
    "assistive_technology",
    "relaxed_gaze",
    "third_eye_waiver",
)
EXTENDED_TIME_FACTOR = 1.5


# PRD §30's instructions (used until the organisation writes its own) and the notice's wording,
# one pack per language in `packs/` (PRD §102; ADR-0062), chosen by the interview's language.
def _pack(locale: str) -> dict[str, Any]:
    text = resources.files(__package__).joinpath("packs", f"{locale}.json").read_text("utf-8")
    loaded: dict[str, Any] = json.loads(text)
    return loaded


PACKS: dict[str, dict[str, Any]] = {locale: _pack(locale) for locale in LOCALES}
DEFAULT_INSTRUCTIONS: tuple[str, ...] = tuple(PACKS[DEFAULT_LOCALE]["instructions"])
NOTICE_TEXT: dict[str, str] = dict(PACKS[DEFAULT_LOCALE]["notices"])


def instructions_for(locale: str) -> list[str]:
    return list(PACKS[resolve_locale(locale)]["instructions"])


def notice_text(purpose: str, locale: str) -> str:
    return str(PACKS[resolve_locale(locale)]["notices"][purpose])


@dataclass(frozen=True, slots=True)
class NoticeItem:
    purpose: str
    text: str
    required: bool


@dataclass(frozen=True, slots=True)
class Briefing:
    instructions: list[str]
    mandatory_checks: list[str]
    notice_version: str
    notice: list[NoticeItem]
    requested: list[str]
    approved: list[str]
    third_eye: str
    support_email: str | None = None
    duration_minutes: int = 0
    extra: dict[str, Any] = field(default_factory=dict)
    app_rules: dict[str, Any] | None = None
    """The apps to close before Start (C8-6), or None when the interview doesn't check them."""
    kept_days: dict[str, int] = field(default_factory=dict)
    """How long the organisation keeps the `recordings` and the `report`, in days (ADR-0056):
    said beside what is recorded, before the candidate agrees (C8-43)."""
    open_apps: OpenApps = "close"
    """Whether Start waits for those apps to close (`close`) or may go on (`allow`, a test
    server; C8-29, ADR-0088)."""


def app_rules_to_close(policy: dict[str, Any]) -> dict[str, Any] | None:
    """The blocked and allowed app rules of a proctoring policy that checks processes: the same
    rules the proctor session holds once the interview starts, so what the desktop asks the
    candidate to close is what the interview would report (PRD §61)."""
    if "processes" not in (policy.get("checks") or []):
        return None
    rules = policy.get("app_rules") or {}
    return {
        "blocked": [dict(rule) for rule in rules.get("blocked") or []],
        "allowed": [dict(rule) for rule in rules.get("allowed") or []],
    }


async def _proctoring_policy(session: AsyncSession, interview: Interview) -> dict[str, Any]:
    """The policy the interview is (or will be) judged by: the proctor session's pinned one once
    it exists, so a rule changed since never makes the check before Start differ from what the
    interview reports; until then, the policy as it would be pinned now."""
    pinned = await session.scalar(
        select(ProctorSession.policy).where(ProctorSession.interview_id == interview.id)
    )
    return dict(pinned) if pinned else await build_policy(session, interview)


def kept_days(retention: dict[str, int]) -> dict[str, int]:
    """The longest any recording of the interview is kept, and its report and transcript."""
    recordings = ("screen_recordings", "camera_recordings", "third_eye_recordings")
    return {
        "recordings": max(retention[name] for name in recordings),
        "report": retention["interview_reports"],
    }


def accommodations(policy: dict[str, Any]) -> set[str]:
    return {str(kind) for kind in policy.get("accommodations") or []}


def third_eye_mode(policy: dict[str, Any]) -> str:
    mode = str(policy.get("third_eye") or "off")
    if mode == "required" and "third_eye_waiver" in accommodations(policy):
        return "optional"
    return mode


def watches_third_eye(policy: dict[str, Any]) -> bool:
    """Whether the server's vision agent watches the phone's picture (C7-1): a third eye is in
    use and proctoring isn't off."""
    level = str(policy.get("proctoring_level") or "standard")
    return third_eye_mode(policy) != "off" and level != "off"


def mandatory_checks(policy: dict[str, Any]) -> list[str]:
    checks = [str(c) for c in policy.get("mandatory_checks") or []]
    if third_eye_mode(policy) != "required":
        checks = [c for c in checks if c != "third_eye"]
    return checks


def duration_minutes(interview: Interview) -> float:
    factor = EXTENDED_TIME_FACTOR if "extended_time" in accommodations(interview.policy) else 1
    return interview.duration_minutes * factor


def notice_items(policy: dict[str, Any], locale: str = DEFAULT_LOCALE) -> list[NoticeItem]:
    """The purposes this interview's policy collects, each required when the policy needs it."""
    recording = policy.get("recording") or {}
    level = str(policy.get("proctoring_level") or "standard")
    proctored = level != "off"
    third_eye = third_eye_mode(policy)
    coding = bool((policy.get("coding") or {}).get("enabled"))
    wanted: list[tuple[str, bool]] = []
    if proctored or recording.get("camera"):
        wanted.append(("camera", True))
    wanted.append(("microphone", True))  # every answer is spoken (ADR-0104)
    if recording.get("screen") or level in ("standard", "strict"):
        wanted.append(("screen", True))
    if recording.get("audio"):
        wanted.append(("audio", True))
    if recording.get("camera"):
        wanted.append(("video", True))
    if third_eye != "off":
        wanted.append(("third_eye", third_eye == "required"))
    wanted.append(("transcript", True))
    if coding:
        wanted.append(("coding_activity", True))
    if proctored:
        wanted.append(("system_telemetry", True))
        wanted.append(("proctoring_events", True))
    return [NoticeItem(p, notice_text(p, locale), required) for p, required in wanted]


async def briefing(
    session: AsyncSession, interview: Interview, *, open_apps: OpenApps = "close"
) -> Briefing:
    settings = await session.scalar(
        select(OrganizationSettings.interview_briefing).where(
            OrganizationSettings.organization_id == interview.organization_id
        )
    )
    instructions = [
        str(line) for line in (settings or {}).get("instructions") or [] if str(line).strip()
    ] or instructions_for(interview.locale)
    support = await session.scalar(
        select(Organization.support_email).where(Organization.id == interview.organization_id)
    )
    requested: list[str] = []
    for row in await session.scalars(
        select(Accommodation)
        .where(Accommodation.interview_id == interview.id)
        .order_by(Accommodation.created_at)
    ):
        requested += [k for k in row.kinds if k not in requested]
    policy = interview.policy or {}
    return Briefing(
        instructions=instructions,
        mandatory_checks=mandatory_checks(policy),
        notice_version=NOTICE_VERSION,
        notice=notice_items(policy, interview.locale),
        requested=requested,
        approved=sorted(accommodations(policy)),
        third_eye=third_eye_mode(policy),
        support_email=support,
        duration_minutes=round(duration_minutes(interview)),
        app_rules=app_rules_to_close(await _proctoring_policy(session, interview)),
        kept_days=kept_days(await get_policy(session, interview.organization_id)),
        open_apps=open_apps,
    )


INSTRUCTIONS_MAX = 20
INSTRUCTION_LENGTH = 300
FAQ_MAX = 50


async def briefing_settings(session: AsyncSession) -> dict[str, Any]:
    """The organisation's instructions and FAQ (the session's tenant), as saved."""
    saved = await session.scalar(select(OrganizationSettings.interview_briefing))
    return {
        "instructions": [str(line) for line in (saved or {}).get("instructions") or []],
        "faq": [
            {"question": str(item.get("question", "")), "answer": str(item.get("answer", ""))}
            for item in (saved or {}).get("faq") or []
        ],
    }


async def save_briefing_settings(
    session: AsyncSession,
    actor: Actor,
    instructions: list[str],
    faq: list[dict[str, str]],
) -> dict[str, Any]:
    """Replaces the instructions (empty means the defaults) and the FAQ; audited."""
    lines = [" ".join(line.split())[:INSTRUCTION_LENGTH] for line in instructions]
    lines = [line for line in lines if line][:INSTRUCTIONS_MAX]
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in faq[:FAQ_MAX]:
        question = " ".join(str(item.get("question", "")).split())
        answer = str(item.get("answer", "")).strip()
        if not question or not answer:
            raise Invalid(
                "faq-incomplete", "Each FAQ entry needs a question and an answer", field="faq"
            )
        if question.casefold() in seen:
            raise Invalid("faq-duplicate", "Each FAQ question must be different", field="faq")
        seen.add(question.casefold())
        entries.append({"question": question, "answer": answer})
    row = await session.scalar(select(OrganizationSettings))
    if row is None:
        row = OrganizationSettings(organization_id=actor.organization_id)
        session.add(row)
    row.interview_briefing = {"instructions": lines, "faq": entries}
    row.updated_by = actor.user_id
    await session.flush()
    await record(
        session,
        actor,
        "organization.interview_briefing.changed",
        "organization",
        actor.organization_id,
        details={"instructions": len(lines), "faq": len(entries)},
    )
    return {"instructions": lines, "faq": entries}


@dataclass(frozen=True, slots=True)
class ResumePolicy:
    grace_seconds: int
    max_interruptions: int
    pause_timer: bool
    same_device: bool = False
    """Only the laptop that started the interview may rejoin it (C8-9). Old snapshots lack it."""


def resume_policy(policy: dict[str, Any]) -> ResumePolicy:
    """The interview's resume policy, with its defaults only where a value is missing (a 0 grace
    or limit means none, as the scheduler's SQL reads it too)."""
    resume = (policy or {}).get("resume") or {}
    grace = resume.get("grace_seconds")
    limit = resume.get("max_interruptions")
    pause = resume.get("pause_timer")
    return ResumePolicy(
        grace_seconds=int(grace) if grace is not None else 300,
        max_interruptions=int(limit) if limit is not None else 3,
        pause_timer=bool(pause) if pause is not None else True,
        same_device=bool(resume.get("same_device", False)),
    )
