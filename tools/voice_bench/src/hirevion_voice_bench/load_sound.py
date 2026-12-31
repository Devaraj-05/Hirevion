"""The made-up voices of `hv load-interviews` (audit Q154): sound that voice detection takes for
speech, with every word marked in the sound itself.

A candidate's words carry two faint high tones that say which sentence and which word they are.
The recogniser's stand-in reads those tones out of the audio that reached it, so it can only
write down what really went through the microphone track, LiveKit, the interviewer and its
connection: a lost second of sound is a lost word, as it would be with a real recogniser.

No recording of a person is needed, and nothing here says how well a real vendor hears."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cache

import numpy as np
from numpy.typing import NDArray

from .audio import Samples

Wave = NDArray[np.float64]

ANSWERS = 30
STOP, CONFIRM = ANSWERS, ANSWERS + 1
"""The sentences that end an interview: the wish to stop, and the yes to "are you sure?"."""
WORDS_MOST = 16
_THINGS = (
    "timeouts", "retries", "indexes", "backups", "queues", "caches", "locks", "batches",
    "migrations", "partitions", "alerts", "dashboards", "replicas", "sessions", "webhooks",
    "schedulers", "workers", "pipelines", "exports", "imports", "reports", "invoices", "ledgers",
    "tokens", "uploads", "streams", "snapshots", "rollouts", "budgets", "quotas",
)  # fmt: skip

# The marks: one of 32 tones for the sentence, one of 16 for the word. Above the voice's own
# harmonics and below what a recogniser's 16 kHz can carry.
SENTENCE_HZ = tuple(3_000 + 50 * n for n in range(32))
WORD_HZ = tuple(4_800 + 100 * n for n in range(WORDS_MOST))
MARK_LEVEL = 0.22
"""How loud the marks are against the voice."""
MARK_CLEAR = 6.0
"""How far a tone must stand above the others to count."""

HEARING_RATE = 16_000
_WINDOW = HEARING_RATE // 10
_HOP = HEARING_RATE // 20

CHARACTERS_PER_SECOND = 15.0
"""How fast the interviewer speaks."""

LOUDNESS = 5_000.0
VOWELS = (
    (700, 1200, 2300), (300, 2100, 2400), (350, 800, 2300), (500, 1700, 2400), (450, 900, 2400),
)  # fmt: skip


def sentence(number: int) -> str:
    """The words a candidate says as their answer `number`; each answer has words of its own."""
    if number == STOP:
        return "I would like to stop the interview now, please."
    if number == CONFIRM:
        return "Yes, I want to stop."
    if not 0 <= number < ANSWERS:
        raise ValueError(f"there are {ANSWERS} answers")
    first, second = _THINGS[number], _THINGS[(number + 11) % ANSWERS]
    return (
        f"With Python and PostgreSQL I measured {first} first, then fixed {second}, "
        "because Redis hid them."
    )


def spoken_seconds(text: str) -> float:
    """How long the interviewer takes to say `text`."""
    return max(0.4, len(text.strip()) / CHARACTERS_PER_SECOND)


def _syllable(rng: np.random.Generator, seconds: float, rate: int) -> Wave:
    """One stretch of voice: a moving pitch under the resonances of vowels."""
    n = int(seconds * rate)
    t = np.linspace(0.0, 1.0, n)
    pitch = np.interp(t, (0.0, 0.5, 1.0), rng.uniform(95.0, 210.0, 3))
    phase = 2 * np.pi * np.cumsum(pitch) / rate
    start, end = (np.array(VOWELS[i], dtype=float) for i in rng.integers(0, len(VOWELS), 2))
    wave: Wave = np.zeros(n)
    for harmonic in range(1, 26):
        frequency = harmonic * pitch
        level: Wave = np.zeros(n)
        for low, high, weight in zip(start, end, (1.0, 0.6, 0.3), strict=True):
            level += weight * np.exp(-(((frequency - low - (high - low) * t) / 160.0) ** 2))
        wave += (level + 0.02) * np.sin(harmonic * phase) * (frequency < 2_600)
    wave *= _edges(n, rate)
    loudest = float(np.sqrt((wave**2).mean())) or 1.0
    return wave * (LOUDNESS / loudest)


def _edges(n: int, rate: int) -> Wave:
    """Fades in and out, so that nothing clicks."""
    at = np.arange(n)
    fade: Wave = np.minimum(1.0, np.minimum(at / (0.015 * rate), (n - at) / (0.03 * rate)))
    return fade


def _whole(parts: Sequence[Wave]) -> Samples:
    return np.clip(np.concatenate(parts), -32_000, 32_000).astype(np.int16)


@cache
def words_of(number: int, rate: int) -> tuple[Samples, ...]:
    """The sound of each word of `sentence(number)`, with the short gap after it."""
    rng = np.random.default_rng(1_000 + number)
    out = []
    for place in range(len(sentence(number).split())):
        voice = _syllable(rng, float(rng.uniform(0.26, 0.34)), rate)
        t = np.arange(len(voice)) / rate
        marks = np.sin(2 * np.pi * SENTENCE_HZ[number] * t)
        marks += np.sin(2 * np.pi * WORD_HZ[place] * t)
        voice += marks * _edges(len(voice), rate) * LOUDNESS * MARK_LEVEL * np.sqrt(2)
        out.append(_whole([voice, np.zeros(int(rng.uniform(0.04, 0.08) * rate))]))
    return tuple(out)


@cache
def voice_loop(rate: int, seconds: int = 60, seed: int = 7) -> Samples:
    """The interviewer's voice saying nothing in particular; each reply takes a piece of it."""
    rng = np.random.default_rng(seed)
    parts: list[Wave] = []
    length = 0
    while length < seconds * rate:
        parts.append(_syllable(rng, float(rng.uniform(0.14, 0.3)), rate))
        parts.append(np.zeros(int(rng.uniform(0.02, 0.07) * rate)))
        length += len(parts[-2]) + len(parts[-1])
    return _whole(parts)[: seconds * rate]


