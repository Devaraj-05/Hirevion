"""The slow-network test itself (Q21): the voice it sends, how it scores what arrives, and that
its idea of the app's upload limit is the app's own. No container is started here."""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path

import numpy as np
import pytest
from hv_netcheck import cases
from hv_netcheck.cases import CASES, Link, upload_limit_kbps
from hv_netcheck.gateway import Front
from hv_netcheck.voice import RATE, score, speech

ROOT = Path(__file__).resolve().parents[3]
DESKTOP = ROOT / "ai-interviewer-desktop"
VOICE = speech(8)


def test_the_voice_is_the_same_every_time_and_has_gaps_like_speech() -> None:
    assert len(VOICE) == 8 * RATE and np.array_equal(VOICE, speech(8))
    assert not np.array_equal(VOICE, speech(8, seed=8))
    loud = np.sqrt((VOICE[: 8 * RATE].astype(float).reshape(-1, RATE // 50) ** 2).mean(axis=1))
    assert 0.05 < float((loud < 50).mean()) < 0.5


def test_a_voice_that_arrives_whole_but_late_is_not_broken() -> None:
    late = np.concatenate([np.zeros(RATE * 240 // 1_000, np.int16), VOICE // 3])
    result = score(VOICE, late)
    assert result.pieces > 40 and result.broken_percent == 0 and result.longest_broken_s == 0
    assert result.delay_ms == pytest.approx(240, abs=2)
    assert result.worst_delay_ms == pytest.approx(240, abs=2)


def test_a_hole_in_the_voice_is_counted_with_its_length() -> None:
    holed = VOICE.copy()
    holed[3 * RATE : 5 * RATE] = 0
    result = score(VOICE, holed)
    assert 1.75 <= result.longest_broken_s <= 2.3
    assert 20 <= result.broken_percent <= 32


@pytest.mark.parametrize("received", [np.zeros(480, np.int16), np.zeros(8 * RATE, np.int16)])
def test_silence_is_entirely_broken(received: np.ndarray) -> None:  # type: ignore[type-arg]
    result = score(VOICE, received)
    assert result.broken_percent == 100 and result.delay_ms is None


def test_another_voice_is_not_mistaken_for_this_one() -> None:
    assert score(VOICE, speech(8, seed=99)).broken_percent > 90


def test_a_connection_is_written_the_way_tc_wants_it() -> None:
    assert Link().netem() == ""
    assert Link(delay_ms=80, jitter_ms=20, loss_percent=1).netem() == (
        "delay 80ms 20ms loss 1% limit 1000"
    )
    assert Link(delay_ms=20, rate_kbps=5_000, queue_packets=208).netem() == (
        "delay 20ms rate 5000kbit limit 208"
    )


def test_the_cases_compare_uploads_held_back_with_uploads_at_full_speed() -> None:
    assert len({case.name for case in CASES}) == len(CASES)
    pairs = {case.name: case for case in CASES if case.uploads != "none"}
    for mbps in (5, 2):
        limited, full = pairs[f"up-{mbps}-limited"], pairs[f"up-{mbps}-full-speed"]
        assert limited.link == full.link and limited.voice == full.voice == "candidate"


def test_the_upload_limit_is_the_apps_own() -> None:
    limiter = (DESKTOP / "src/interview/upload-limit.ts").read_text(encoding="utf-8")
    bucket = (DESKTOP / "src-tauri/crates/uploader/src/bandwidth.rs").read_text(encoding="utf-8")

    def number(source: str, name: str) -> float:
        found = re.search(
            rf"\b{name}\b(?::\s*\w+)?\s*[=:]\s*([\d_]+(?:\.\d+)?)(?: \* 1024)?", source
        )
        assert found, name
        value = float(found[1].replace("_", ""))
        return value * 1024 if "1024" in found[0] else value

    assert number(limiter, "SHARE") == cases.SHARE
    assert number(limiter, "VOICE_KBPS") == cases.VOICE_KBPS
    assert number(limiter, "LIVE_VIDEO_KBPS") == cases.LIVE_VIDEO_KBPS
    assert number(limiter, "least") == cases.FLOOR_LEAST_KBPS
    assert number(limiter, "most") == cases.FLOOR_MOST_KBPS
    assert number(limiter, "share") == cases.FLOOR_SHARE
    assert number(bucket, "PIECES_PER_SECOND") == cases.PIECES_PER_SECOND
    assert number(bucket, "MIN_PIECE") == cases.MIN_PIECE
    assert number(bucket, "MIN_BURST") == cases.MIN_BURST
    assert upload_limit_kbps(5_000) == 2_210 and upload_limit_kbps(2_000) == 410
    assert upload_limit_kbps(1_000) == 64


async def test_the_router_sends_each_answer_back_to_whoever_asked() -> None:
    class Echo(asyncio.DatagramProtocol):
        def connection_made(self, transport: asyncio.BaseTransport) -> None:
            assert isinstance(transport, asyncio.DatagramTransport)
            self.transport = transport

        def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
            self.transport.sendto(data.upper(), addr)

    class Client(asyncio.DatagramProtocol):
        def __init__(self) -> None:
            self.got: asyncio.Queue[bytes] = asyncio.Queue()

        def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
            self.got.put_nowait(data)

    loop = asyncio.get_running_loop()
    local = ("127.0.0.1", 0)
    echo, _ = await loop.create_datagram_endpoint(Echo, local_addr=local)
    target = echo.get_extra_info("sockname")
    front, _ = await loop.create_datagram_endpoint(
        lambda: Front(target[0], target[1]), local_addr=local
    )
    address = front.get_extra_info("sockname")
    clients = [await loop.create_datagram_endpoint(Client, remote_addr=address) for _ in range(2)]
    for word, (transport, _) in zip((b"one", b"two"), clients, strict=True):
        transport.sendto(word)
        transport.sendto(word)
    for word, (_, client) in zip((b"ONE", b"TWO"), clients, strict=True):
        assert [await asyncio.wait_for(client.got.get(), 5) for _ in range(2)] == [word, word]
    for transport in (front, echo, *(transport for transport, _ in clients)):
        transport.close()


async def test_the_tests_own_uploads_keep_to_the_limit() -> None:
    from hv_netcheck.bench import Bucket

    bucket = Bucket(4_000)
    began, sent = time.perf_counter(), 0
    while time.perf_counter() - began < 1:
        await bucket.take(bucket.piece)
        sent += bucket.piece
    # 500 kB a second, and at most the quarter second it may send at once.
    assert sent <= 500_000 * (time.perf_counter() - began) + 125_000 + bucket.piece
    assert Bucket(None).piece == 65_536
