"""The canonical embedding width and the strict write-boundary gate."""

from __future__ import annotations

import pytest

from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM, coerce_embedding


def test_default_embedding_dim_is_the_fleet_width() -> None:
    assert DEFAULT_EMBEDDING_DIM == 1024


def test_both_width_declarations_read_the_same_value() -> None:
    """A check that reads only one constant is not a check."""
    from session_buddy.reflection import embeddings

    assert embeddings.EMBEDDING_DIM == DEFAULT_EMBEDDING_DIM
    assert embeddings.OPENAI_EMBEDDING_DIM == DEFAULT_EMBEDDING_DIM


def test_coerce_embedding_accepts_a_matching_vector() -> None:
    vector = [0.1] * DEFAULT_EMBEDDING_DIM
    assert coerce_embedding(vector) == vector
    assert coerce_embedding(vector, DEFAULT_EMBEDDING_DIM) == vector


def test_coerce_embedding_raises_on_missing_vector() -> None:
    with pytest.raises(ValueError, match="embedding is missing"):
        coerce_embedding(None)


def test_coerce_embedding_raises_on_wrong_width() -> None:
    with pytest.raises(ValueError, match=f"expected {DEFAULT_EMBEDDING_DIM}"):
        coerce_embedding([0.1] * (DEFAULT_EMBEDDING_DIM - 1))
