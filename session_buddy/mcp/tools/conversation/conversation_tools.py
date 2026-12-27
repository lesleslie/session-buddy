"""MCP tools for conversation storage and retrieval.

This module provides tools for manually storing conversations and
retrieving conversation statistics from the reflection database.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mcp_common.fastmcp import FastMCP

# Import conversation storage utilities
from session_buddy.core.conversation_storage import (
    get_conversation_stats,
)
from session_buddy.core.conversation_storage import (
    store_conversation_checkpoint as store_conversation_checkpoint_helper,
)
from session_buddy.di import get_sync_typed
from session_buddy.utils.database_tools import require_reflection_database
from session_buddy.utils.error_management import _get_logger


def register_conversation_tools(mcp_server: FastMCP) -> None:
    return _register_conversation_tools_impl(mcp_server)


def _register_conversation_tools_impl(mcp_server: FastMCP) -> None:
    """Register all conversation storage tools with the MCP server."""
    _register_store_conversation_tool(mcp_server)
    _register_store_conversation_checkpoint_tool(mcp_server)
    _register_get_conversation_statistics_tool(mcp_server)
    _register_search_conversations_tool(mcp_server)


def _register_store_conversation_tool(mcp_server: FastMCP) -> None:
    @mcp_server.tool()
    async def session_buddy_store_conversation(
        content: str,
        project: str | None = None,
        metadata: dict[str, Any] | None = None,
        conversation_id: str | None = None,
    ) -> str:
        """Manually store a conversation with embedding support.

        ``conversation_id`` may be supplied by corpus feeders that must index
        documents under their canonical ids; otherwise the database derives it.
        """
        logger = _get_logger()

        try:
            from pathlib import Path

            # Auto-detect project if not provided
            if not project:
                project = Path.cwd().name

            # Build metadata
            conversation_metadata: dict[str, Any] = {
                "project": project,
                "source": "manual_storage",
                "timestamp": None,  # Will be set by database
            }

            if metadata:
                conversation_metadata.update(metadata)

            # Validate content length
            if len(content) < 10:
                return "❌ Content too short (minimum 10 characters)"

            # Store conversation through the provenance-capable adapter writer.
            db = await require_reflection_database()
            store_kwargs: dict[str, Any] = {
                "content": content,
                "metadata": conversation_metadata,
                "source_type": "manual",
                "category": "context",
            }
            if conversation_id is not None:
                store_kwargs["conversation_id"] = conversation_id
            stored_id = await db.store_conversation(**store_kwargs)

            logger.info(
                "Manually stored conversation, project=%s, conversation_id=%s, length=%d",
                project,
                stored_id,
                len(content),
            )

            return f"""✅ Conversation stored successfully!

📝 Conversation ID: {stored_id}
📁 Project: {project}
📏 Content length: {len(content)} characters
🔍 Searchable: Yes (with embeddings)

The conversation is now available for semantic search."""

        except Exception as e:
            logger.exception("Failed to store conversation")
            return f"❌ Failed to store conversation: {e}"


def _register_store_conversation_checkpoint_tool(mcp_server: FastMCP) -> None:
    @mcp_server.tool()
    async def session_buddy_store_conversation_checkpoint(
        checkpoint_type: str = "manual",
        quality_score: int | None = None,
        workflow_id: str | None = None,
        workflow_state: dict[str, Any] | None = None,
    ) -> str:
        """Store a conversation checkpoint from current session context.

        ``workflow_id`` and ``workflow_state`` attribute the checkpoint to a
        Mahavishnu workflow; both are optional and stored with the checkpoint.
        """
        logger = _get_logger()

        try:
            from session_buddy.core.session_manager import SessionLifecycleManager

            # Get session manager
            manager = get_sync_typed(SessionLifecycleManager)

            # Store conversation checkpoint using the helper function
            result = await store_conversation_checkpoint_helper(
                manager=manager,
                checkpoint_type=checkpoint_type,
                quality_score=quality_score,
                is_manual=True,
                workflow_id=workflow_id,
                workflow_state=workflow_state,
            )

            if result["success"]:
                workflow_line = (
                    f"\n🔗 Workflow ID: {workflow_id}" if workflow_id else ""
                )
                return f"""✅ Conversation checkpoint stored successfully!

📝 Conversation ID: {result["conversation_id"]}
📁 Project: {manager.current_project or "Unknown"}
🏷️  Checkpoint type: {checkpoint_type}
📊 Quality score: {quality_score or "N/A"}{workflow_line}

