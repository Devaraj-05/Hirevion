"""What the candidate agreed to, and taking it back (Q149; ADR-0128; the DPDP Act 2023, section 6).

Taking something back is one step in the portal, as agreeing was one step in the app, and it does
something at once:

- **Before the interview:** an optional purpose is switched off, and the interview can't start on
  the old answer; the app asks again.
- **After it, for a recording:** its files, and the still pictures of the same kind, are deleted.
  So are the photos that show who took the interview (ADR-0162), before it as well.
  A legal hold stops that, and the recruiting team is told so a person can answer.
- **After it, for anything else** (the transcript, the scores, what was noticed): the AI stops
  using it, and the recruiting team gets a request to delete it, which the candidate can follow.

While the interview runs nothing can be taken back here: it would pull the interview from under the
candidate. Leaving the interview is their way out, and then this one is open.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.errors import Conflict, Invalid
from hirevion_core.candidate_portal.notices import changed_since
from hirevion_core.candidate_portal.requests import NewRequest, create_request, own_interview
from hirevion_core.governance.holds import candidate_held
from hirevion_core.governance.retention import (
    RECORDING_CLASSES,
    Blobs,
    delete_pictures,
    delete_recording,
)
from hirevion_core.identity.settings import IdentitySettings
from hirevion_core.identity_check import service as identity_check
from hirevion_core.identity_check.rules import PURPOSES as IDENTITY_PURPOSES
from hirevion_core.interview_session.choices import with_choices
from hirevion_core.interview_session.preparation import DECIDABLE, latest_consent, note_consent
from hirevion_core.interviews.lifecycle import By, reference
from hirevion_core.models import CandidateAccount, Consent, Interview, Job, Recording

RUNNING = ("in_progress", "interrupted")
# Each recording purpose: its tracks, and the still pictures of the same thing.
TRACKS: dict[str, tuple[Any, str | None]] = {
    "screen": (RECORDING_CLASSES["screen_recordings"], "screen"),
    "video": (Recording.track == "camera", "camera"),
    "audio": (
        (Recording.track == "mic") | Recording.track.like("conversation-audio-%"),
        None,
    ),
    "third_eye": (RECORDING_CLASSES["third_eye_recordings"], "third_eye"),
}


@dataclass(frozen=True, slots=True)
class ConsentState:
    """One interview's consent as it stands: the newest answer."""

    interview: Interview
    job_title: str
    consent: Consent
    asked_at: datetime
    """When the candidate last answered in the app; `consent.created_at` may be a withdrawal."""
    changed_policies: list[str]

    @property
    def reference(self) -> str:
        return reference(self.interview.number)

    @property
    def can_withdraw(self) -> bool:
        return self.interview.status not in RUNNING


async def state_of(session: AsyncSession, interview: Interview) -> ConsentState | None:
    consent = await latest_consent(session, interview.id)
    if consent is None:
        return None
    asked = consent.created_at
    if consent.kind == "withdrawn":
        asked = (
            await session.scalar(
                select(Consent.created_at)
                .where(Consent.interview_id == interview.id, Consent.kind == "given")
                .order_by(Consent.created_at.desc())
                .limit(1)
            )
            or asked
        )
    title = await session.scalar(select(Job.title).where(Job.id == interview.job_id))
    return ConsentState(interview, title or "", consent, asked, changed_since(consent.policies))


async def consents(session: AsyncSession, account: CandidateAccount) -> list[ConsentState]:
    """What the candidate agreed to in each interview, newest interview first."""
    rows = await session.scalars(
        select(Interview)
        .where(Interview.candidate_id == account.candidate_id, Interview.status != "scheduled")
        .order_by(Interview.starts_at.desc(), Interview.id.desc())
    )
    found = [await state_of(session, interview) for interview in rows.all()]
    return [state for state in found if state is not None]


