"""A made-up voice to send, and a score for what arrived.

The voice is generated, so no recording of a person is needed: syllables with a moving pitch and
the resonances of vowels, which the speech codec treats as speech. It is the same on every run.

The score looks for each quarter second of the sent voice in the received sound. A piece that
can't be found, or comes back too distorted, counts as broken: that is what a listener hears as a
missing or garbled word.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

RATE = 48_000
Sound = npt.NDArray[np.int16]
Wave = npt.NDArray[np.float64]

# The first three resonances of five vowels, in Hz.
VOWELS = (
    (700, 1200, 2600),
    (300, 2300, 3000),
    (350, 800, 2300),
    (500, 1700, 2500),
    (450, 900, 2400),
)
LOUDNESS = 5_000.0


def speech(seconds: float, seed: int = 7) -> Sound:
    """A voice saying nothing in particular for `seconds`."""
    rng = np.random.default_rng(seed)
    out: list[Wave] = []
    length = 0
    while length < seconds * RATE:
        syllable = _syllable(rng)
        # A short gap after most syllables, a longer one now and then, as between words.
        gap = rng.uniform(0.25, 0.4) if rng.random() < 0.12 else rng.uniform(0.02, 0.07)
        out += [syllable, np.zeros(int(gap * RATE))]
        length += len(syllable) + len(out[-1])
    joined: Wave = np.concatenate(out)[: int(seconds * RATE)]
    return np.clip(joined, -32_000, 32_000).astype(np.int16)


def _syllable(rng: np.random.Generator) -> Wave:
    n = int(rng.uniform(0.14, 0.3) * RATE)
    t = np.linspace(0.0, 1.0, n)
    pitch = np.interp(t, (0.0, 0.5, 1.0), rng.uniform(95.0, 210.0, 3))
    phase = 2 * np.pi * np.cumsum(pitch) / RATE
    start, end = (np.array(VOWELS[i], dtype=float) for i in rng.integers(0, len(VOWELS), 2))
    wave: Wave = np.zeros(n)
    for harmonic in range(1, 36):
        frequency = harmonic * pitch
        level: Wave = np.zeros(n)
        for low, high, weight in zip(start, end, (1.0, 0.6, 0.3), strict=True):
            centre = low + (high - low) * t
            level += weight * np.exp(-(((frequency - centre) / 160.0) ** 2))
        wave += (level + 0.02) * np.sin(harmonic * phase) * (frequency < 3_800)
    envelope = np.minimum(1.0, np.minimum(t * n / (0.015 * RATE), (1 - t) * n / (0.04 * RATE)))
    wave = wave * envelope + rng.normal(0.0, 0.01, n) * envelope
    loudest = float(np.sqrt((wave**2).mean())) or 1.0
    return wave * (LOUDNESS / loudest)


@dataclass(frozen=True, slots=True)
class Score:
    pieces: int
    """Pieces of the sent voice that carried speech."""
    broken_percent: float
    longest_broken_s: float
    delay_ms: float | None
    """How late the voice arrived, in the middle and at its worst; None when nothing did."""
    worst_delay_ms: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "pieces": self.pieces,
            "broken_percent": self.broken_percent,
            "longest_broken_s": self.longest_broken_s,
            "delay_ms": self.delay_ms,
            "worst_delay_ms": self.worst_delay_ms,
        }


LOW_RATE = 8_000
PIECE = LOW_RATE // 4
STEP = PIECE // 2
SPOKEN = 250.0
"""Quieter pieces than this are the gaps between words, and aren't scored."""
ALIKE = 0.6
"""Correlation below which a piece is broken. A healthy connection stays above 0.8 after the
codec; the audit of 2026-12-22 chose the same line."""
SEARCH_S = 8


def _low(sound: Sound) -> Wave:
    step = RATE // LOW_RATE
    whole = sound[: len(sound) // step * step].astype(np.float64)
    low: Wave = whole.reshape(-1, step).mean(axis=1)
    return low


def score(sent: Sound, received: Sound) -> Score:
    """How much of `sent` is in `received`, whose first sample is the moment sending began."""
    said = _low(sent)
    heard = np.concatenate([_low(received), np.zeros(LOW_RATE)])
    energy = np.concatenate([[0.0], np.cumsum(heard**2)])
    size = 1 << int(np.ceil(np.log2(len(heard) + PIECE)))
    spectrum = np.fft.rfft(heard, size)
    pieces = broken = run = longest = 0
    delays: list[float] = []
    for at in range(0, len(said) - PIECE, STEP):
        piece = said[at : at + PIECE]
        if np.sqrt((piece**2).mean()) < SPOKEN:
            continue
        pieces += 1
        piece = piece - piece.mean()
        last = min(len(heard) - PIECE, at + SEARCH_S * LOW_RATE)
        best, where = 0.0, 0
        if last > at:
            match = np.fft.irfft(spectrum * np.conj(np.fft.rfft(piece, size)), size)[at:last]
            around = energy[at + PIECE : last + PIECE] - energy[at:last]
            alike = match / (np.sqrt(around * (piece**2).sum()) + 1e3)
            where = int(np.argmax(alike))
            best = float(alike[where])
        if best < ALIKE:
            broken += 1
            run += 1
            longest = max(longest, run)
        else:
            run = 0
            delays.append(where * 1_000 / LOW_RATE)
    return Score(
        pieces=pieces,
        broken_percent=round(100 * broken / max(1, pieces), 1),
        # Neighbouring pieces overlap by half.
        longest_broken_s=round((longest + 1) * STEP / LOW_RATE, 2) if longest else 0.0,
        delay_ms=round(float(np.median(delays))) if delays else None,
        worst_delay_ms=round(float(np.percentile(delays, 95))) if delays else None,
    )
