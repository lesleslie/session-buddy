"""The reflection adapter refuses to store embedding-less rows.

When embeddings are enabled, a missing or wrong-width vector raises before
the INSERT and no row is written. A database with embeddings disabled is
still allowed to store NULL vectors (that is an explicit configuration).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from session_buddy.adapters.reflection_adapter_oneiric import (
    ReflectionDatabaseAdapterOneiric,
)
from session_buddy.adapters.settings import ReflectionAdapterSettings
from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM


@pytest.fixture
async def adapter(tmp_path: Path) -> Any:
    settings = ReflectionAdapterSettings(
        database_path=tmp_path / "strict.duckdb",
        enable_embeddings=True,
        enable_vss=False,
        enable_hnsw_index=False,
    )
    instance = ReflectionDatabaseAdapterOneiric(settings=settings)
    await instance.initialize()
    try:
        yield instance
    finally:
        await instance.aclose()


def _count(adapter: ReflectionDatabaseAdapterOneiric, table: str) -> int:
    return int(adapter.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


async def test_store_reflection_raises_when_embedding_is_missing(
    adapter: ReflectionDatabaseAdapterOneiric,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def missing(_text: str) -> None:
        return None

    monkeypatch.setattr(adapter, "_generate_embedding", missing)

    with pytest.raises(ValueError, match="embedding is missing"):
        await adapter.store_reflection("reflection without a vector")

    assert _count(adapter, "reflections_v2") == 0


async def test_store_reflection_raises_on_wrong_width(
    adapter: ReflectionDatabaseAdapterOneiric,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def wrong_width(_text: str) -> list[float]:
        return [0.1] * (DEFAULT_EMBEDDING_DIM - 1)

    monkeypatch.setattr(adapter, "_generate_embedding", wrong_width)

    with pytest.raises(ValueError, match="Embedding width mismatch"):
        await adapter.store_reflection("reflection with a bad vector")

    assert _count(adapter, "reflections_v2") == 0


async def test_store_reflection_raises_when_provider_returns_nothing(
    adapter: ReflectionDatabaseAdapterOneiric,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from session_buddy.reflection import embeddings

    async def no_provider(_text: str) -> None:
        return None

    monkeypatch.setattr(embeddings, "_try_http_embedding_providers", no_provider)

    with pytest.raises(ValueError, match="embedding is missing"):
        await adapter.store_reflection("reflection with no provider")

    assert _count(adapter, "reflections_v2") == 0


async def test_store_conversation_raises_when_embedding_is_missing(
    adapter: ReflectionDatabaseAdapterOneiric,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def missing(_text: str) -> None:
        return None

    monkeypatch.setattr(adapter, "_generate_embedding", missing)

    with pytest.raises(ValueError, match="embedding is missing"):
        await adapter.store_conversation("conversation without a vector")

    assert _count(adapter, "conversations_v2") == 0


async def test_store_conversation_raises_on_wrong_width(
    adapter: ReflectionDatabaseAdapterOneiric,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def wrong_width(_text: str) -> list[float]:
        return [0.1] * (DEFAULT_EMBEDDING_DIM + 1)

    monkeypatch.setattr(adapter, "_generate_embedding", wrong_width)

    with pytest.raises(ValueError, match="Embedding width mismatch"):
        await adapter.store_conversation("conversation with a bad vector")

    assert _count(adapter, "conversations_v2") == 0


async def test_store_reflection_keeps_a_valid_embedding(
    adapter: ReflectionDatabaseAdapterOneiric,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def valid(_text: str) -> list[float]:
        return [0.1] * DEFAULT_EMBEDDING_DIM

    monkeypatch.setattr(adapter, "_generate_embedding", valid)

    reflection_id = await adapter.store_reflection("reflection with a vector")

    row = adapter.conn.execute(
        "SELECT embedding IS NOT NULL FROM reflections_v2 WHERE id = ?",
        [reflection_id],
    ).fetchone()
    assert row == (True,)


async def test_enable_embeddings_false_stores_explicit_null_rows(
    tmp_path: Path,
) -> None:
    """The explicit disabled-embeddings configuration is the NULL escape hatch."""
    settings = ReflectionAdapterSettings(
        database_path=tmp_path / "disabled.duckdb",
        enable_embeddings=False,
        enable_vss=False,
        enable_hnsw_index=False,
    )
    disabled = ReflectionDatabaseAdapterOneiric(settings=settings)
    await disabled.initialize()
    try:
        await disabled.store_conversation("conversation without embeddings")
        await disabled.store_reflection("reflection without embeddings")

        conv_row = disabled.conn.execute(
            "SELECT embedding IS NULL FROM conversations_v2"
        ).fetchone()
        refl_row = disabled.conn.execute(
            "SELECT embedding IS NULL FROM reflections_v2"
        ).fetchone()
        assert conv_row == (True,)
        assert refl_row == (True,)
    finally:
        await disabled.aclose()


async def test_conversation_search_falls_back_to_text_when_generation_raises(
    adapter: ReflectionDatabaseAdapterOneiric,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def valid(_text: str) -> list[float]:
        return [0.0] * DEFAULT_EMBEDDING_DIM

    monkeypatch.setattr(adapter, "_generate_embedding", valid)
    await adapter.store_conversation("fallback needle conversation")

    async def failing(_text: str) -> list[float]:
        raise ValueError("embedding unavailable")

    monkeypatch.setattr(adapter, "_generate_embedding", failing)

    results = await adapter.search_conversations("needle", use_cache=False)

    assert any("needle" in row["content"] for row in results)


async def test_reflection_search_falls_back_to_text_when_generation_raises(
    adapter: ReflectionDatabaseAdapterOneiric,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def valid(_text: str) -> list[float]:
        return [0.0] * DEFAULT_EMBEDDING_DIM

    monkeypatch.setattr(adapter, "_generate_embedding", valid)
    await adapter.store_reflection("fallback needle reflection")

    async def failing(_text: str) -> list[float]:
        raise ValueError("embedding unavailable")

    monkeypatch.setattr(adapter, "_generate_embedding", failing)

    results = await adapter.search_reflections("needle", use_cache=False)

    assert any("needle" in row["content"] for row in results)
