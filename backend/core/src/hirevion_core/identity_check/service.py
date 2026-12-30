"""Taking the pictures, comparing them, and deleting them again (Q124; ADR-0162).

- **Before the start** the candidate's computer sends the photo and the ID photo; each can be
  taken again until the interview starts. The interview doesn't start without them, unless the
  candidate refused them or asked to show who they are another way: that is never a dead end.
- **During it** three stills are sent: near the start, in the middle and near the end.
- **After it** a person compares them and records an outcome. The outcome is a note for people:
  nothing reads it to change a score, a status or what the candidate is told.
- **The pictures go** a set number of days after the comparison, 30 days after the interview when
  nobody compared them, and at once when the candidate takes their consent back.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_core.access.actor import Actor
from hirevion_core.access.audit import record
from hirevion_core.access.errors import Conflict, Invalid, NotFound
from hirevion_core.identity_check.rules import (
    AADHAAR,
    OFF,
    asked_mode,
    documents_of,
    mode_of,
    needed,
)
from hirevion_core.identity_check.seal import clean_jpeg, seal, unseal
from hirevion_core.ids import uuid7
from hirevion_core.interview_session.choices import declined, offered
from hirevion_core.interviews.lifecycle import By, record_event
from hirevion_core.models import Consent, IdentityCheck, IdentityPhoto, Interview
from hirevion_core.models.identity_check import (
    IDENTITY_METHODS,
    IDENTITY_OUTCOMES,
    IDENTITY_PHOTO_KINDS,
)
from hirevion_core.storage.paths import BlobPath, interview_blob

BEFORE = ("scheduled", "invited")
RUNNING = ("in_progress", "interrupted")
STILLS = ("start", "middle", "end")
KIND_ORDER = {kind: at for at, kind in enumerate(IDENTITY_PHOTO_KINDS)}
OF_PURPOSE: dict[str, tuple[str, ...]] = {
    "identity_photo": IDENTITY_PHOTO_KINDS,
    "identity_document": ("document",),
}
"""What goes when a consent is refused or taken back: with the photo, all of it."""
UNCOMPARED_DAYS = 30
NOTE_MAX = 1000
QUALITY = {"brightness": (0.0, 1.0), "sharpness": (0.0, 1e6), "faces": (0.0, 20.0)}


class Blobs(Protocol):
    async def put(self, path: BlobPath, data: bytes, content_type: str) -> None: ...

    async def get(self, path: BlobPath) -> bytes: ...

    async def delete(self, path: BlobPath) -> None: ...


class Deletes(Protocol):
    async def delete(self, path: BlobPath) -> None: ...


def _path(row: IdentityPhoto) -> BlobPath:
    return BlobPath(row.organization_id, row.blob_path.removeprefix(f"{row.organization_id}/"))


async def check_of(
    session: AsyncSession, interview_id: UUID, *, lock: bool = False
) -> IdentityCheck | None:
    statement = select(IdentityCheck).where(IdentityCheck.interview_id == interview_id)
    if lock:
        statement = statement.with_for_update()
    found: IdentityCheck | None = await session.scalar(statement)
    return found


async def photos_of(session: AsyncSession, interview_id: UUID) -> list[IdentityPhoto]:
    rows = await session.scalars(
        select(IdentityPhoto).where(IdentityPhoto.interview_id == interview_id)
    )
    return sorted(rows.all(), key=lambda row: KIND_ORDER[row.kind])


async def _check(session: AsyncSession, interview: Interview, mode: str) -> IdentityCheck:
    """The interview's check, made when it is first needed. The interview's row is locked, so two
    pictures at once make one."""
    await session.execute(
        select(Interview.id).where(Interview.id == interview.id).with_for_update()
    )
    row = await check_of(session, interview.id, lock=True)
    if row is None:
        row = IdentityCheck(
            organization_id=interview.organization_id, interview_id=interview.id, mode=mode
        )
        session.add(row)
        await session.flush()
    return row


# --- the candidate's side ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Asked:
    """What the app has to do before the interview."""

    mode: str = OFF
    documents: list[str] = field(default_factory=list)
    taken: list[str] = field(default_factory=list)
    other_way: bool = False


async def asked_of(session: AsyncSession, interview: Interview) -> Asked:
    policy = interview.policy or {}
    mode = mode_of(policy)
    # The IDs to offer stay named after a refusal: the candidate may change their mind.
    documents = documents_of(offered(policy))
    if mode == OFF:
        return Asked(documents=documents)
    row = await check_of(session, interview.id)
    photos = await photos_of(session, interview.id) if row is not None else []
    return Asked(
        mode=mode,
        documents=documents,
        taken=[photo.kind for photo in photos if photo.kind in needed(mode)],
        other_way=row is not None and row.other_way_at is not None,
    )


async def require_done(session: AsyncSession, interview: Interview) -> None:
    """The server's own gate before the first start: a changed app can't leave the photos out."""
    asked = await asked_of(session, interview)
    if asked.other_way or set(needed(asked.mode)) <= set(asked.taken):
        return
    raise Conflict(
        "identity-check-missing",
        "Take your photo first, or ask to show who you are another way",
    )


def _quality(measured: Mapping[str, float] | None) -> dict[str, float]:
    """The numbers the app measured, for the person who looks at a dark or blurred picture."""
    kept: dict[str, float] = {}
    for name, (low, high) in QUALITY.items():
        value = (measured or {}).get(name)
        if value is not None:
            kept[name] = round(min(high, max(low, float(value))), 3)
    return kept


async def _agreed(session: AsyncSession, interview: Interview, purpose: str) -> None:
    """No picture is taken in before the candidate said yes to it."""
    consent = await session.scalar(
        select(Consent)
        .where(Consent.interview_id == interview.id)
        .order_by(Consent.created_at.desc(), Consent.id.desc())
        .limit(1)
    )
    if consent is None or not any(
        item.get("purpose") == purpose and item.get("accepted") for item in consent.items
    ):
        raise Conflict("consents-missing", "Agree to the photo first")


async def add_photo(
    session: AsyncSession,
    interview: Interview,
    blobs: Blobs,
    *,
    kind: str,
    picture: bytes,
    by: By,
    document_type: str | None = None,
    covered: bool | None = None,
    quality: Mapping[str, float] | None = None,
) -> IdentityPhoto:
    """Keeps one picture, encrypted, in place of an earlier one of its kind."""
    policy = interview.policy or {}
    mode = mode_of(policy)
    if kind not in IDENTITY_PHOTO_KINDS:
        raise Invalid("unknown-kind", "Unknown kind of photo", field="kind")
    still = kind in STILLS
    if mode == OFF or (not still and kind not in needed(mode)):
        raise Conflict("photo-not-asked", "This interview doesn't ask for that photo")
    if still and interview.status not in RUNNING:
        raise Conflict("interview-not-running", "The interview isn't running")
    if not still and interview.status not in BEFORE:
        raise Conflict("interview-started", "The photos are taken before the interview")
    if kind == "document":
        if document_type not in documents_of(policy):
            raise Invalid(
                "document-not-accepted", "Choose one of the listed IDs", field="document_type"
            )
        if document_type == AADHAAR and not covered:
            raise Invalid(
                "number-not-covered",
                "Cover the Aadhaar number before you send the photo",
                field="covered",
            )
    else:
        document_type, covered = None, None
    if not still:
        await _agreed(session, interview, f"identity_{'photo' if kind == 'face' else kind}")
    cleaned, width, height = clean_jpeg(picture)
    row = await _check(session, interview, asked_mode(policy))
    before = await session.scalar(
        select(IdentityPhoto).where(IdentityPhoto.check_id == row.id, IdentityPhoto.kind == kind)
    )
    if before is not None and kind in ("start", "middle"):
        return before  # its moment has passed: a second one can't stand in for it
    photo_id = uuid7()
    path = interview_blob(
        interview.organization_id, interview.id, "identity", f"{kind}-{photo_id}.bin"
    )
    photo = IdentityPhoto(
        id=photo_id,
        organization_id=interview.organization_id,
        check_id=row.id,
        interview_id=interview.id,
        kind=kind,
        document_type=document_type,
        covered=bool(covered) if kind == "document" else None,
        blob_path=str(path),
        bytes=len(cleaned),
        width=width,
        height=height,
        quality=_quality(quality),
    )
    await blobs.put(path, seal(photo_id, cleaned), "application/octet-stream")
    try:
        if before is not None:
            await session.delete(before)
            await session.flush()
        session.add(photo)
        await session.flush()
        if not still:
            await record_event(
                session,
                interview,
                "identity.photo_taken",
                by,
                from_status=interview.status,
                details={"kind": kind, "document_type": document_type, "covered": covered},
            )
    except BaseException:
        # Without its row nothing would ever delete the picture: the deadlines read the rows.
        with suppress(Exception):
            await blobs.delete(path)
        raise
    if before is not None:
        await blobs.delete(_path(before))
    return photo


async def choose_other_way(
    session: AsyncSession, interview: Interview, by: By, now: datetime
) -> None:
    """The candidate can't or won't take the photos: a person confirms who they are instead."""
    policy = interview.policy or {}
    if mode_of(policy) == OFF:
        raise Conflict("photo-not-asked", "This interview doesn't ask for a photo")
    if interview.status not in BEFORE:
        raise Conflict("interview-started", "The interview has started already")
    row = await _check(session, interview, asked_mode(policy))
    if row.other_way_at is None:
        row.other_way_at = now
        await session.flush()
        await record_event(
            session, interview, "identity.other_way_chosen", by, from_status=interview.status
        )


# --- the comparison ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Comparison:
    """What the person who compares sees."""

    state: str
    """`off`, `before` (the interview hasn't started), `ready`, `another_way` (a picture is
    missing because the candidate didn't want it taken), `expired` (the pictures were deleted
    before anyone compared them) or `compared`."""
    asked: str
    refused: list[str]
    check: IdentityCheck | None
    photos: list[IdentityPhoto]
    delete_by: datetime | None
    """When the pictures are deleted by themselves, unless a legal hold keeps them."""


def _over(interview: Interview) -> datetime:
    return interview.ended_at or interview.completed_at or interview.expires_at


async def comparison(session: AsyncSession, interview: Interview, kept_days: int) -> Comparison:
    policy = interview.policy or {}
    asked = asked_mode(policy)
    row = await check_of(session, interview.id)
    said_no = {*declined(policy), *(policy.get("withdrawn") or ())}
    refused = [purpose for purpose in OF_PURPOSE if purpose in said_no]
    if row is None and asked == OFF:
        return Comparison(OFF, OFF, [], None, [], None)
    photos = await photos_of(session, interview.id)
    have = {photo.kind for photo in photos}
    if row is not None and row.outcome is not None:
        state = "compared"
    elif interview.status in BEFORE:
        state = "before"
    elif set(needed(asked)) <= have:
        state = "ready"
    elif not refused and row is not None and row.photos_deleted_at is not None:
        state = "expired"
    else:
        state = "another_way"
    delete_by = None
    if photos and row is not None:
        delete_by = (
            row.decided_at + timedelta(days=kept_days)
            if row.decided_at is not None
            else _over(interview) + timedelta(days=UNCOMPARED_DAYS)
        )
    return Comparison(state, asked, refused, row, photos, delete_by)


async def open_photo(
    session: AsyncSession, actor: Actor, interview: Interview, photo_id: UUID, blobs: Blobs
) -> bytes:
    """One picture, for the person who compares them; every look is in the audit log."""
    row = await session.get(IdentityPhoto, photo_id)
    if row is None or row.interview_id != interview.id:
        raise NotFound("photo-not-found", "No such photo")
    picture = unseal(row.id, await blobs.get(_path(row)))
    await record(
        session,
        actor,
        "identity_photo.viewed",
        "interview",
        interview.id,
        details={"photo_id": str(row.id), "kind": row.kind},
    )
    return picture


async def compare(
    session: AsyncSession,
    actor: Actor,
    interview: Interview,
    *,
    outcome: str,
    method: str,
    note: str,
    now: datetime | None = None,
) -> IdentityCheck:
    """Records what a person saw. It decides nothing: not the interview's status, not a score,
    not the application. It can be recorded again; the audit log keeps every one."""
    if outcome not in IDENTITY_OUTCOMES:
        raise Invalid("invalid-outcome", "Choose one of the three answers", field="outcome")
    if method not in IDENTITY_METHODS:
        raise Invalid("invalid-method", "Say how you compared", field="method")
    asked = asked_mode(interview.policy or {})
    if asked == OFF:
        raise Conflict("photo-not-asked", "This interview doesn't ask for a photo")
    if interview.status in BEFORE:
        raise Conflict("interview-not-started", "Compare after the interview has started")
    text = note.strip()[:NOTE_MAX]
    if not text and (outcome != "same_person" or method == "another_way"):
        raise Invalid("note-required", "Write what you saw, or how you made sure", field="note")
    row = await _check(session, interview, asked)
    if method == "photos" and not any(
        photo.kind == "face" for photo in await photos_of(session, interview.id)
    ):
        raise Conflict("no-photo", "There is no photo to compare; say how else you made sure")
    row.outcome, row.method, row.note = outcome, method, text
    row.decided_by, row.decided_at = actor.user_id, now or datetime.now(UTC)
    await session.flush()
    await record_event(
        session,
        interview,
        "identity.compared",
        By.user(actor),
        from_status=interview.status,
        details={"outcome": outcome, "method": method},
    )
    return row


# --- deleting ---------------------------------------------------------------------------------


async def delete_photos(
    session: AsyncSession,
    interview_id: UUID,
    blobs: Deletes,
    now: datetime,
    kinds: Collection[str] = IDENTITY_PHOTO_KINDS,
) -> int:
    """Deletes the pictures, files first, and returns how many; what was recorded stays."""
    found = await photos_of(session, interview_id)
    rows = [row for row in found if row.kind in kinds]
    if not rows:
        return 0
    for row in rows:
        await blobs.delete(_path(row))
    await session.execute(delete(IdentityPhoto).where(IdentityPhoto.id.in_([r.id for r in rows])))
    check = await check_of(session, interview_id, lock=True)
    if check is not None and len(rows) == len(found):
        check.photos_deleted_at = now
        await session.flush()
    return len(rows)


def kinds_of(purposes: Sequence[str]) -> set[str]:
    return {kind for purpose in purposes for kind in OF_PURPOSE.get(purpose, ())}


async def has_photos(session: AsyncSession, interview_id: UUID, purposes: Sequence[str]) -> bool:
    kinds = kinds_of(purposes)
    return bool(kinds) and any(p.kind in kinds for p in await photos_of(session, interview_id))
