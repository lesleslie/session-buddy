"""Unavailability and timeout tests for Akosha MCP push paths.

Covers closed-port failures (no uncaught anyio CancelledError, no leaked task
exceptions) and configured upload_timeout_seconds bounding a stalled server.
"""

from __future__ import annotations

import asyncio
import socket
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from session_buddy.mcp.tools.memory.akosha_tools import session_buddy_sync_to_akosha
from session_buddy.storage.akosha_config import AkoshaSyncConfig
from session_buddy.storage.akosha_sync import HttpSyncMethod, HybridAkoshaSync
from session_buddy.storage.sync_protocol import HTTPSyncError
from session_buddy.sync import AkoshaSync


def _closed_mcp_url() -> str:
    """Return a localhost URL with no listener (connection refused)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    finally:
        sock.close()
    return f"http://127.0.0.1:{port}/mcp"


@asynccontextmanager
async def _capture_loop_exceptions() -> AsyncIterator[list[dict[str, Any]]]:
    """Capture unhandled asyncio task exceptions during the block."""
    loop = asyncio.get_running_loop()
    seen: list[dict[str, Any]] = []
    previous = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: seen.append(context))
    try:
        yield seen
    finally:
        loop.set_exception_handler(previous)


@asynccontextmanager
async def _hanging_tcp_server() -> AsyncIterator[str]:
    """Accept connections and never send a response."""
    tasks: set[asyncio.Task[Any]] = set()

    async def handler(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        task = asyncio.current_task()
        if task is not None:
            tasks.add(task)
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    sockets = server.sockets or []
    port = sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.close()
        for task in list(tasks):
            task.cancel()
        if tasks:
            await asyncio.gather(*list(tasks), return_exceptions=True)
        await server.wait_closed()


@pytest.mark.asyncio
async def test_store_in_akosha_unreachable_returns_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AKOSHA_URL", _closed_mcp_url())
    sync = AkoshaSync(embedding_service=MagicMock())

    async with _capture_loop_exceptions() as seen:
        result = await sync._store_in_akosha(
            memory={"id": "m1", "content": "x"},
            text="x",
            embedding=[0.1],
            source="http://example.com",
        )
        await asyncio.sleep(0.05)

    assert result["status"] == "failed"
    assert "error" in result
    assert seen == []
    task = asyncio.current_task()
    assert task is not None
    assert task.cancelling() == 0


@pytest.mark.asyncio
async def test_http_sync_unreachable_raises_httpsyncerror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AKOSHA_URL", _closed_mcp_url())
    config = AkoshaSyncConfig(
        system_id="test-system",
        cloud_endpoint="",
        upload_timeout_seconds=1,
    )
    http_sync = HttpSyncMethod(config)
    http_sync.reflection_db_path = tmp_path / "reflection.duckdb"
    http_sync._sync_state_file = tmp_path / "akosha_sync_state.json"
    http_sync._last_sync_timestamp = {}

    async with _capture_loop_exceptions() as seen:
        with pytest.raises(HTTPSyncError):
            await http_sync.sync(
                upload_reflections=False,
                upload_knowledge_graph=False,
            )
        await asyncio.sleep(0.05)

    assert seen == []
    task = asyncio.current_task()
    assert task is not None
    assert task.cancelling() == 0


@pytest.mark.asyncio
async def test_forced_hybrid_http_unreachable_fails_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AKOSHA_URL", _closed_mcp_url())
    config = AkoshaSyncConfig(
        system_id="test-system",
        cloud_endpoint="",
        upload_timeout_seconds=1,
    )
    hybrid = HybridAkoshaSync(config)
    http_method = hybrid._get_method("http")
    assert isinstance(http_method, HttpSyncMethod)
    http_method.reflection_db_path = tmp_path / "reflection.duckdb"
    http_method._sync_state_file = tmp_path / "akosha_sync_state.json"
    http_method._last_sync_timestamp = {}

    async with _capture_loop_exceptions() as seen:
        with pytest.raises(HTTPSyncError):
            await hybrid.sync_memories(
                force_method="http",
                upload_reflections=False,
                upload_knowledge_graph=False,
            )
        await asyncio.sleep(0.05)

    assert seen == []


@pytest.mark.asyncio
async def test_session_buddy_sync_to_akosha_unreachable_returns_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AKOSHA_URL", _closed_mcp_url())

    async with _capture_loop_exceptions() as seen:
        result = await session_buddy_sync_to_akosha(method="http")
        await asyncio.sleep(0.05)

    assert result["success"] is False
    assert result["method"] == "http"
    assert "error" in result
    assert seen == []


@pytest.mark.asyncio
async def test_upload_timeout_bounds_stalled_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _hanging_tcp_server() as url:
        monkeypatch.setenv("AKOSHA_URL", url)
        config = AkoshaSyncConfig(
            system_id="test-system",
            cloud_endpoint="",
            upload_timeout_seconds=1,
        )
        http_sync = HttpSyncMethod(config)
        http_sync.reflection_db_path = tmp_path / "reflection.duckdb"
        http_sync._sync_state_file = tmp_path / "akosha_sync_state.json"
        http_sync._last_sync_timestamp = {}

        async with _capture_loop_exceptions() as seen:
            started = time.monotonic()
            with pytest.raises(HTTPSyncError):
                await http_sync.sync(
                    upload_reflections=False,
                    upload_knowledge_graph=False,
                )
            elapsed = time.monotonic() - started
            await asyncio.sleep(0.05)

        assert elapsed < 5.0
        assert seen == []
