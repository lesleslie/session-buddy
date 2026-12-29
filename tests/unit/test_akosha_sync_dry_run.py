"""Dry-run tests for the Session-Buddy Akosha push path.

Covers the ``dry_run`` rehearsal added to ``HttpSyncMethod``,
``HybridAkoshaSync`` and the ``session_buddy_sync_to_akosha`` MCP tool:

- ``HttpSyncMethod.sync(dry_run=True)`` sends ``dry_run=True`` to both
  Akosha store tools, reports ``would_write`` + ``preview``, writes no rows
  and does not advance local sync state.
- The default path remains unchanged (no ``dry_run`` argument or result keys).
- A receiver that rejects ``dry_run`` fails closed with no preview rows.
- Hybrid auto mode skips cloud under ``dry_run``; forced cloud raises.
- The MCP sync tool propagates ``dry_run`` only when it is requested.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self
from unittest.mock import AsyncMock

import duckdb
import pytest

from session_buddy.mcp.tools.memory import akosha_tools
from session_buddy.mcp.tools.memory.akosha_tools import session_buddy_sync_to_akosha
from session_buddy.storage import akosha_sync
from session_buddy.storage.akosha_config import AkoshaSyncConfig
from session_buddy.storage.akosha_sync import HttpSyncMethod, HybridAkoshaSync
from session_buddy.storage.sync_protocol import HybridSyncError


def _tmp_config(**overrides: Any) -> AkoshaSyncConfig:
    base: dict[str, Any] = {
        "system_id": "sys",
        "cloud_endpoint": "",
        "upload_timeout_seconds": 5,
    }
    base.update(overrides)
    return AkoshaSyncConfig(**base)


@pytest.fixture
def http_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> HttpSyncMethod:
    """Build an HttpSyncMethod whose DB + state paths live in tmp_path."""
    monkeypatch.setattr(akosha_sync, "data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(akosha_sync, "state_dir", lambda: tmp_path / "state")
    instance = HttpSyncMethod(_tmp_config())
    instance.reflection_db_path = tmp_path / "reflection.duckdb"
    instance.knowledge_graph_db_path = tmp_path / "knowledge_graph.duckdb"
    instance._sync_state_file = tmp_path / "state" / "akosha_sync_state.json"
    instance._last_sync_timestamp = {}
    return instance


def _seed_reflection_db(db_path: Path) -> None:
    """Create the v2 schema and seed 2 conversations + 1 reflection."""
    from session_buddy.memory.schema_v2 import schema_v2_sql

    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(schema_v2_sql())
        for conv_id, content in (("c1", "content 1"), ("c2", "content 2")):
            conn.execute(
                "INSERT INTO conversations_v2 "
                "(id, content, category, importance_score, memory_tier, namespace, "
                "timestamp, searchable_content, reasoning, project, session_id, "
                "user_id, source_type) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    conv_id,
                    content,
                    "facts",
                    0.7,
                    "long_term",
                    "default",
                    datetime.now(UTC),
                    f"search {conv_id}",
                    None,
                    "proj-a",
                    "sess-1",
                    "user-1",
                    "manual",
                ],
            )
        conn.execute(
            "INSERT INTO reflections_v2 "
            "(id, content, embedding, category, importance_score, "
            "memory_tier, tags, related_entities, timestamp, project, "
            "namespace, access_count, last_accessed) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                "r1",
                "reflection 1",
                None,
                "context",
                0.6,
                "long_term",
                ["tag1"],
                ["ent_a"],
                datetime.now(UTC),
                "proj-a",
                "default",
                0,
                None,
            ],
        )
        conn.commit()
    finally:
        conn.close()


@dataclass
class _FakeAkoshaClient:
    """Async context manager fake recording every MCP tool call."""

    akosha_url: str
    timeout: float = 30.0
    response: Any = None
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    async def call_tool(
        self, tool_name: str, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        self.calls.append((tool_name, dict(arguments)))
        if callable(self.response):
            return self.response(tool_name, arguments)
        return self.response

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None


def _patch_client(
    monkeypatch: pytest.MonkeyPatch, response: Any
) -> list[_FakeAkoshaClient]:
    created: list[_FakeAkoshaClient] = []

    class _Client(_FakeAkoshaClient):
        def __init__(self, akosha_url: str, *, timeout: float = 30.0) -> None:
            super().__init__(akosha_url=akosha_url, timeout=timeout, response=response)
            created.append(self)

    monkeypatch.setattr(akosha_sync, "AkoshaMCPClient", _Client)
    return created


def _dry_run_receiver(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if tool_name == "akosha_batch_store_memories":
        memories = arguments.get("memories", [])
        return {
            "status": "completed",
            "total": len(memories),
            "stored": 0,
            "would_write": len(memories),
            "preview": [{"memory_id": m["memory_id"]} for m in memories],
            "errors": [],
        }
    if tool_name == "akosha_store_memory":
        return {
            "status": "dry_run",
            "would_write": 1,
            "preview": [{"memory_id": arguments.get("memory_id")}],
        }
    return {"status": "failed", "error": f"unexpected tool: {tool_name}"}


def _live_receiver(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if tool_name == "akosha_batch_store_memories":
        return {
            "status": "completed",
            "stored": len(arguments.get("memories", [])),
            "errors": [],
        }
    if tool_name == "akosha_store_memory":
        return {"status": "stored", "memory_id": arguments.get("memory_id")}
    return {"status": "failed", "error": f"unexpected tool: {tool_name}"}


class TestHttpSyncDryRun:
    @pytest.mark.asyncio
    async def test_dry_run_previews_without_writing(
        self, http_sync: HttpSyncMethod, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _seed_reflection_db(http_sync.reflection_db_path)
        created = _patch_client(monkeypatch, _dry_run_receiver)

        result = await http_sync.sync(dry_run=True)

        assert result["success"] is True
        assert result["dry_run"] is True
        assert result["memories_uploaded"] == 0
        assert result["reflections_uploaded"] == 0
        assert result["would_write"] == 3
        assert len(result["preview"]) == 3
        assert {call[1].get("dry_run") for call in created[0].calls} == {True}
        assert [call[0] for call in created[0].calls] == [
            "akosha_batch_store_memories",
            "akosha_store_memory",
        ]
        assert http_sync._last_sync_timestamp == {}
        assert not http_sync._sync_state_file.exists()

    @pytest.mark.asyncio
    async def test_default_path_unchanged(
        self, http_sync: HttpSyncMethod, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _seed_reflection_db(http_sync.reflection_db_path)
        created = _patch_client(monkeypatch, _live_receiver)

        result = await http_sync.sync()

        assert result["success"] is True
        assert result["memories_uploaded"] == 2
        assert result["reflections_uploaded"] == 1
        assert "dry_run" not in result
        assert "would_write" not in result
        assert "preview" not in result
        assert all("dry_run" not in call[1] for call in created[0].calls)
        assert http_sync._sync_state_file.exists()

    @pytest.mark.asyncio
    async def test_receiver_rejection_fails_closed(
        self, http_sync: HttpSyncMethod, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _seed_reflection_db(http_sync.reflection_db_path)
        rejection = {
            "status": "failed",
            "error": "unexpected keyword argument 'dry_run'",
        }
        _patch_client(monkeypatch, rejection)

        result = await http_sync.sync(dry_run=True)

        assert result["success"] is False
        assert result["dry_run"] is True
        assert result["would_write"] == 0
        assert result["preview"] == []
        assert result["errors"] is not None
        assert "dry_run" in result["error"]
        assert http_sync._last_sync_timestamp == {}

    @pytest.mark.asyncio
    async def test_falls_back_to_local_preview_rows(
        self, http_sync: HttpSyncMethod, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _seed_reflection_db(http_sync.reflection_db_path)
        _patch_client(
            monkeypatch,
            lambda tool, args: {
                "status": "completed",
                "would_write": len(args.get("memories", [1])),
            },
        )

        result = await http_sync.sync(dry_run=True)

        assert result["success"] is True
        assert result["would_write"] == 3
        assert {row["memory_id"] for row in result["preview"]} == {"c1", "c2", "r1"}


class TestHybridDryRun:
    @pytest.mark.asyncio
    async def test_forced_http_propagates_dry_run(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        hybrid = HybridAkoshaSync(_tmp_config())
        http_mock = AsyncMock()
        http_mock.get_method_name = lambda: "http"
        http_mock.is_available = lambda: True
        http_mock.sync = AsyncMock(
            return_value={"method": "http", "success": True, "dry_run": True}
        )
        hybrid.methods = [http_mock]

        result = await hybrid.sync_memories(force_method="http", dry_run=True)

        assert result["dry_run"] is True
        http_mock.sync.assert_awaited_once_with(
            upload_reflections=True,
            upload_knowledge_graph=True,
            dry_run=True,
        )

    @pytest.mark.asyncio
    async def test_auto_dry_run_skips_cloud(self) -> None:
        config = _tmp_config(
            cloud_bucket="test-bucket",
            cloud_endpoint="https://test.r2.cloudflarestorage.com",
        )
        hybrid = HybridAkoshaSync(config)
        cloud_mock = AsyncMock()
        cloud_mock.get_method_name = lambda: "cloud"
        cloud_mock.is_available = lambda: True
        cloud_mock.sync = AsyncMock()

        http_mock = AsyncMock()
        http_mock.get_method_name = lambda: "http"
        http_mock.is_available = lambda: True
        http_mock.sync = AsyncMock(
            return_value={"method": "http", "success": True, "dry_run": True}
        )
        hybrid.methods = [cloud_mock, http_mock]

        result = await hybrid.sync_memories(dry_run=True)

        assert result["method"] == "http"
        cloud_mock.sync.assert_not_awaited()
        http_mock.sync.assert_awaited_once_with(
            upload_reflections=True,
            upload_knowledge_graph=True,
            dry_run=True,
        )

    @pytest.mark.asyncio
    async def test_forced_cloud_dry_run_rejected(self) -> None:
        hybrid = HybridAkoshaSync(_tmp_config(cloud_bucket="test-bucket"))
        cloud_mock = AsyncMock()
        cloud_mock.get_method_name = lambda: "cloud"
        cloud_mock.is_available = lambda: True
        cloud_mock.sync = AsyncMock()
        hybrid.methods = [cloud_mock]

        with pytest.raises(HybridSyncError, match="does not support dry_run"):
            await hybrid.sync_memories(force_method="cloud", dry_run=True)
        cloud_mock.sync.assert_not_awaited()


class TestSyncToolDryRun:
    @pytest.mark.asyncio
    async def test_tool_propagates_dry_run(self, monkeypatch) -> None:
        fake_settings = SimpleNamespace(
            cloud_sync=SimpleNamespace(
                cloud_bucket="",
                cloud_endpoint="",
                cloud_region="auto",
                system_id="test-system",
                upload_on_session_end=True,
                enable_fallback=True,
                force_method="auto",
                upload_timeout_seconds=300,
                max_retries=3,
                retry_backoff_seconds=2.0,
                enable_compression=True,
                enable_deduplication=True,
                chunk_size_mb=5,
            )
        )
        monkeypatch.setattr(
            akosha_tools.settings_module, "get_settings", lambda: fake_settings
        )
        sync_memories = AsyncMock(
            return_value={
                "method": "http",
                "success": True,
                "dry_run": True,
                "would_write": 2,
                "preview": [{"memory_id": "c1"}, {"memory_id": "c2"}],
            }
        )
        monkeypatch.setattr(HybridAkoshaSync, "sync_memories", sync_memories)

        result = await session_buddy_sync_to_akosha(method="http", dry_run=True)

        assert result["dry_run"] is True
        assert result["would_write"] == 2
        assert result["triggered_by"] == "manual"
        sync_memories.assert_awaited_once_with(force_method="http", dry_run=True)

    @pytest.mark.asyncio
    async def test_tool_default_call_omits_dry_run(self, monkeypatch) -> None:
        fake_settings = SimpleNamespace(
            cloud_sync=SimpleNamespace(
                cloud_bucket="",
                cloud_endpoint="",
                cloud_region="auto",
                system_id="test-system",
                upload_on_session_end=True,
                enable_fallback=True,
                force_method="auto",
                upload_timeout_seconds=300,
                max_retries=3,
                retry_backoff_seconds=2.0,
                enable_compression=True,
                enable_deduplication=True,
                chunk_size_mb=5,
            )
        )
        monkeypatch.setattr(
            akosha_tools.settings_module, "get_settings", lambda: fake_settings
        )
        sync_memories = AsyncMock(return_value={"method": "http", "success": True})
        monkeypatch.setattr(HybridAkoshaSync, "sync_memories", sync_memories)

        result = await session_buddy_sync_to_akosha(method="http")

        assert result["success"] is True
        assert "dry_run" not in result
        sync_memories.assert_awaited_once_with(force_method="http")