async def withdraw(
    session: AsyncSession,
    account: CandidateAccount,
    interview_id: UUID,
    purposes: Sequence[str],
    *,
    blobs: Blobs | None,
    ip: str | None,
    user_agent: str | None,
    settings: IdentitySettings | None = None,
) -> ConsentState:
    """Takes back `purposes`, does what that means, and records both as a new answer."""
    interview = await own_interview(session, account, interview_id, lock=True)
    before = await latest_consent(session, interview.id)
    if before is None:
        raise Conflict("nothing-to-withdraw", "You haven't agreed to anything for this interview")
    if interview.status in RUNNING:
        raise Conflict("interview-running", "End the interview in the app first")
    chosen = list(dict.fromkeys(purposes))
    agreed = {str(item["purpose"]) for item in before.items if item.get("accepted")}
    if not chosen:
        raise Invalid("purposes-required", "Choose what to take back", field="purposes")
    if not set(chosen) <= agreed:
        raise Invalid("not-agreed", "You haven't agreed to that", field="purposes")

    started = interview.status not in DECIDABLE
    effects: dict[str, Any] = {}
    policy = dict(interview.policy or {})
    if started:
        effects = await _after_the_interview(
            session, account, interview, chosen, blobs, ip, user_agent, settings
        )
        policy["withdrawn"] = sorted({*policy.get("withdrawn", ()), *chosen})
        # A recording taken back is refused if a desktop still tries to upload the rest of it.
        recordings = [purpose for purpose in chosen if purpose in TRACKS]
        interview.policy = with_choices(policy, {*policy.get("declined", ()), *recordings})
    else:
        photos = [purpose for purpose in chosen if purpose in IDENTITY_PURPOSES]
        if await identity_check.has_photos(session, interview.id, photos):
            # Taken already, on the page before Start: they go at once, as after an interview.
            effects = await _after_the_interview(
                session, account, interview, photos, blobs, ip, user_agent, settings
            )
        optional = {str(item["purpose"]) for item in before.items if not item.get("required")}
        still = agreed - set(chosen)
        interview.policy = with_choices(policy, optional - still)

    items = [
        {**item, "accepted": False, "withdrawn": True} if item["purpose"] in chosen else dict(item)
        for item in before.items
    ]
    missing = [i["purpose"] for i in items if i.get("required") and not i.get("accepted")]
    row = Consent(
        organization_id=interview.organization_id,
        interview_id=interview.id,
        candidate_id=interview.candidate_id,
        kind="withdrawn",
        basis=before.basis,
        channel="portal",
        locale=account.locale,
        policies=dict(before.policies),
        effects=effects,
        notice_version=before.notice_version,
        items=items,
        complete=not missing,
        missing=missing,
        ip=ip,
        user_agent=(user_agent or "")[:500] or None,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    await note_consent(
        session, interview, row, chosen, By("candidate", str(account.id), ip, user_agent)
    )
    state = await state_of(session, interview)
    assert state is not None  # noqa: S101 - it was written just above
    return state


async def _after_the_interview(
    session: AsyncSession,
    account: CandidateAccount,
    interview: Interview,
    chosen: Sequence[str],
    blobs: Blobs | None,
    ip: str | None,
    user_agent: str | None,
    settings: IdentitySettings | None,
) -> dict[str, Any]:
    """Deletes what can be deleted now, and asks a person for the rest."""
    held = await candidate_held(session, interview.candidate_id)
    now = [purpose for purpose in chosen if purpose in TRACKS or purpose in IDENTITY_PURPOSES]
    by_a_person = [purpose for purpose in chosen if purpose not in now]
    effects: dict[str, Any] = {}
    if now and (held or blobs is None):
        by_a_person = list(chosen)
        effects["not_deleted"] = "legal-hold" if held else "storage-unavailable"
    elif now and blobs is not None:
        recordings = files = pictures = 0
        pictures += await identity_check.delete_photos(
            session, interview.id, blobs, datetime.now(UTC), identity_check.kinds_of(now)
        )
        for purpose in (purpose for purpose in now if purpose in TRACKS):
            tracks, capture = TRACKS[purpose]
            for recording in (
                await session.scalars(
                    select(Recording).where(Recording.interview_id == interview.id, tracks)
                )
            ).all():
                _, gone = await delete_recording(
                    session, interview.organization_id, recording, blobs
                )
                recordings += 1
                files += gone
            if capture is not None:
                pictures += await delete_pictures(
                    session, interview.organization_id, interview.id, capture, blobs
                )
        effects["deleted"] = {
            "purposes": now,
            "recordings": recordings,
            "files": files,
            "pictures": pictures,
        }
    if by_a_person:
        request = await create_request(
            session,
            account,
            NewRequest(
                kind="consent_withdrawal",
                message="",
                interview_id=interview.id,
                details={"purposes": by_a_person},
            ),
            ip=ip,
            user_agent=user_agent,
            settings=settings,
        )
        effects["request"] = str(request.id)
        effects["asked"] = by_a_person
    return effects
