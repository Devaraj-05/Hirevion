"""One simulated candidate's part in a load test (`hv load-interviews`, audit Q154): which
interview they take, for how long, and whether they drop out on the way. The run writes the parts
to a file, and the processes that play the candidates read them."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from .client import DesktopClient


@dataclass(frozen=True, slots=True)
class Part:
    interview: str
    organization: str
    email: str
    password: str
    seed: int
    after: float
    """Seconds until they press Start."""
    seconds: float
    """How long they answer questions; then they ask to stop, and say goodbye."""
    drops: bool = False
    """They lose the connection once, and come back."""
    patience: float = 60.0
    """How long they wait for the interviewer to say something."""


def write_parts(path: Path, parts: Iterable[Part]) -> None:
    path.write_text(json.dumps([asdict(part) for part in parts]), encoding="utf-8")


def read_parts(path: Path) -> list[Part]:
    return [Part(**one) for one in json.loads(path.read_text(encoding="utf-8"))]


@dataclass(frozen=True, slots=True)
class Started:
    livekit_url: str
    token: str
    system_check: str
    consent: str


async def begin(desktop: DesktopClient, part: Part) -> Started:
    """From the sign-in to the start, with every call the desktop app makes on the way."""
    await desktop.login(part.email, part.password)
    briefing = await desktop.briefing(part.interview)
    check = await desktop.system_check(part.interview, briefing["mandatory_checks"])
    consent = await desktop.consent(part.interview, briefing["notice"])
    return await start(desktop, part, str(check["id"]), str(consent["id"]))


async def start(desktop: DesktopClient, part: Part, check: str, consent: str) -> Started:
    """Starts the interview, or goes on with it after a lost connection."""
    answer = await desktop.start(part.interview, check, consent)
    return Started(
        str(answer.get("livekit_url") or ""),
        str(answer.get("participant_token") or ""),
        check,
        consent,
    )
