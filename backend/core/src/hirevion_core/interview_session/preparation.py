"""Before the interview (PRD §29, §30, §83, `interview-session.md`): the system check, the
consent to each purpose and accommodation requests, and a recruiter's decision on them.

System checks and consents are records of what the candidate's desktop reported and what they
agreed to; they're added, never changed. A refused optional purpose changes the interview's
rules, so it isn't collected (`choices.with_choices`, ADR-0128). An accommodation approved before
the interview starts changes the interview's policy (`policy.accommodations`), so the briefing,
the mandatory checks, the answer mode and the clock all follow it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.candidate_portal.notices import current_versions
from hirevion_core.interview_session.briefing import (
    ACCOMMODATION_KINDS,
    CHECK_NAMES,
    CHECK_STATUSES,
    CONSENT_PURPOSES,
    NOTICE_VERSION,
    mandatory_checks,
    notice_items,
    resume_policy,
    third_eye_mode,
)
from hirevion_core.interview_session.choices import with_choices
from hirevion_core.interviews import browser
from hirevion_core.interviews.lifecycle import By, record_event
from hirevion_core.models import Accommodation, Consent, Interview, SystemCheckResult

NOTE_MAX = 2000
VALUE_MAX = 500
# Before the interview starts its policy can still change; afterwards it can't.
DECIDABLE = ("scheduled", "invited")


@dataclass(frozen=True, slots=True)
class CheckReport:
    check: str
    status: str
    value: str | None = None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class ConsentAnswer:
    purpose: str
    accepted: bool


def _now() -> datetime:
    return datetime.now(UTC)


def _short(value: str | None, limit: int = VALUE_MAX) -> str | None:
    return value.strip()[:limit] if value and value.strip() else None


async def record_system_check(
    session: AsyncSession,
    interview: Interview,
    *,
    app_version: str,
    os: str,
    results: Sequence[CheckReport],
    client: str = "app",
) -> SystemCheckResult:
    """Stores a system check; it passes when every mandatory check is `pass`. What a browser
    can't know is no failure (ADR-0164): it is kept as `skipped`, and shown as not checked."""
    seen: dict[str, CheckReport] = {}
    for item in results:
        if item.check not in CHECK_NAMES:
            raise Invalid("unknown-check", f"Unknown check: {item.check[:40]}", field="results")
        if item.status not in CHECK_STATUSES:
            raise Invalid("invalid-status", "Use pass, warn, fail or skipped", field="results")
        seen[item.check] = item
    if third_eye_mode(interview.policy or {}) != "off":
        # What the server sees of the phone, not what the desktop says (SP-13).
        seen["third_eye"] = await _third_eye_seen(session, interview)
    failed = [
        c
        for c in mandatory_checks(interview.policy, client)
        if (c not in seen or seen[c].status != "pass")
        and not browser.not_known(c, seen[c].status if c in seen else None, client)
    ]
    row = SystemCheckResult(
        organization_id=interview.organization_id,
        interview_id=interview.id,
        app_version=app_version.strip()[:40],
        os=os.strip()[:200],
        results=[
            {
                "check": item.check,
                "status": item.status,
                "value": _short(item.value),
                "detail": _short(item.detail),
            }
            for item in seen.values()
        ],
        passed=not failed,
        failed_mandatory=failed,
    )
    session.add(row)
    await session.flush()
    return row


async def _third_eye_seen(session: AsyncSession, interview: Interview) -> CheckReport:
    from hirevion_core.third_eye.service import current

    pairing = await current(session, interview.id)
    status = pairing.status if pairing is not None else "not-paired"
    platform = (pairing.device or {}).get("platform") if pairing is not None else None
    if status == "connected":
        outcome = "pass"
    else:
        outcome = "fail" if third_eye_mode(interview.policy or {}) == "required" else "warn"
    detail = f"server-observed: {platform}" if platform else "server-observed"
    return CheckReport("third_eye", outcome, status, detail)


async def record_consent(
    session: AsyncSession,
    interview: Interview,
    *,
    notice_version: str,
    answers: Sequence[ConsentAnswer],
    ip: str | None,
    user_agent: str | None,
    client: str = "app",
) -> Consent:
    """Stores the candidate's answer to each purpose of the current notice, word for word as it
    was asked. It is complete when every purpose the interview can't be held without was accepted;
    an optional one that wasn't accepted (or wasn't answered) is switched off for the interview."""
    if notice_version != NOTICE_VERSION:
        raise Conflict(
            "notice-outdated",
            "The notice has changed; read it again before agreeing",
            field="notice_version",
        )
    given: dict[str, bool] = {}
    for answer in answers:
        if answer.purpose not in CONSENT_PURPOSES:
            raise Invalid(
                "unknown-purpose", f"Unknown purpose: {answer.purpose[:40]}", field="items"
            )
        given[answer.purpose] = answer.accepted
    notice = notice_items(interview.policy, interview.locale)
    missing = [item.purpose for item in notice if item.required and not given.get(item.purpose)]
    refused = [i.purpose for i in notice if not i.required and not given.get(i.purpose)]
    row = Consent(
        organization_id=interview.organization_id,
        interview_id=interview.id,
        candidate_id=interview.candidate_id,
        kind="given",
        basis="per_purpose",
        channel="browser" if browser.is_browser(client) else "desktop",
        locale=interview.locale,
        policies=current_versions(),
        notice_version=notice_version,
        items=[
            {
                "purpose": item.purpose,
                "group": item.group,
                "text": item.text,
                "accepted": given.get(item.purpose, False),
                "required": item.required,
            }
            for item in notice
        ],
        complete=not missing,
        missing=missing,
        ip=ip,
        user_agent=(user_agent or "")[:500] or None,
    )
    session.add(row)
    if interview.status in DECIDABLE:  # its rules can still change
        interview.policy = with_choices(interview.policy, refused)
    await session.flush()
    await note_consent(session, interview, row, refused, By("candidate", None, ip, user_agent))
    return row