The conversation checkpoint is now available for semantic search."""
            else:
                error = result.get("error", "Unknown error")
                return f"❌ Failed to store conversation checkpoint: {error}"

        except Exception as e:
            logger.exception("Failed to store conversation checkpoint")
            return f"❌ Failed to store conversation checkpoint: {e}"


def _register_get_conversation_statistics_tool(mcp_server: FastMCP) -> None:
    @mcp_server.tool()
    async def session_buddy_get_conversation_statistics() -> str:
        """Get statistics about stored conversations."""
        logger = _get_logger()

        try:
            # Get statistics
            stats = await get_conversation_stats()

            if stats.get("error"):
                return f"❌ Failed to get statistics: {stats['error']}"

            # Format output
            lines = [
                "📊 Conversation Storage Statistics",
                "=" * 50,
                "",
                f"📝 Total conversations: {stats['total_conversations']:,}",
                f"🤖 With embeddings: {stats['with_embeddings']:,}",
                f"📈 Embedding coverage: {stats['embedding_coverage']:.1f}%",
                f"🕐 Recent (7 days): {stats['recent_conversations']:,}",
            ]

            if stats["projects"]:
                lines.extend(
                    (
                        "",
                        "📁 Projects with conversations:",
                    )
                )
                for project in sorted(stats["projects"]):
                    lines.append(f"   • {project}")

            if stats["total_conversations"] == 0:
                lines.extend(
                    (
                        "",
                        "💡 Tip: Use `/checkpoint` to store conversations automatically",
                        "   or use `session_buddy_store_conversation` to manually store conversations.",
                    )
                )

            return "\n".join(lines)

        except Exception as e:
            logger.exception("Failed to get conversation statistics")
            return f"❌ Failed to get statistics: {e}"


def _register_search_conversations_tool(mcp_server: FastMCP) -> None:
    @mcp_server.tool()
    async def session_buddy_search_conversations(
        query: str,
        limit: int = 10,
        min_score: float = 0.7,
        project: str | None = None,
    ) -> dict[str, Any]:
        """Search conversations by semantic similarity.

        Returns a structured payload: ``conversations`` carries each match's
        ``id``, ``score``, ``project``, ``timestamp``, ``content`` and
        ``preview``; ``markdown`` preserves the human-readable rendering.
        """
        logger = _get_logger()

        def _failure(message: str, *, error: str | None = None) -> dict[str, Any]:
            payload: dict[str, Any] = {
                "query": query,
                "count": 0,
                "conversations": [],
                "markdown": message,
                "message": message,
            }
            if error is not None:
                payload["error"] = error
            return payload

        try:
            from session_buddy.reflection.database import ReflectionDatabase

            # Validate inputs
            if not query.strip():
                return _failure("❌ Query cannot be empty")

            if limit < 1 or limit > 100:
                return _failure("❌ Limit must be between 1 and 100")

            if min_score < 0 or min_score > 1:
                return _failure("❌ Minimum score must be between 0 and 1")

            # Search conversations
            async with ReflectionDatabase() as db:
                results = await db.search_conversations(
                    query=query,
                    limit=limit,
                    min_score=min_score,
                    project=project,
                )

            if not results:
                return _failure(
                    f"""🔍 No conversations found matching: "{query}"

💡 Tips:
   - Try a different search query
   - Lower the minimum score (current: {min_score})
   - Remove project filter if set
   - Store more conversations using `/checkpoint`"""
                )

            # Format results
            lines = [
                f"🔍 Search Results for: '{query}'",
                "=" * 50,
                f"Found {len(results)} conversations",
                "",
            ]
            conversations: list[dict[str, Any]] = []

            for i, result in enumerate(results, 1):
                score = float(result.get("score", 0) or 0)
                score_pct = score * 100
                lines.append(f"{i}. Score: {score_pct:.1f}%")

                # `result_project` (not `project`) so the function parameter
                # is not shadowed inside the loop.
                if result_project := result.get("project"):
                    lines.append(f"   📁 Project: {result_project}")

                timestamp = result.get("timestamp") or result.get("created_at")
                if timestamp:
                    lines.append(f"   🕐 {timestamp}")

                # Truncate content for display
                content = str(result.get("content", ""))
                preview = content[:200] + "..." if len(content) > 200 else content
                lines.extend((f"   📝 {preview}", ""))
                conversation_id = (
                    result.get("id")
                    or result.get("conversation_id")
                    or result.get("session_id")
                )
                conversations.append(
                    {
                        "id": conversation_id,
                        "conversation_id": conversation_id,
                        "score": score,
                        "project": result.get("project"),
                        "timestamp": str(timestamp) if timestamp else None,
                        "content": content,
                        "preview": preview,
                    }
                )

            return {
                "query": query,
                "count": len(conversations),
                "conversations": conversations,
                "markdown": "\n".join(lines),
            }

        except Exception as e:
            logger.exception("Failed to search conversations")
            message = f"❌ Search failed: {e}"
            return {
                "query": query,
                "count": 0,
                "conversations": [],
                "markdown": message,
                "message": message,
                "error": str(e),
            }
