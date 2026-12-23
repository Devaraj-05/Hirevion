"""A stored vector and what made it (C9, audit Q100; ADR-0134).

Two vectors say how close two texts are only when the same model made both, at the same length.
So a vector is never kept or passed on without its model, and `compare` answers nothing for two
vectors of different models: a figure from two models looks like any other, and means nothing."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from hirevion_core.ai.settings import AiSettings

UNKNOWN_MODEL = "unknown"
"""A vector kept before its model was written down, and which can't be told. It is compared with
nothing, not even with another of these, until it is made again."""


@dataclass(frozen=True, slots=True)
class StoredVector:
    values: list[float]
    model: str

    @property
    def dimensions(self) -> int:
        return len(self.values)


@dataclass(frozen=True, slots=True)
class Similarity:
    """The cosine of two vectors, and the model that made both."""

    value: float
    model: str


def comparable(a: StoredVector | None, b: StoredVector | None) -> bool:
    return (
        a is not None
        and b is not None
        and a.model == b.model != UNKNOWN_MODEL
        and a.dimensions == b.dimensions > 0
    )


def cosine(a: Sequence[float], b: Sequence[float]) -> float | None:
    """None when either has no direction."""
    dot = sum(float(x) * float(y) for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(float(x) ** 2 for x in a)) * math.sqrt(sum(float(y) ** 2 for y in b))
    return round(dot / norm, 4) if norm else None


def compare(a: StoredVector | None, b: StoredVector | None) -> Similarity | None:
    """How close the two are, or None when they can't be compared."""
    if a is None or b is None or not comparable(a, b):
        return None
    value = cosine(a.values, b.values)
    return None if value is None else Similarity(value, a.model)


def stored(row: Any) -> StoredVector | None:
    """The vector a document, a candidate or a job keeps, with its model."""
    if row.embedding is None:
        return None
    return StoredVector([float(x) for x in row.embedding], str(row.embedding_model))


def keep(row: Any, vector: StoredVector | None) -> None:
    """Puts `vector` on a document, a candidate or a job. The three columns change together: the
    database refuses a vector whose model or length isn't written down."""
    row.embedding = None if vector is None else vector.values
    row.embedding_model = None if vector is None else vector.model
    row.embedding_dimensions = None if vector is None else vector.dimensions


def configured(settings: AiSettings) -> tuple[str, int]:
    """The model and the length every new vector gets, as `build_ai` routes them."""
    if settings.profile == "mock":
        return "mock-embedding", settings.embedding_dimensions
    provider = "openai" if settings.profile == "production" else settings.embedding_provider
    model = {
        "openrouter": settings.openrouter_embedding_model,
        "nemotron": settings.nemotron_embedding_model,
    }.get(provider, settings.embedding_model)
    return model, settings.embedding_dimensions
