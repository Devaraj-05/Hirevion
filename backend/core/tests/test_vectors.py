"""A vector and its model (audit Q100, ADR-0134): two models are never compared."""

from types import SimpleNamespace

import pytest

from hirevion_core.ai.settings import AiSettings
from hirevion_core.ai.vectors import (
    UNKNOWN_MODEL,
    Similarity,
    StoredVector,
    compare,
    configured,
    keep,
    stored,
)


def test_two_vectors_of_one_model_are_compared() -> None:
    same = compare(StoredVector([1.0, 0.0], "a"), StoredVector([2.0, 0.0], "a"))
    half = compare(StoredVector([1.0, 0.0], "a"), StoredVector([1.0, 1.0], "a"))
    assert same == Similarity(1.0, "a")
    assert half is not None and half.value == pytest.approx(0.7071)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (StoredVector([1.0, 0.0], "a"), StoredVector([1.0, 0.0], "b")),
        (StoredVector([1.0, 0.0], "a"), StoredVector([1.0, 0.0, 0.0], "a")),
        # Not even two of them: they may come from two models.
        (StoredVector([1.0, 0.0], UNKNOWN_MODEL), StoredVector([1.0, 0.0], UNKNOWN_MODEL)),
        (StoredVector([1.0, 0.0], "a"), None),
        (None, None),
        (StoredVector([], "a"), StoredVector([], "a")),
        (StoredVector([0.0, 0.0], "a"), StoredVector([1.0, 0.0], "a")),
    ],
)
def test_what_cant_be_compared_gives_no_figure(
    one: StoredVector | None, other: StoredVector | None
) -> None:
    assert compare(one, other) is None


def test_a_row_keeps_the_model_and_the_length_with_the_vector() -> None:
    row = SimpleNamespace(embedding=None, embedding_model=None, embedding_dimensions=None)
    assert stored(row) is None
    keep(row, StoredVector([0.5, 0.5], "a"))
    assert (row.embedding_model, row.embedding_dimensions) == ("a", 2)
    assert stored(row) == StoredVector([0.5, 0.5], "a")
    keep(row, None)
    assert (row.embedding, row.embedding_model, row.embedding_dimensions) == (None, None, None)


def test_the_configured_model_is_the_one_the_calls_go_to() -> None:
    assert configured(AiSettings(profile="mock")) == ("mock-embedding", 1536)
    settings = AiSettings(profile="production", embedding_model="vendor-large")
    assert configured(settings)[0] == "vendor-large"
    for provider, field in (
        ("openrouter", "openrouter_embedding_model"),
        ("nemotron", "nemotron_embedding_model"),
        ("gemini", "embedding_model"),
    ):
        chosen = AiSettings(profile="dev", embedding_provider=provider, **{field: "chosen"})
        assert configured(chosen)[0] == "chosen"
