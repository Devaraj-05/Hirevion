"""Starts the test's own containers, sends the voice over each bad connection and scores it."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import socket
import subprocess
import time
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from livekit import api, rtc

from hv_netcheck import cases
from hv_netcheck.cases import Case
from hv_netcheck.voice import RATE, Score, Sound, score, speech

HERE = Path(__file__).resolve().parents[1]
NAME = "hv-audit-net"
MEDIA, GATEWAY, SINK = f"{NAME}-livekit", f"{NAME}-gw", f"{NAME}-sink"
FRONT, BACK = f"{NAME}-front", f"{NAME}-back"
IMAGE = f"{NAME}-gw"
# The build the local stack runs (infrastructure/local/compose.yaml).
LIVEKIT = (
    "livekit/livekit-server:latest"
    "@sha256:6fd3b7088874c4d119160dd688798dfec852bc014786d392caad15f6f63912a3"
)
# Away from the local stack's LiveKit (7880-7882), which this test never touches.
SIGNAL_PORT, UDP_PORT, SINK_PORT = 17980, 17982, 17984
NO_STUN_PORT = 17986
VOICE_SECONDS = 18
FRAME = RATE // 100
OUTAGE_AT = 6
UPLOADS_AT_ONCE = 2
"""The camera and the screen recording."""


class Failed(RuntimeError):
    """The test couldn't be set up; the message says which command failed."""


