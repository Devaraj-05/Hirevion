"""How long the vendors take, as the live run of 2026-11-15 measured it (ADR-0005): what the
simulated reply path (`simulate.py`) and the load test of interviews at once draw from."""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Delays:
    """One answer's vendors, in seconds."""

    transcript: float
    """From the last word to the final transcript."""
    connection: float
    """A new connection to the AI vendor: three round trips."""
    analysis: float
    follow_up: float | None
    """None when the answer gets no follow-up in the model's words."""


def draw(rng: random.Random) -> Delays:
    """As the live run of 2026-11-15 went: one transcript in ten took 4 to 8 seconds, the rest
    about 0.6; an analysis took about a second. One AI call in twenty stalls."""

    def model(median: float) -> float:
        return rng.uniform(4, 9) if rng.random() < 0.05 else rng.lognormvariate(0, 0.35) * median

    return Delays(
        transcript=rng.uniform(4, 8) if rng.random() < 0.10 else max(0.25, rng.gauss(0.6, 0.12)),
        connection=rng.uniform(0.5, 1.0),
        analysis=model(1.0),
        follow_up=model(0.8) if rng.random() < 0.5 else None,
    )
