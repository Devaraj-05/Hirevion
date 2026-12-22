"""The connections the voice is tried on, and the app's own limit on uploads."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

# The app's rules for uploads beside a call (`ai-interviewer-desktop/src/interview/
# upload-limit.ts` and `crates/uploader/src/bandwidth.rs`); the tests compare them.
SHARE = 0.6
VOICE_KBPS = 130
LIVE_VIDEO_KBPS = 660
FLOOR_LEAST_KBPS = 64
FLOOR_MOST_KBPS = 250
FLOOR_SHARE = 0.05
PIECES_PER_SECOND = 20
MIN_PIECE = 2 * 1024
MIN_BURST = 4 * 1024


def upload_limit_kbps(measured_kbps: float) -> int:
    """What the recordings may use on a connection measured at this upload speed."""
    floor = round(min(FLOOR_MOST_KBPS, max(FLOOR_LEAST_KBPS, measured_kbps * FLOOR_SHARE)))
    return max(floor, round(measured_kbps * SHARE - VOICE_KBPS - LIVE_VIDEO_KBPS))


@dataclass(frozen=True, slots=True)
class Link:
    """One direction of a connection."""

    delay_ms: int = 0
    jitter_ms: int = 0
    loss_percent: float = 0
    rate_kbps: int | None = None
    queue_packets: int = 1_000
    """What the router holds before it drops: small on a slow line, or the wait never ends."""

    def netem(self) -> str:
        """The `tc netem` settings for it; empty for a perfect one."""
        parts: list[str] = []
        if self.delay_ms:
            parts.append(
                f"delay {self.delay_ms}ms" + (f" {self.jitter_ms}ms" * bool(self.jitter_ms))
            )
        if self.loss_percent:
            parts.append(f"loss {self.loss_percent:g}%")
        if self.rate_kbps:
            parts.append(f"rate {self.rate_kbps}kbit")
        if parts:
            parts.append(f"limit {self.queue_packets}")
        return " ".join(parts)


@dataclass(frozen=True, slots=True)
class Case:
    name: str
    about: str
    voice: Literal["interviewer", "candidate"]
    """Whose voice crosses the bad connection: the interviewer's on its way to the candidate,
    or the candidate's on its way out, where the recordings go too."""
    link: Link = field(default_factory=Link)
    outage_s: float = 0
    """The connection dies this long, six seconds in."""
    uploads: Literal["none", "full_speed", "limited"] = "none"


def _uplink(mbps: int) -> Link:
    # Half a second of queue, as in a common home router.
    return Link(delay_ms=20, rate_kbps=mbps * 1_000, queue_packets=round(mbps * 1_000 / 24))


def _beside_uploads(mbps: int, note: str) -> tuple[Case, ...]:
    link = _uplink(mbps)
    limit = upload_limit_kbps(mbps * 1_000)
    return (
        Case(f"up-{mbps}-voice", f"{mbps} Mbps upload ({note}), voice alone", "candidate", link),
        Case(
            f"up-{mbps}-full-speed",
            f"{mbps} Mbps upload, recordings uploading as fast as they can",
            "candidate",
            link,
            uploads="full_speed",
        ),
        Case(
            f"up-{mbps}-limited",
            f"{mbps} Mbps upload, recordings held to {limit} kbps as the app does",
            "candidate",
            link,
            uploads="limited",
        ),
    )


CASES: tuple[Case, ...] = (
    Case("control", "a perfect connection", "interviewer"),
    Case(
        "typical",
        "Wi-Fi or 4G: 80 ms, 20 ms jitter, 1% lost",
        "interviewer",
        Link(delay_ms=80, jitter_ms=20, loss_percent=1),
    ),
    Case(
        "poor",
        "a weak signal: 300 ms, 80 ms jitter, 5% lost",
        "interviewer",
        Link(delay_ms=300, jitter_ms=80, loss_percent=5),
    ),
    Case(
        "bad",
        "200 ms, 60 ms jitter, 10% lost",
        "interviewer",
        Link(delay_ms=200, jitter_ms=60, loss_percent=10),
    ),
    Case(
        "very-bad",
        "150 ms, 50 ms jitter, 30% lost",
        "interviewer",
        Link(delay_ms=150, jitter_ms=50, loss_percent=30),
    ),
    Case(
        "cap-256",
        "256 kbps in all",
        "interviewer",
        Link(delay_ms=100, rate_kbps=256),
    ),
    Case(
        "cap-64",
        "64 kbps in all",
        "interviewer",
        Link(delay_ms=100, rate_kbps=64, queue_packets=50),
    ),
    Case(
        "cap-32",
        "32 kbps in all",
        "interviewer",
        Link(delay_ms=100, rate_kbps=32, queue_packets=50),
    ),
    Case("outage", "a good connection that dies for 5 seconds", "interviewer", outage_s=5),
    Case("up-control", "a perfect connection, the candidate's voice", "candidate"),
    *_beside_uploads(5, "the least the interview asks for"),
    *_beside_uploads(2, "less than it asks for"),
)