@dataclass(frozen=True, slots=True)
class HeardWord:
    sentence: int
    place: int
    start: float
    end: float
    """Seconds of the audio received so far."""

    @property
    def text(self) -> str:
        return sentence(self.sentence).split()[self.place]


@dataclass
class Ears:
    """Reads the marked words out of 16 kHz audio as it arrives."""

    seconds: float = 0.0
    _rest: Samples = field(default_factory=lambda: np.zeros(0, dtype=np.int16))
    _open: tuple[int, int] | None = None
    _since: float = 0.0
    _windows: int = 0

    def feed(self, samples: Samples) -> list[HeardWord]:
        """The words that ended in what has arrived; the one still being said isn't among them."""
        self._rest = np.concatenate([self._rest, samples])
        done: list[HeardWord] = []
        while len(self._rest) >= _WINDOW:
            code = _mark(self._rest[:_WINDOW])
            if code != self._open:
                done += self._close()
                self._open, self._since, self._windows = code, self.seconds, 0
            self._windows += 1
            self._rest = self._rest[_HOP:]
            self.seconds += _HOP / HEARING_RATE
        return done

    @property
    def silent_since(self) -> float | None:
        """How long nothing has been said, in seconds; None while a word is being said."""
        return None if self._open is not None else self.seconds - self._since

    def _close(self) -> list[HeardWord]:
        # One window alone can be the seam between two words.
        if self._open is None or self._windows < 2:
            return []
        return [HeardWord(*self._open, self._since, self.seconds + _HOP / HEARING_RATE)]


_HANN = np.hanning(_WINDOW)
_BINS = HEARING_RATE / _WINDOW


def _mark(window: Samples) -> tuple[int, int] | None:
    """Which word a tenth of a second of sound belongs to; None for silence or another sound."""
    spectrum = np.abs(np.fft.rfft(window * _HANN))
    found = []
    for tones in (SENTENCE_HZ, WORD_HZ):
        levels = spectrum[[round(hz / _BINS) for hz in tones]]
        best = int(levels.argmax())
        if levels[best] < 1_000 or levels[best] < MARK_CLEAR * float(np.median(levels)):
            return None
        found.append(best)
    number, place = found
    return (number, place) if place < len(sentence(number).split()) else None
