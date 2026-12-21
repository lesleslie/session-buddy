"""Real streamable-HTTP transport tests for Session-Buddy -> Akosha pushes.

Starts a default FastMCP HTTP app (stateful, SSE responses) in-process on an
ephemeral localhost port and drives both push paths through a real MCP
session handshake. Also proves the old sessionless JSON-RPC POST is rejected.
"""

from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import duckdb
import httpx2 as httpx
import pytest
import uvicorn
from mcp_common.fastmcp import FastMCP

from session_buddy.storage.akosha_config import AkoshaSyncConfig
from session_buddy.storage.akosha_mcp import (
    AKOSHA_BATCH_STORE_MEMORIES_TOOL,
    AKOSHA_STORE_MEMORY_TOOL,
    AkoshaMCPClient,
    build_mcp_tools_call,
)
from session_buddy.storage.akosha_sync import HttpSyncMethod
from session_buddy.sync import AkoshaSync


@asynccontextmanager
async def _start_akosha_fastmcp_server() -> AsyncIterator[
    tuple[str, list[dict[str, Any]]]
]:
    """Run a default stateful/SSE FastMCP streamable-HTTP app in-process."""
    server = FastMCP("akosha-transport-test")
    stored: list[dict[str, Any]] = []

    @server.tool()
    async def akosha_store_memory(
        memory_id: str,
        text: str,
        embedding: list[float] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        stored.append(
            {
                "tool": AKOSHA_STORE_MEMORY_TOOL,
                "memory_id": memory_id,
                "text": text,
                "metadata": metadata,
            }
        )
        return {
            "status": "stored",
            "memory_id": memory_id,
            "embedding_dim": len(embedding) if embedding is not None else None,
        }

    @server.tool()
    async def akosha_batch_store_memories(
        memories: list[dict[str, Any]],
    ) -> dict[str, Any]:
        for memory in memories:
            stored.append(
                {
                    "tool": AKOSHA_BATCH_STORE_MEMORIES_TOOL,
                    "memory_id": memory.get("memory_id"),
                    "text": memory.get("text"),
                    "metadata": memory.get("metadata"),
                }
            )
        return {
            "status": "completed",
            "total": len(memories),
            "stored": len(memories),
            "failed": 0,
            "errors": [],
        }

    app = server.http_app()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="error",
        access_log=False,
        lifespan="on",
        timeout_graceful_shutdown=5,
    )
    uvicorn_server = uvicorn.Server(config)
    task = asyncio.create_task(uvicorn_server.serve(sockets=[sock]))
    try:
        deadline = asyncio.get_running_loop().time() + 10
        while not uvicorn_server.started:
            if task.done():
                await task
                raise RuntimeError("FastMCP test server exited before startup")
            if asyncio.get_running_loop().time() > deadline:
                raise RuntimeError("FastMCP test server did not start in time")
            await asyncio.sleep(0.02)
        yield f"http://127.0.0.1:{port}/mcp", stored
    finally:
        uvicorn_server.should_exit = True
        try:
            await asyncio.wait_for(task, timeout=10)
        except TimeoutError:
            task.cancel()
        sock.close()


def _seed_reflection_db(db_path: Path) -> None:
    """Seed one conversation and one reflection into a schema-v2 DuckDB."""
    from session_buddy.memory.schema_v2 import schema_v2_sql

    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(schema_v2_sql())
        conn.execute(
            "INSERT INTO conversations_v2 "
            "(id, content, category, importance_score, memory_tier, namespace, "
            "timestamp, searchable_content, reasoning, project, session_id, "
            "user_id, source_type) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                "c1",
                "content 1",
                "facts",
                0.7,
                "long_term",
                "default",
                datetime.now(UTC),
                "search 1",
                "reasoning 1",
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


@pytest.mark.asyncio
async def test_real_mcp_transport_handshake_and_both_push_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _start_akosha_fastmcp_server() as (url, stored):
        # A raw, sessionless JSON-RPC POST is rejected by stateful FastMCP.
        async with httpx.AsyncClient() as raw_client:
            raw_response = await raw_client.post(
                url,
                json=build_mcp_tools_call(
                    AKOSHA_STORE_MEMORY_TOOL,
                    {"memory_id": "raw", "text": "raw", "embedding": [0.1]},
                ),
                headers={"Content-Type": "application/json"},
            )
        assert raw_response.status_code == 400
        assert "session" in raw_response.text.lower()

        # The shared client completes initialize + initialized + session header.
        async with AkoshaMCPClient(url) as client:
            direct_result = await client.call_tool(
                AKOSHA_STORE_MEMORY_TOOL,
                {
                    "memory_id": "direct",
                    "text": "direct",
                    "embedding": [0.1],
                    "metadata": {"source": "test"},
                },
            )
        assert direct_result["status"] == "stored"
        assert direct_result["memory_id"] == "direct"

        # HttpSyncMethod push path (batch conversations + reflection upload).
        monkeypatch.setenv("AKOSHA_URL", url)
        config = AkoshaSyncConfig(
            system_id="test-system",
            cloud_endpoint="",
            upload_timeout_seconds=10,
        )
        http_sync = HttpSyncMethod(config)
        http_sync.reflection_db_path = tmp_path / "reflection.duckdb"
        http_sync._sync_state_file = tmp_path / "akosha_sync_state.json"
        http_sync._last_sync_timestamp = {}
        _seed_reflection_db(http_sync.reflection_db_path)

        sync_result = await http_sync.sync(
            upload_reflections=True,
            upload_knowledge_graph=False,
        )
        assert sync_result["success"] is True
        assert sync_result["memories_uploaded"] == 1
        assert sync_result["reflections_uploaded"] == 1

        # session_buddy/sync.py push path.
        store_sync = AkoshaSync(embedding_service=MagicMock())
        store_result = await store_sync._store_in_akosha(
            memory={
                "id": "syncpy_1",
                "content": "Hello",
                "created_at": "2026-01-01T00:00:00+00:00",
            },
            text="Hello",
            embedding=[0.2, 0.3],
            source="http://example.com",
        )
        assert store_result["status"] == "stored"
        assert store_result["memory_id"] == "syncpy_1"

        stored_ids = {entry["memory_id"] for entry in stored}
        assert {"direct", "c1", "r1", "syncpy_1"} <= stored_ids
