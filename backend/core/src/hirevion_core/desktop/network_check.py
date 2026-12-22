"""The desktop's measured network check (Q19; ADR-0110): the server's half.

Two things can only be measured against our own services: how fast the candidate's computer can
upload, and whether sound really travels to the media server and back. Neither keeps anything:
the uploaded bytes are counted and dropped, and the media goes through a room of its own that
holds the desktop twice (one side speaks a test tone, the other hears it) and closes by itself.
"""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Protocol
from uuid import UUID

from hirevion_core.interview_session.media import MediaError, MediaSettings

UPLOAD_MAX_BYTES = 4 * 1_048_576
"""One measurement: two seconds at 16 Mbps, more than the check needs to tell slow from fast."""
UPLOAD_SECONDS = 20.0
"""A slower body than this is cut off: the desktop stops by itself long before."""

# Not `iv-`: LiveKit's webhooks for these rooms name no interview and are ignored
# (`media.interview_of`), and no agent is ever dispatched to them.
CHECK_ROOM_PREFIX = "net-"
CHECK_ROOM_TTL = timedelta(minutes=2)
_EMPTY_SECONDS = 20
_PARTICIPANTS = 2


class UploadTooSlow(Exception):
    """The body didn't arrive within `UPLOAD_SECONDS`."""


@dataclass(frozen=True, slots=True)
class Received:
    bytes: int
    duration_ms: int
    """From the first piece to the last: what the network took, without the request's own wait."""


async def count(body: AsyncIterator[bytes], *, seconds: float = UPLOAD_SECONDS) -> Received:
    """Counts an upload's bytes and lets them go. Nothing is kept, looked at or written."""
    total = 0
    first: float | None = None
    last = 0.0
    try:
        async with asyncio.timeout(seconds):
            async for piece in body:
                if not piece:
                    continue
                last = monotonic()
                first = last if first is None else first
                total += len(piece)
    except TimeoutError as error:
        raise UploadTooSlow(f"{total} bytes in {seconds:.0f} s") from error
    return Received(total, round((last - first) * 1000) if first is not None else 0)


@dataclass(frozen=True, slots=True)
class CheckRoom:
    """How the desktop joins its test room twice: once to speak, once to listen."""

    url: str | None
    """None when this server runs without a media server (the simulator, end-to-end tests)."""
    sender_token: str | None
    receiver_token: str | None
    expires_at: datetime


class CheckRooms(Protocol):
    async def open(self, interview_id: UUID) -> CheckRoom: ...


class NoCheckRooms:
    """Without a real media server there is no sound to send; the desktop skips that part."""

    async def open(self, interview_id: UUID) -> CheckRoom:
        return CheckRoom(None, None, None, datetime.now(UTC) + CHECK_ROOM_TTL)


class LiveKitCheckRooms:
    def __init__(self, settings: MediaSettings) -> None:
        self._settings = settings

    async def open(self, interview_id: UUID) -> CheckRoom:
        """A room nobody else can guess or join, with one token to speak and one to listen."""
        from livekit import api

        room = f"{CHECK_ROOM_PREFIX}{interview_id}-{secrets.token_hex(4)}"
        secret = self._settings.livekit_api_secret.get_secret_value()
        try:
            async with api.LiveKitAPI(
                self._settings.http_url, self._settings.livekit_api_key, secret
            ) as client:
                await client.room.create_room(
                    api.CreateRoomRequest(
                        name=room, empty_timeout=_EMPTY_SECONDS, max_participants=_PARTICIPANTS
                    )
                )
        except Exception as error:
            raise MediaError(f"couldn't create the test room {room}") from error
        return CheckRoom(
            self._settings.client_url,
            self._token(room, speaks=True),
            self._token(room, speaks=False),
            datetime.now(UTC) + CHECK_ROOM_TTL,
        )

    def _token(self, room: str, *, speaks: bool) -> str:
        from livekit import api

        grants = api.VideoGrants(
            room_join=True,
            room=room,
            room_create=False,
            room_list=False,
            room_record=False,
            room_admin=False,
            can_publish=speaks,
            can_subscribe=not speaks,
            can_publish_data=False,
            can_publish_sources=["microphone"] if speaks else [],
            can_update_own_metadata=False,
        )
        return (
            api.AccessToken(
                self._settings.livekit_api_key,
                self._settings.livekit_api_secret.get_secret_value(),
            )
            .with_identity("speaks" if speaks else "listens")
            .with_ttl(CHECK_ROOM_TTL)
            .with_grants(grants)
            .to_jwt()
        )
