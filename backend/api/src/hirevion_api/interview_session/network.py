"""The desktop's measured network check (Q19; ADR-0110), as `interview-session.md` writes it.

Both routes take the interview-session token and only while the candidate may still prepare, are
limited per interview and per address, and store nothing: the upload is counted and dropped, and
the test room closes by itself.
"""

from __future__ import annotations

from datetime import datetime
from typing import cast
from uuid import UUID

from fastapi import Depends, Request, Response
from pydantic import BaseModel, Field

from hirevion_api.candidate_auth.deps import InterviewSession
from hirevion_api.deps import get_db
from hirevion_api.interview_session.routes import _load_open, media
from hirevion_api.problems import ProblemError
from hirevion_api.ratelimit import enforce, rate_limited
from hirevion_api.routing import api_router
from hirevion_core.desktop.network_check import (
    CheckRooms,
    LiveKitCheckRooms,
    NoCheckRooms,
    UploadTooSlow,
    count,
)
from hirevion_core.interview_session.media import FakeMedia, MediaError, load_media_settings
from hirevion_core.ratelimit import RateRule

router = api_router(tags=["interview-session"])

# One check uploads up to three times and opens one room; a candidate may press "Check again"
# several times a minute. The per-address limits are ceilings for a test centre behind one address.
UPLOADS_BY_INTERVIEW = RateRule("iv-netup", 24, 60)
UPLOADS_BY_IP = RateRule("iv-netup-ip", 240, 60)
ROOMS_BY_INTERVIEW = RateRule("iv-netroom", 8, 60)
ROOMS_BY_IP = RateRule("iv-netroom-ip", 120, 60)


class UploadMeasured(BaseModel):
    received_bytes: int = Field(description="The body's length as it arrived. Nothing is kept.")
    duration_ms: int = Field(description="From the body's first byte to its last, at the server.")


class NetworkRoom(BaseModel):
    """A room of the desktop's own, joined twice: one side sends a test tone, the other hears it."""

    livekit_url: str | None = Field(
        description="Null when the server has no media server; the desktop skips the sound test."
    )
    sender_token: str | None
    receiver_token: str | None
    expires_at: datetime


def _rooms(request: Request) -> CheckRooms:
    found = getattr(request.app.state, "network_check_rooms", None)
    if found is None:
        control = media(request)
        if control is None or (isinstance(control, FakeMedia) and control.fail):
            raise MediaError("no media server")
        found = (
            NoCheckRooms()
            if isinstance(control, FakeMedia)
            else LiveKitCheckRooms(load_media_settings())
        )
        request.app.state.network_check_rooms = found
    return cast(CheckRooms, found)


@router.post(
    "/interviews/{interview_id}/network-check/upload",
    dependencies=[Depends(rate_limited(UPLOADS_BY_IP))],
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "Random bytes, 4 MiB at most.",
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def measure_upload(
    interview_id: UUID, request: Request, response: Response, principal: InterviewSession
) -> UploadMeasured:
    """Counts what the desktop sends, so it can tell its upload speed. The body is never kept."""
    await enforce(request, response, UPLOADS_BY_INTERVIEW, str(interview_id))
    # The database is let go before the body is read: a slow upload must not hold a connection.
    async with get_db(request).tenant(principal.organization_id) as session:
        await _load_open(session, request, interview_id, principal)
    try:
        received = await count(request.stream())
    except UploadTooSlow as error:
        raise ProblemError(
            408, "upload-too-slow", "The upload took too long", "Send less, or check the network"
        ) from error
    return UploadMeasured(received_bytes=received.bytes, duration_ms=received.duration_ms)


@router.post(
    "/interviews/{interview_id}/network-check/room",
    dependencies=[Depends(rate_limited(ROOMS_BY_IP))],
)
async def open_network_room(
    interview_id: UUID, request: Request, response: Response, principal: InterviewSession
) -> NetworkRoom:
    """A short-lived room in which the desktop hears its own test tone through our media server."""
    await enforce(request, response, ROOMS_BY_INTERVIEW, str(interview_id))
    async with get_db(request).tenant(principal.organization_id) as session:
        await _load_open(session, request, interview_id, principal)
    try:
        room = await _rooms(request).open(interview_id)
    except MediaError as error:
        raise ProblemError(
            503, "media-unavailable", "The voice service isn't available; try again"
        ) from error
    return NetworkRoom(
        livekit_url=room.url,
        sender_token=room.sender_token,
        receiver_token=room.receiver_token,
        expires_at=room.expires_at,
    )
