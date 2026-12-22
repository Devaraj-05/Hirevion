"""The network check's server half (Q19, ADR-0110): the count keeps nothing, and the test room is
a room of its own that names no interview."""

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

import jwt
import pytest

from hirevion_core.desktop import network_check
from hirevion_core.desktop.network_check import (
    CHECK_ROOM_PREFIX,
    LiveKitCheckRooms,
    NoCheckRooms,
    UploadTooSlow,
    count,
)
from hirevion_core.interview_session.media import MediaError, MediaSettings, interview_of

KEY, SECRET = "devkey", "a-test-secret-that-is-long-enough-0123456789"


async def _pieces(*sizes: int, gap: float = 0.0) -> AsyncIterator[bytes]:
    for size in sizes:
        yield bytes(size)
        if gap:
            await asyncio.sleep(gap)


async def test_an_upload_is_counted_and_timed() -> None:
    received = await count(_pieces(1000, 0, 2000, 500, gap=0.02))
    assert received.bytes == 3500
    assert received.duration_ms >= 30


async def test_an_empty_upload_counts_as_nothing() -> None:
    assert (await count(_pieces())).bytes == 0


async def test_a_body_that_never_ends_is_cut_off() -> None:
    with pytest.raises(UploadTooSlow):
        await count(_pieces(*([10] * 50), gap=0.05), seconds=0.2)


def _settings(**values: str) -> MediaSettings:
    return MediaSettings(
        _env_file=None,  # type: ignore[call-arg]
        **{
            "livekit_url": "ws://127.0.0.1:1",
            "livekit_public_url": "wss://livekit.example.test",
            "livekit_api_key": KEY,
            "livekit_api_secret": SECRET,
            **values,
        },
    )


def test_one_token_only_speaks_and_the_other_only_listens() -> None:
    rooms = LiveKitCheckRooms(_settings())
    room = f"{CHECK_ROOM_PREFIX}{uuid4()}-abcd1234"

    def claims(speaks: bool) -> dict:
        return jwt.decode(rooms._token(room, speaks=speaks), SECRET, algorithms=["HS256"])

    sender, receiver = claims(True), claims(False)
    assert sender["video"]["canPublish"] is True
    assert sender["video"]["canPublishSources"] == ["microphone"]
    assert sender["video"]["canSubscribe"] is False
    assert receiver["video"]["canPublish"] is False
    assert receiver["video"]["canSubscribe"] is True
    for claim in (sender, receiver):
        assert claim["video"]["room"] == room
        assert claim["video"]["canPublishData"] is False
        assert not claim["video"].get("roomAdmin") and not claim["video"].get("roomCreate")
        assert claim["exp"] - claim["nbf"] <= network_check.CHECK_ROOM_TTL.total_seconds() + 1
    assert sender["sub"] != receiver["sub"]


def test_the_test_room_is_no_interviews_room() -> None:
    """LiveKit's webhooks for it must not touch an interview."""
    assert interview_of(f"{CHECK_ROOM_PREFIX}{uuid4()}-abcd1234") is None


async def test_a_media_server_that_is_down_is_said_plainly() -> None:
    with pytest.raises(MediaError):
        await LiveKitCheckRooms(_settings()).open(uuid4())


async def test_without_a_media_server_there_is_nothing_to_join() -> None:
    room = await NoCheckRooms().open(uuid4())
    assert (room.url, room.sender_token, room.receiver_token) == (None, None, None)