async def note_consent(
    session: AsyncSession, interview: Interview, row: Consent, named: Sequence[str], by: By
) -> None:
    """The answer in the interview's history and in the audit chain, which outlives the
    candidate's data: the version that was asked, and `named` (what was refused or taken back)."""
    given = row.kind == "given"
    what = "consent.given" if given else "consent.withdrawn"
    details = {
        "consent_id": str(row.id),
        "notice_version": row.notice_version,
        "complete": row.complete,
        ("refused" if given else "withdrawn"): list(named),
    }
    if row.effects:
        details["effects"] = row.effects
    await record_event(session, interview, what, by, from_status=interview.status, details=details)


async def latest_consent(session: AsyncSession, interview_id: UUID) -> Consent | None:
    """The answer that holds: the newest, whether it gives or takes back."""
    found: Consent | None = await session.scalar(
        select(Consent)
        .where(Consent.interview_id == interview_id)
        .order_by(Consent.created_at.desc(), Consent.id.desc())
        .limit(1)
    )
    return found


async def request_accommodation(
    session: AsyncSession,
    interview: Interview,
    kinds: Sequence[str],
    note: str | None,
    by: By,
) -> Accommodation:
    chosen = list(dict.fromkeys(kinds))
    if not chosen:
        raise Invalid("kinds-required", "Choose at least one accommodation", field="kinds")
    unknown = [kind for kind in chosen if kind not in ACCOMMODATION_KINDS]
    if unknown:
        raise Invalid("unknown-kind", f"Unknown accommodation: {unknown[0][:40]}", field="kinds")
    if interview.status not in DECIDABLE:
        raise Conflict("interview-started", "Accommodations are requested before the interview")
    # The organisation decides which accommodations candidates may ask for (D5-2).
    from hirevion_core.proctoring.admin import accommodations_offered

    offered = await accommodations_offered(session, interview.organization_id)
    refused = [kind for kind in chosen if kind not in offered]
    if refused:
        raise Invalid(
            "accommodation-not-offered",
            "That accommodation isn't offered; contact the recruiter",
            field="kinds",
        )
    row = Accommodation(
        organization_id=interview.organization_id,
        interview_id=interview.id,
        kinds=chosen,
        note=(note or "").strip()[:NOTE_MAX],
        status="requested",
    )
    session.add(row)
    await session.flush()
    await record_event(
        session,
        interview,
        "accommodation.requested",
        by,
        from_status=interview.status,
        details={"accommodation_id": str(row.id), "kinds": chosen},
    )
    return row


async def list_accommodations(session: AsyncSession, interview_id: UUID) -> list[Accommodation]:
    rows = await session.scalars(
        select(Accommodation)
        .where(Accommodation.interview_id == interview_id)
        .order_by(Accommodation.created_at)
    )
    return list(rows.all())


def apply_accommodations(policy: dict[str, Any], approved: Sequence[str]) -> dict[str, Any]:
    """`policy` with `approved` added: the resume grace follows them."""
    granted = sorted({*(policy.get("accommodations") or []), *approved})
    updated = {**policy, "accommodations": granted}
    if "breaks" in granted and not policy.get("breaks_applied"):
        resume = dict(policy.get("resume") or {})
        resume["grace_seconds"] = resume_policy(policy).grace_seconds * 2
        updated["resume"] = resume
        updated["breaks_applied"] = True
    return updated


async def decide_accommodation(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    accommodation_id: UUID,
    *,
    approved: Sequence[str],
    note: str | None,
) -> Accommodation:
    """Approves the kinds in `approved` (a subset of those requested); none declines it. The
    interview's event (and so the audit chain) records who decided what."""
    row = await session.get(Accommodation, accommodation_id)
    if row is None or row.interview_id != interview.id:
        raise NotFound("accommodation-not-found", "No such accommodation request")
    if row.status != "requested":
        raise Conflict("already-decided", "This request has already been decided")
    if interview.status not in DECIDABLE:
        raise Conflict("interview-started", "The interview has already started")
    chosen = list(dict.fromkeys(approved))
    extra = [kind for kind in chosen if kind not in row.kinds]
    if extra:
        raise Invalid("not-requested", "Approve only what was requested", field="approved")
    now = _now()
    row.status = "approved" if chosen else "declined"
    row.approved_kinds = chosen
    row.decision_note = (note or "").strip()[:NOTE_MAX] or None
    row.decided_by = actor.user_id
    row.decided_at = now
    if chosen:
        interview.policy = apply_accommodations(dict(interview.policy or {}), chosen)
    await session.flush()
    await record_event(
        session,
        interview,
        f"accommodation.{row.status}",
        By.user(actor),
        from_status=interview.status,
        details={"accommodation_id": str(row.id), "approved": chosen},
    )
    return row