def docker(*args: str, check: bool = True) -> str:
    done = subprocess.run(  # noqa: S603 (fixed arguments)
        ["docker", *args],  # noqa: S607
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    if check and done.returncode:
        raise Failed(f"docker {' '.join(args[:3])}: {done.stderr.strip()[-400:]}")
    return done.stdout.strip()


def own_address() -> str:
    """This computer's address on its network. WebRTC sends from there, and Windows won't let it
    send from there to 127.0.0.1. Nothing is sent to find it: connecting a UDP socket only looks
    the route up."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
        except OSError as error:
            raise Failed("this computer isn't on any network, not even a local one") from error
        return str(probe.getsockname()[0])


class Net:
    """One media server, one upload target, and the router between them and this computer."""

    def __init__(self) -> None:
        self.key, self.secret = "netcheck", secrets.token_hex(24)
        self.up = self.down = ""

    def start(self) -> None:
        self.stop()
        docker("build", "-q", "-t", IMAGE, str(HERE))
        docker("network", "create", FRONT)
        # Internal, so the ports below are published on the front one.
        docker("network", "create", "--internal", BACK)
        here = own_address()
        config = json.dumps(
            {
                "port": SIGNAL_PORT,
                "rtc": {
                    "udp_port": UDP_PORT,
                    "node_ip": here,
                    "use_external_ip": False,
                    # Without one it would send people to a public server to learn their address.
                    # Nothing answers there, and nothing must: WebRTC takes everything from its
                    # STUN server's address for an answer to that, and drops the call's packets.
                    "stun_servers": [f"127.0.0.1:{NO_STUN_PORT}"],
                },
                "keys": {self.key: self.secret},
                "logging": {"level": "warn"},
            }
        )
        docker(
            "run", "-d", "--name", MEDIA, "--network", BACK, "-e", f"LIVEKIT_CONFIG={config}",
            LIVEKIT,
        )  # fmt: skip
        docker("run", "-d", "--name", SINK, "--network", BACK, IMAGE, "sink", str(SINK_PORT))
        docker(
            "create", "--name", GATEWAY, "--network", FRONT, "--cap-add", "NET_ADMIN",
            "-p", f"127.0.0.1:{SIGNAL_PORT}:{SIGNAL_PORT}",
            "-p", f"{here}:{UDP_PORT}:{UDP_PORT}/udp",
            "-p", f"127.0.0.1:{SINK_PORT}:{SINK_PORT}",
            IMAGE, "forward", MEDIA, str(SIGNAL_PORT), str(UDP_PORT), SINK, str(SINK_PORT),
        )  # fmt: skip
        docker("network", "connect", BACK, GATEWAY)
        docker("start", GATEWAY)
        self._wait_ready()
        # Which of the router's two cards leads to the server (up) and which to people (down).
        cards = {}
        for name in (FRONT, BACK):
            form = f'{{{{(index .NetworkSettings.Networks "{name}").IPAddress}}}}'
            cards[name] = docker("inspect", "-f", form, GATEWAY)
        for line in docker("exec", GATEWAY, "ip", "-o", "-4", "addr").splitlines():
            card, address = line.split()[1], line.split()[3].split("/")[0]
            if address == cards[FRONT]:
                self.down = card
            elif address == cards[BACK]:
                self.up = card
        if not (self.up and self.down):
            raise Failed("the router's network cards weren't found")

    def _wait_ready(self) -> None:
        for name in (GATEWAY, SINK):
            for _ in range(60):
                if "ready" in docker("logs", name):
                    break
                time.sleep(0.5)
            else:
                raise Failed(f"{name} didn't start: {docker('logs', name)[-300:]}")

    def stop(self) -> None:
        """Removes only what this test made, by its own names."""
        for name in (GATEWAY, SINK, MEDIA):
            docker("rm", "-f", name, check=False)
        for name in (FRONT, BACK):
            docker("network", "rm", name, check=False)

    def shape(self, card: str, settings: str) -> None:
        docker("exec", GATEWAY, "tc", "qdisc", "del", "dev", card, "root", check=False)
        if settings:
            docker(
                "exec", GATEWAY, "tc", "qdisc", "add", "dev", card, "root", "netem",
                *settings.split(),
            )  # fmt: skip

    def clear(self) -> None:
        for card in (self.up, self.down):
            self.shape(card, "")

    def uploaded(self) -> int:
        return int(docker("exec", SINK, "cat", "/tmp/received") or 0)  # noqa: S108

    def token(self, identity: str, room: str) -> str:
        grants = api.VideoGrants(room_join=True, room=room)
        made = api.AccessToken(self.key, self.secret).with_identity(identity).with_grants(grants)
        return made.to_jwt()


class Bucket:
    """The app's token bucket (`crates/uploader/src/bandwidth.rs`), for this test's uploads."""

    def __init__(self, kbps: int | None) -> None:
        self.rate = None if kbps is None else kbps * 1_000 / 8
        self.burst = 0.0 if self.rate is None else max(self.rate / 4, cases.MIN_BURST)
        self.tokens, self.last = self.burst, time.perf_counter()

    @property
    def piece(self) -> int:
        if self.rate is None:
            return 65_536
        return int(max(self.rate / cases.PIECES_PER_SECOND, cases.MIN_PIECE))

    async def take(self, size: int) -> None:
        if self.rate is None:
            return
        now = time.perf_counter()
        self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate) - size
        self.last = now
        if self.tokens < 0:
            await asyncio.sleep(-self.tokens / self.rate)


async def _upload(bucket: Bucket) -> None:
    data = os.urandom(65_536)
    _, writer = await asyncio.open_connection("127.0.0.1", SINK_PORT)
    try:
        while True:
            size = bucket.piece
            await bucket.take(size)
            writer.write(data[:size])
            await writer.drain()
    finally:
        writer.transport.abort()


@dataclass(frozen=True, slots=True)
class Result:
    case: Case
    score: Score
    upload_kbps: int | None
    room_events: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "case": self.case.name,
            "about": self.case.about,
            "voice": self.case.voice,
            "connection": self.case.link.netem() or "perfect",
            "uploads": self.case.uploads,
            **self.score.as_dict(),
            "upload_kbps": self.upload_kbps,
            "room_events": list(self.room_events),
        }


async def run_case(net: Net, case: Case, sent: Sound) -> Result:
    room_name = f"{case.name}-{secrets.token_hex(3)}"
    url = f"ws://127.0.0.1:{SIGNAL_PORT}"
    speaker, listener = rtc.Room(), rtc.Room()
    heard: list[Sound] = []
    events: list[str] = []
    arriving = asyncio.Event()
    tasks: list[asyncio.Task[Any]] = []

    async def listen(track: rtc.Track) -> None:
        arriving.set()
        async for frame in rtc.AudioStream(track, sample_rate=RATE, num_channels=1):
            heard.append(np.frombuffer(frame.frame.data, dtype=np.int16).copy())

    @listener.on("track_subscribed")
    def _subscribed(track: rtc.Track, *_: Any) -> None:
        tasks.append(asyncio.ensure_future(listen(track)))

    for name in ("reconnecting", "reconnected", "disconnected"):
        listener.on(name, lambda *_, name=name: events.append(name))

    other = "candidate" if case.voice == "interviewer" else "interviewer"
    await listener.connect(url, net.token(other, room_name))
    await speaker.connect(url, net.token(case.voice, room_name))
    source = rtc.AudioSource(RATE, 1)
    track = rtc.LocalAudioTrack.create_audio_track("voice", source)
    await speaker.local_participant.publish_track(
        track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE)
    )
    uploads: list[asyncio.Task[Any]] = []
    try:
        await asyncio.wait_for(arriving.wait(), 20)
        await asyncio.sleep(0.5)
        card = net.down if case.voice == "interviewer" else net.up
        await asyncio.to_thread(net.shape, card, case.link.netem())
        if case.uploads != "none":
            limit = (case.link.rate_kbps or 0) if case.uploads == "limited" else None
            bucket = Bucket(None if limit is None else cases.upload_limit_kbps(limit))
            uploads = [asyncio.ensure_future(_upload(bucket)) for _ in range(UPLOADS_AT_ONCE)]
        # The line fills up before the voice starts, as it has in a running interview.
        await asyncio.sleep(3 if uploads else 1)
        before, began = await asyncio.to_thread(net.uploaded), time.perf_counter()
        first = len(heard)

        async def outage() -> None:
            await asyncio.sleep(OUTAGE_AT)
            await asyncio.to_thread(net.shape, card, "loss 100%")
            await asyncio.sleep(case.outage_s)
            await asyncio.to_thread(net.shape, card, case.link.netem())

        broken = asyncio.ensure_future(outage()) if case.outage_s else None
        for at in range(0, len(sent) - FRAME + 1, FRAME):
            piece = sent[at : at + FRAME].tobytes()
            await source.capture_frame(rtc.AudioFrame(piece, RATE, 1, FRAME))
        took = time.perf_counter() - began
        after = await asyncio.to_thread(net.uploaded)
        await asyncio.sleep(3)
        if broken is not None:
            await broken
    finally:
        for task in uploads:
            task.cancel()
        await asyncio.gather(*uploads, return_exceptions=True)
        await asyncio.to_thread(net.clear)
        ended = len(events)
        with suppress(Exception):
            await speaker.disconnect()
            await listener.disconnect()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    received = np.concatenate(heard[first:]) if heard[first:] else np.zeros(FRAME, np.int16)
    return Result(
        case=case,
        score=await asyncio.to_thread(score, sent, received),
        upload_kbps=round((after - before) * 8 / 1_000 / took) if case.uploads != "none" else None,
        room_events=tuple(events[:ended]),
    )


async def run(chosen: Sequence[Case]) -> list[Result]:
    sent = speech(VOICE_SECONDS)
    net = Net()
    results = []
    try:
        await asyncio.to_thread(net.start)
        for case in chosen:
            result = await run_case(net, case, sent)
            print(line(result), flush=True)
            results.append(result)
    finally:
        await asyncio.to_thread(net.stop)
    return results


def line(result: Result) -> str:
    s = result.score
    late = "never arrived" if s.delay_ms is None else f"{s.delay_ms:.0f} ms late"
    text = (
        f"{result.case.name:<16} {s.broken_percent:>5.1f}% broken, worst gap "
        f"{s.longest_broken_s:.2f} s, {late}"
    )
    if s.worst_delay_ms is not None:
        text += f" (at worst {s.worst_delay_ms:.0f})"
    if result.upload_kbps is not None:
        text += f", uploads {result.upload_kbps} kbps"
    return text


def write(results: Sequence[Result], folder: Path) -> Path:
    """The results as JSON, and as a table to paste into a document."""
    folder.mkdir(parents=True, exist_ok=True)
    at = datetime.now(UTC)
    path = folder / f"{at:%Y%m%d-%H%M%S}.json"
    rows = [result.as_dict() for result in results]
    body = {"made_at": at.isoformat(timespec="seconds"), "voice_seconds": VOICE_SECONDS}
    path.write_text(json.dumps({**body, "results": rows}, indent=2) + "\n", encoding="utf-8")
    table = [
        "| Case | Connection | Broken | Worst gap | Delay (worst) | Uploads |",
        "|---|---|---|---|---|---|",
    ]
    for result in results:
        s = result.score
        delay = "none arrived" if s.delay_ms is None else f"{s.delay_ms:.0f} ms"
        if s.worst_delay_ms is not None:
            delay += f" ({s.worst_delay_ms:.0f} ms)"
        uploads = "-" if result.upload_kbps is None else f"{result.upload_kbps} kbps"
        table.append(
            f"| {result.case.name} | {result.case.about} | {s.broken_percent:g}% | "
            f"{s.longest_broken_s:g} s | {delay} | {uploads} |"
        )
    path.with_suffix(".md").write_text("\n".join(table) + "\n", encoding="utf-8")
    return path
