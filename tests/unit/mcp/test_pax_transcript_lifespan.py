"""Tests for the lifespan-owned Pax transcript ingestion loop."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import duckdb
import pytest

from session_buddy.adapters.reflection_adapter_oneiric import (
    ReflectionDatabaseAdapterOneiric,
)
from session_buddy.adapters.settings import ReflectionAdapterSettings
from session_buddy.mcp.pax_transcript_lifespan import (
    PaxTranscriptIngestLoop,
    start_pax_transcript_loop,
)

FIXTURE = (
    Path(__file__).resolve().parents[2] / "fixtures" / "pax_transcripts" / "basic.jsonl"
)
SESSION_ID = "session-abc"


def _adapter_factory(
    settings: ReflectionAdapterSettings,
) -> Callable[[], ReflectionDatabaseAdapterOneiric]:
    def factory() -> ReflectionDatabaseAdapterOneiric:
        adapter = ReflectionDatabaseAdapterOneiric(settings=settings)
        adapter._generate_embedding = AsyncMock(
            return_value=[0.01] * adapter.embedding_dim
        )
        return adapter

    return factory


def _adapter_settings(tmp_path: Path) -> ReflectionAdapterSettings:
    return ReflectionAdapterSettings(
        database_path=tmp_path / "loop.duckdb",
        enable_embeddings=True,
        enable_vss=False,
        enable_hnsw_index=False,
    )


def _append_user_turn(path: Path, uuid: str, text: str) -> None:
    record = {
        "type": "user",
        "message": {"role": "user", "content": [{"type": "text", "text": text}]},
        "uuid": uuid,
        "timestamp": "2026-12-20T10:01:00+00:00",
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")


def _conversation_count(db_path: Path) -> int:
    conn = duckdb.connect(str(db_path))
    try:
        row = conn.execute("SELECT COUNT(*) FROM conversations_v2").fetchone()
    finally:
        conn.close()
    assert row is not None
    return int(row[0])


@pytest.mark.unit
async def test_run_once_ingests_new_and_changed_transcripts(
    tmp_path: Path,
) -> None:
    source_dir = tmp_path / "transcripts"
    source_dir.mkdir()
    transcript = source_dir / f"{SESSION_ID}.jsonl"
    shutil.copyfile(FIXTURE, transcript)
    settings = _adapter_settings(tmp_path)
    loop = PaxTranscriptIngestLoop(
        interval_s=60,
        source_dir=source_dir,
        adapter_factory=_adapter_factory(settings),
    )

    first = await loop.run_once()
    assert first is not None
    assert first.files_scanned == 1
    assert first.turns_stored == 3
    assert _conversation_count(settings.database_path) == 3

    second = await loop.run_once()
    assert second is not None
    assert second.files_scanned == 0
    assert second.turns_stored == 0

    _append_user_turn(transcript, "turn-user-2", "Follow up question.")
    third = await loop.run_once()
    assert third is not None
    assert third.files_scanned == 1
    assert third.turns_stored == 1
    assert third.turns_skipped_existing == 3
    assert _conversation_count(settings.database_path) == 4


@pytest.mark.unit
async def test_run_once_missing_source_is_noop(tmp_path: Path) -> None:
    called = False

    def factory() -> ReflectionDatabaseAdapterOneiric:
        nonlocal called
        called = True
        raise AssertionError("adapter should not be constructed")

    loop = PaxTranscriptIngestLoop(
        source_dir=tmp_path / "missing",
        adapter_factory=factory,
    )
    assert await loop.run_once() is None
    assert called is False


@pytest.mark.unit
async def test_start_pax_transcript_loop_respects_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def _settings(**overrides: Any) -> SimpleNamespace:
        session = SimpleNamespace(
            pax_transcript_ingest_enabled=True,
            pax_transcript_ingest_interval_s=60,
            pax_transcript_ingest_source_dir=str(tmp_path),
            pax_transcript_ingest_project=None,
        )
        for key, value in overrides.items():
            setattr(session, key, value)
        return SimpleNamespace(session=session)

    assert (
        await start_pax_transcript_loop(_settings(pax_transcript_ingest_enabled=False))
        is None
    )
    assert (
        await start_pax_transcript_loop(_settings(pax_transcript_ingest_interval_s=0))
        is None
    )

    calls: list[Path] = []

    async def fake_run_once(self: PaxTranscriptIngestLoop) -> None:
        calls.append(self.source_dir)

    monkeypatch.setattr(PaxTranscriptIngestLoop, "run_once", fake_run_once)
    loop = await start_pax_transcript_loop(_settings())
    assert loop is not None
    await asyncio.sleep(0)
    assert calls == [tmp_path]
    await loop.stop()
    assert loop._task is None
