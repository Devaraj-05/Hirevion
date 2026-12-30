"""Who takes the interview (Q124; ADR-0162): the app sends the candidate's photo and ID photo, and
a person compares them.

- **The app** (`candidate_router`) sends a picture as base64 in JSON, or says that the candidate
  wants to show who they are another way. The pictures pass through this API, never through a
  storage link, because they are encrypted before they are stored.
- **The team** (`team_router`): seeing the comparison and each picture needs
  `reports.proctoring.view`, recording what was seen `interviews.manage`, and the organisation's
  choice `admin.proctoring.manage`. Every picture opened is in the audit log.
"""

from __future__ import annotations

import base64
import binascii
from datetime import UTC, datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from hirevion_api.access.deps import own_tenant, scoped_interview
from hirevion_api.authz import Principal, requires
from hirevion_api.candidate_auth.deps import InterviewSession, where
from hirevion_api.deps import get_db, get_storage
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce
from hirevion_api.routing import api_router
from hirevion_core.access.errors import Unavailable
from hirevion_core.governance.retention import get_policy
from hirevion_core.identity_check import rules, service
from hirevion_core.identity_check.seal import MAX_PHOTO_BYTES, photos_key
from hirevion_core.interviews.lifecycle import By
from hirevion_core.models import Interview
from hirevion_core.ratelimit import RateRule
from hirevion_core.reports.data import user_names

candidate_router = api_router(tags=["interview-session"])
team_router = api_router(tags=["identity-check"])

Views = Annotated[Principal, requires("reports.proctoring.view")]
Compares = Annotated[Principal, requires("interviews.manage")]
Sets = Annotated[Principal, requires("admin.proctoring.manage")]

# A candidate may take a photo again many times; a script may not.
PHOTOS_BY_INTERVIEW = RateRule("iv-identity-photo", 40, 600)

Mode = Literal["off", "photo", "photo_and_id"]
Kind = Literal["face", "document", "start", "middle", "end"]
DocumentType = Literal["driving_licence", "voter_id", "pan_card", "passport", "other", "aadhaar"]
Outcome = Literal["same_person", "not_sure", "different_person"]
Method = Literal["photos", "another_way"]


class IdentityPhotoQuality(BaseModel):
    """What the app measured. Only light, sharpness and how many faces it saw: nothing that
    could tell one face from another."""

    brightness: float | None = Field(None, ge=0, le=1)
    sharpness: float | None = Field(None, ge=0)
    faces: int | None = Field(None, ge=0, le=20)


class IdentityPhotoBody(BaseModel):
    kind: Kind
    image: str = Field(
        max_length=(MAX_PHOTO_BYTES + 2) // 3 * 4, description="A JPEG picture, in base64."
    )
    document_type: DocumentType | None = Field(None, description="Which ID, with `document`.")
    covered: bool | None = Field(
        None, description="Whether the ID's number was covered before the picture was sent."
    )
    quality: IdentityPhotoQuality | None = None


class IdentityAsked(BaseModel):
    """What the app has to do before Start."""

    mode: Mode
    documents: list[DocumentType] = Field(description="The IDs to offer, in this order.")
    taken: list[Kind] = Field(description="What has arrived already.")
    other_way: bool = Field(description="The candidate will show who they are to a person.")


class IdentityPhotoItem(BaseModel):
    id: UUID
    kind: Kind
    document_type: DocumentType | None
    covered: bool | None
    width: int
    height: int
    quality: IdentityPhotoQuality
    taken_at: datetime


class IdentityDecision(BaseModel):
    outcome: Outcome
    method: Method
    note: str
    decided_by_name: str
    decided_at: datetime


class IdentityComparison(BaseModel):
    """The pictures side by side. Nothing here was compared by software."""

    interview_id: UUID
    state: Literal["off", "before", "ready", "another_way", "expired", "compared"]
    asked: Mode
    refused: list[Literal["identity_photo", "identity_document"]]
    other_way_at: datetime | None
    photos: list[IdentityPhotoItem]
    decision: IdentityDecision | None
    delete_by: datetime | None = Field(
        None, description="When the pictures are deleted by themselves, unless a hold keeps them."
    )
    photos_deleted_at: datetime | None


class IdentityDecisionBody(BaseModel):
    outcome: Outcome
    method: Method = "photos"
    note: str = Field("", max_length=service.NOTE_MAX)


class IdentityCheckSettings(BaseModel):
    mode: Mode
    accept_aadhaar: bool = Field(
        False,
        description="Whether an Aadhaar card, its number covered, may be the ID. Off: UIDAI asks "
        "that a card isn't taken as proof of identity without checking its signed QR code.",
    )


class IdentityCheckSettingsView(IdentityCheckSettings):
    can_encrypt: bool = Field(description="Whether this server has the key the photos need.")


async def _open(session: AsyncSession, interview_id: UUID, *, lock: bool = False) -> Interview:
    interview = await session.get(Interview, interview_id, with_for_update=lock)
    if interview is None:
        raise ProblemError(404, "interview-not-found", "No such interview")
    return interview


def _by(request: Request, principal: InterviewSession) -> By:
    place = where(request)
    return By("candidate", str(principal.account_id), place["ip"], place["user_agent"])


def asked_body(asked: service.Asked) -> IdentityAsked:
    return IdentityAsked.model_validate(asked, from_attributes=True)


