#!/usr/bin/env python3
"""MCP tools for multi-provider entity extraction and persistence."""

from __future__ import annotations

# ruff: noqa: EXE001
import typing as t
from typing import TYPE_CHECKING

from session_buddy.config.feature_flags import get_feature_flags
from session_buddy.memory.entity_extractor import EntityExtractionEngine
from session_buddy.memory.persistence import insert_processed_memory
from session_buddy.utils.error_management import _get_logger

if TYPE_CHECKING:
    from mcp_common.fastmcp import FastMCP


async def extract_and_store_memory(
    user_input: str,
    ai_output: str,
    project: str | None = None,
    namespace: str = "default",
    activity_score: float | None = None,
) -> dict[str, t.Any]:
    """Extract entities using cascade and persist to v2 tables.

    This is a module-level function that can be imported and called directly
    by both the MCP tool and internal modules like app_monitor.
    """
    flags = get_feature_flags()
    if not flags.enable_llm_entity_extraction:
        return {
            "status": "skipped",
            "reason": "feature_disabled",
        }

    engine = EntityExtractionEngine()
    result = await engine.extract_entities(user_input, ai_output)

    # Persist into v2 tables
    content = f"User: {user_input}\nAssistant: {ai_output}"

    # Compute embedding using ReflectionDatabaseAdapter. A missing or
    # wrong-width vector is a failure: do not persist an embedding-less row.
    embedding: list[float] | None = None
    try:
        from session_buddy.adapters.reflection_adapter_oneiric import (
            ReflectionDatabaseAdapterOneiric,
        )

        async with ReflectionDatabaseAdapterOneiric() as db:
            embedding = await db._generate_embedding(content)
    except Exception as exc:  # noqa: BLE001 - surface a structured MCP error instead of an uncaught task failure
        _get_logger().exception("Embedding generation failed during extraction")
        return {
            "status": "error",
            "reason": "embedding_unavailable",
            "error": str(exc),
        }

    if embedding is None:
        _get_logger().error("Embedding generation returned no vector during extraction")
        return {
            "status": "error",
            "reason": "embedding_unavailable",
            "error": "embedding generation returned no vector",
        }

    # Activity-based importance scoring: blend LLM importance with activity
    pm = result.processed_memory
    if activity_score is not None:
        from contextlib import suppress

        with suppress(Exception):
            act = max(0.0, min(1.0, float(activity_score)))
            pm.importance_score = max(
                0.0, min(1.0, 0.7 * pm.importance_score + 0.3 * act)
            )

    persist = insert_processed_memory(
        pm,
        content=content,
        project=project,
        namespace=namespace,
        embedding=embedding,
    )

    # Log extraction provider usage in access log (for metrics)
    from contextlib import suppress

    with suppress(Exception):
        from session_buddy.memory.persistence import log_memory_access

        log_memory_access(
            persist.memory_id, access_type=f"extract:{result.llm_provider}"
        )

    return {
        "status": "ok",
        "llm_provider": result.llm_provider,
        "extraction_time_ms": result.extraction_time_ms,
        "memory_id": persist.memory_id,
        "entity_ids": persist.entity_ids,
        "relationship_ids": persist.relationship_ids,
    }


def register_extraction_tools(mcp: FastMCP) -> None:
    @mcp.tool()
    async def session_buddy_extract_and_store_memory_tool(
        user_input: str,
        ai_output: str,
        project: str | None = None,
        namespace: str = "default",
        activity_score: float | None = None,
    ) -> dict[str, t.Any]:
        """Extract entities using cascade and persist to v2 tables (when enabled)."""
        return await extract_and_store_memory(
            user_input, ai_output, project, namespace, activity_score
        )