@candidate_router.post("/interviews/{interview_id}/identity-photos", status_code=201)
async def send_identity_photo(
    interview_id: UUID,
    body: IdentityPhotoBody,
    request: Request,
    response: Response,
    principal: InterviewSession,
) -> IdentityAsked:
    """The candidate's photo or ID photo before the interview (sent again, it replaces the one
    before), or a still while it runs. Answers what is still to do."""
    await enforce(request, response, PHOTOS_BY_INTERVIEW, str(interview_id))
    storage = cast(service.Blobs, get_storage(request))
    try:
        picture = base64.b64decode(body.image, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ProblemError(422, "invalid-photo", "Send a JPEG picture") from error
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _open(session, interview_id)
        await service.add_photo(
            session,
            interview,
            storage,
            kind=body.kind,
            picture=picture,
            by=_by(request, principal),
            document_type=body.document_type,
            covered=body.covered,
            quality=body.quality.model_dump(exclude_none=True) if body.quality else None,
        )
        return asked_body(await service.asked_of(session, interview))


@candidate_router.post("/interviews/{interview_id}/identity-other-way")
async def choose_identity_other_way(
    interview_id: UUID, request: Request, principal: InterviewSession
) -> IdentityAsked:
    """The candidate can't or doesn't want to take the photos: the interview may start, and the
    team is told to make sure who they are another way."""
    async with get_db(request).tenant(principal.organization_id) as session:
        interview = await _open(session, interview_id)
        await service.choose_other_way(
            session, interview, _by(request, principal), datetime.now(UTC)
        )
        return asked_body(await service.asked_of(session, interview))


async def _comparison(
    session: AsyncSession, principal: Principal, interview: Interview
) -> IdentityComparison:
    kept = (await get_policy(session, principal.organization_id))["identity_photos"]
    found = await service.comparison(session, interview, kept)
    row = found.check
    decision = None
    if row is not None and row.outcome and row.decided_at and row.decided_by:
        people = await user_names(session, [row.decided_by])
        decision = IdentityDecision(
            outcome=cast(Outcome, row.outcome),
            method=cast(Method, row.method),
            note=row.note,
            decided_by_name=people.get(row.decided_by, "A reviewer"),
            decided_at=row.decided_at,
        )
    return IdentityComparison(
        interview_id=interview.id,
        state=found.state,  # type: ignore[arg-type]
        asked=found.asked,  # type: ignore[arg-type]
        refused=found.refused,  # type: ignore[arg-type]
        other_way_at=row.other_way_at if row is not None else None,
        photos=[
            IdentityPhotoItem(
                id=photo.id,
                kind=cast(Kind, photo.kind),
                document_type=cast("DocumentType | None", photo.document_type),
                covered=photo.covered,
                width=photo.width,
                height=photo.height,
                quality=IdentityPhotoQuality.model_validate(photo.quality),
                taken_at=photo.created_at,
            )
            for photo in found.photos
        ],
        decision=decision,
        delete_by=found.delete_by,
        photos_deleted_at=row.photos_deleted_at if row is not None else None,
    )


@team_router.get("/interviews/{interview_id}/identity-check")
async def get_identity_comparison(
    interview_id: UUID, request: Request, principal: Views
) -> IdentityComparison:
    """What there is to compare, and what was recorded."""
    async with own_tenant(request, principal) as session:
        interview = await scoped_interview(session, principal, interview_id)
        return await _comparison(session, principal, interview)


@team_router.get(
    "/interviews/{interview_id}/identity-check/photos/{photo_id}",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}, "description": "The picture."}},
)
async def get_identity_photo(
    interview_id: UUID, photo_id: UUID, request: Request, principal: Views
) -> Response:
    """One picture, decrypted for this answer only: no browser or proxy may keep it."""
    storage = cast(service.Blobs, get_storage(request))
    async with own_tenant(request, principal) as session:
        interview = await scoped_interview(session, principal, interview_id)
        picture = await service.open_photo(
            session, principal.actor(request), interview, photo_id, storage
        )
    return Response(
        picture,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store, private",
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
        },
    )


@team_router.post("/interviews/{interview_id}/identity-check/decision")
async def record_identity_decision(
    interview_id: UUID, body: IdentityDecisionBody, request: Request, principal: Compares
) -> IdentityComparison:
    """Records what a person saw. It changes nothing else: what follows from "different person"
    is for people to decide."""
    async with own_tenant(request, principal) as session:
        interview = await scoped_interview(session, principal, interview_id)
        await service.compare(
            session,
            principal.actor(request),
            interview,
            outcome=body.outcome,
            method=body.method,
            note=body.note,
        )
        return await _comparison(session, principal, interview)


def _can_encrypt() -> bool:
    try:
        photos_key()
    except Unavailable:
        return False
    return True


@team_router.get("/organization/identity-check")
async def get_identity_settings(request: Request, principal: Sets) -> IdentityCheckSettingsView:
    async with own_tenant(request, principal) as session:
        chosen = await rules.get_settings(session, principal.organization_id)
    return IdentityCheckSettingsView(**chosen, can_encrypt=_can_encrypt())


@team_router.put("/organization/identity-check")
async def put_identity_settings(
    body: IdentityCheckSettings, request: Request, principal: Sets
) -> IdentityCheckSettingsView:
    """What interviews scheduled from now on ask for; audited."""
    async with own_tenant(request, principal) as session:
        chosen = await rules.set_settings(
            session,
            principal.actor(request),
            mode=body.mode,
            accept_aadhaar=body.accept_aadhaar,
        )
    return IdentityCheckSettingsView(**chosen, can_encrypt=_can_encrypt())
