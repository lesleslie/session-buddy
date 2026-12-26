"""Conversation storage utilities for Session Buddy.

This module provides utilities for capturing and storing conversation context
during checkpoints and session end operations.
"""

from __future__ import annotations

import logging
import typing as t

from session_buddy.core.session_manager import SessionLifecycleManager
from session_buddy.reflection.storage import CONVERSATIONS_TABLE
from session_buddy.utils.time import utc_now


def get_conversation_logger() -> logging.Logger:
    """Get the conversation storage logger instance.

    This function is used in tests for mocking purposes.
    """
    return logging.getLogger(__name__)


async def capture_conversation_context(
    manager: SessionLifecycleManager,
    checkpoint_type: str = "checkpoint",
    quality_score: int | None = None,
    metadata: dict[str, t.Any] | None = None,
) -> str:
    """Capture conversation context from the current session.

    This function captures comprehensive conversation context including:
    1. Session context (if available)
    2. Quality scores and history
    3. Project information
    4. Session metadata
    5. Timestamp and checkpoint type

    Args:
        manager: SessionLifecycleManager instance
        checkpoint_type: Type of checkpoint (checkpoint, session_end, manual)
        quality_score: Current quality score (optional)
        metadata: Additional metadata to include (optional)

    Returns:
        Formatted conversation text for storage

    Example:
        >>> manager = SessionLifecycleManager()
        >>> context = await capture_conversation_context(
        ...     manager,
        ...     checkpoint_type="checkpoint",
        ...     quality_score=85
        ... )
    """
    get_conversation_logger()
    lines: list[str] = []

    # Header
    lines.extend(
        [
            f"# Conversation Context: {checkpoint_type.upper()}",
            f"Project: {manager.current_project or 'Unknown'}",
            f"Timestamp: {utc_now().isoformat()}",
            "",
        ]
    )

    if quality_score is not None:
        lines.append(f"Quality Score: {quality_score}/100")

    lines.extend(["", ""])

    # Quality history if available
    if manager.current_project and manager._quality_history.get(
        manager.current_project
    ):
        scores = manager._quality_history[manager.current_project]
        if scores:
            lines.extend(
                [
                    "## Quality History",
                    f"Recent scores: {', '.join(map(str, scores[-5:]))}",
                ]
            )
            if len(scores) > 1:
                trend = "improving" if scores[-1] > scores[0] else "stable"
                lines.append(f"Trend: {trend}")
            lines.extend(["", ""])

    # Session context if available (attribute is optional; never declared on
    # ``SessionLifecycleManager`` — defensive read preserves the "skip if
    # absent" intent of the original code).
    session_context = getattr(manager, "session_context", None)
    if session_context:
        lines.append("## Session Context")
        for key, value in session_context.items():
            if isinstance(value, (str, int, float, bool)):
                lines.append(f"{key}: {value}")
            elif isinstance(value, list):
                lines.append(f"{key}: {len(value)} items")
            elif isinstance(value, dict):
                lines.append(f"{key}: {len(value)} keys")
        lines.extend(["", ""])

    # Additional metadata
    if metadata:
        lines.append("## Metadata")
        for key, value in metadata.items():
            if isinstance(value, (str, int, float, bool)):
                lines.append(f"{key}: {value}")
        lines.extend(["", ""])

    return "\n".join(lines)


async def store_conversation_checkpoint(
    manager: SessionLifecycleManager,
    checkpoint_type: str = "checkpoint",
    quality_score: int | None = None,
    is_manual: bool = False,
    db_path: str | None = None,
    workflow_id: str | None = None,
    workflow_state: dict[str, t.Any] | None = None,
) -> dict[str, t.Any]:
    """Store conversation checkpoint to the reflection database.

    This function captures the current conversation context and stores it
    in the reflection database with full embedding support for semantic search.

    Args:
        manager: SessionLifecycleManager instance
        checkpoint_type: Type of checkpoint (checkpoint, session_end, manual)
        quality_score: Current quality score (optional)
        is_manual: Whether this was a manually-triggered checkpoint
        workflow_id: Owning Mahavishnu workflow id (optional)
        workflow_state: Workflow state captured with the checkpoint (optional)

    Returns:
        Dictionary with storage result:
        - success: bool
        - conversation_id: str | None
        - error: str | None

    Example:
        >>> result = await store_conversation_checkpoint(
        ...     manager,
        ...     checkpoint_type="checkpoint",
        ...     quality_score=85,
        ...     is_manual=True
        ... )
        >>> if result["success"]:
        ...     print(f"Stored: {result['conversation_id']}")
    """
    logger = get_conversation_logger()
    result: dict[str, t.Any] = {
        "success": False,
        "conversation_id": None,
        "error": None,
    }

    try:
        from session_buddy.reflection.database import ReflectionDatabase
        from session_buddy.settings import get_settings

        # Check if conversation storage is enabled
        settings = get_settings()

        # Check for conversation storage settings
        enable_storage = settings.conversation_storage.enable_conversation_storage

        if not enable_storage:
            logger.debug("Conversation storage disabled in settings")
            result["error"] = "Conversation storage disabled"
            return result

        checkpoint_metadata: dict[str, t.Any] = {"is_manual": is_manual}
        if workflow_id is not None:
            checkpoint_metadata["workflow_id"] = workflow_id
        if workflow_state is not None:
            checkpoint_metadata["workflow_state"] = workflow_state

        # Capture conversation context
        conversation_text = await capture_conversation_context(
            manager,
            checkpoint_type=checkpoint_type,
            quality_score=quality_score,
            metadata=checkpoint_metadata,
        )

        # Build metadata for storage
        conversation_metadata: dict[str, t.Any] = {
            "project": manager.current_project or "unknown",
            "checkpoint_type": checkpoint_type,
            "is_manual": is_manual,
            "quality_score": quality_score,
            "timestamp": utc_now().isoformat(),
            **checkpoint_metadata,
        }

        # Check minimum length requirement
        min_length = settings.conversation_storage.conversation_storage_min_length
        if len(conversation_text) < min_length:
            logger.debug(
                "Conversation text too short (%d < %d), skipping storage",
                len(conversation_text),
                min_length,
            )
            result["error"] = f"Conversation text too short (min {min_length} chars)"
            return result

        # Check maximum length requirement (chunking)
        max_length = settings.conversation_storage.conversation_storage_max_length
        if len(conversation_text) > max_length:
            logger.info(
                "Conversation text too long (%d > %d), truncating",
                len(conversation_text),
                max_length,
            )
            conversation_text = conversation_text[:max_length] + "\n... [truncated]"

        # Store conversation to database
        db = ReflectionDatabase(db_path) if db_path else ReflectionDatabase()
        await db.initialize()

        try:
            conversation_id = await db.store_conversation(
                content=conversation_text,
                metadata=conversation_metadata,
                source_type="manual" if is_manual else None,
                category="context",
            )

            result["success"] = True
            result["conversation_id"] = conversation_id

            logger.info(
                "Stored conversation checkpoint, project=%s, checkpoint_type=%s, quality_score=%s, conversation_id=%s",
                manager.current_project,
                checkpoint_type,
                quality_score,
                conversation_id,
            )
        finally:
            db.close()

    except Exception as e:
        from session_buddy.reflection.database import DatabaseLockedError

        if isinstance(e, DatabaseLockedError):
            logger.debug(
                "Skipping conversation checkpoint — DB locked by another process, project=%s",
                manager.current_project,
            )
        else:
            logger.exception(
                "Failed to store conversation checkpoint, project=%s",
                manager.current_project,
            )
        result["error"] = str(e)

    return result


async def get_conversation_stats(db_path: str | None = None) -> dict[str, t.Any]:
    """Get statistics about stored conversations.

    Returns:
        Dictionary with conversation statistics:
        - total_conversations: int
        - with_embeddings: int
        - embedding_coverage: float
        - recent_conversations: int
        - projects: list[str]

    Example:
        >>> stats = await get_conversation_stats()
        >>> print(f"Total: {stats['total_conversations']}")
    """
    logger = get_conversation_logger()
    stats: dict[str, t.Any] = {
        "total_conversations": 0,
        "with_embeddings": 0,
        "embedding_coverage": 0.0,
        "recent_conversations": 0,
        "projects": [],
        "error": None,
    }

    try:
        from session_buddy.reflection.database import ReflectionDatabase

        db = ReflectionDatabase(db_path) if db_path else ReflectionDatabase()
        await db.initialize()

        try:
            # Get total count
            stats["total_conversations"] = await db._get_conversation_count()

            if stats["total_conversations"] > 0:
                # Get embedding coverage
                if db.is_temp_db:
                    with db.lock:
                        result = (
                            # DuckDB connection, not SQLAlchemy; the only interpolated
                            # value is a module-level table-name constant.
                            # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                            db._get_conn()
                            .execute(
                                f"SELECT COUNT(*) FROM {CONVERSATIONS_TABLE} WHERE embedding IS NOT NULL"
                            )
                            .fetchone()
                        )
                        stats["with_embeddings"] = result[0] if result else 0
                else:
                    import asyncio

                    result = await asyncio.get_event_loop().run_in_executor(
                        None,
                        lambda: (
                            # DuckDB connection, not SQLAlchemy; the only interpolated
                            # value is a module-level table-name constant.
                            # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                            db._get_conn()
                            .execute(
                                f"SELECT COUNT(*) FROM {CONVERSATIONS_TABLE} WHERE embedding IS NOT NULL"
                            )
                            .fetchone()
                        ),
                    )
                    stats["with_embeddings"] = result[0] if result else 0

                # Calculate coverage
                stats["embedding_coverage"] = (
                    (stats["with_embeddings"] / stats["total_conversations"] * 100)
                    if stats["total_conversations"] > 0
                    else 0.0
                )

                # Get recent conversations (last 7 days)
                if db.is_temp_db:
                    with db.lock:
                        result = (
                            # DuckDB connection, not SQLAlchemy; the only interpolated
                            # value is a module-level table-name constant.
                            # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                            db._get_conn()
                            .execute(
                                f"""SELECT COUNT(*) FROM {CONVERSATIONS_TABLE}
                            WHERE timestamp > NOW() - INTERVAL '7 days'"""
                            )
                            .fetchone()
                        )
                        stats["recent_conversations"] = result[0] if result else 0
                else:
                    result = await asyncio.get_event_loop().run_in_executor(
                        None,
                        lambda: (
                            # DuckDB connection, not SQLAlchemy; the only interpolated
                            # value is a module-level table-name constant.
                            # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                            db._get_conn()
                            .execute(
                                f"""SELECT COUNT(*) FROM {CONVERSATIONS_TABLE}
                            WHERE timestamp > NOW() - INTERVAL '7 days'"""
                            )
                            .fetchone()
                        ),
                    )
                    stats["recent_conversations"] = result[0] if result else 0

                # Get unique projects
                projects_result = await db._execute_query(
                    f"SELECT DISTINCT project FROM {CONVERSATIONS_TABLE} WHERE project IS NOT NULL"
                )
                stats["projects"] = [
                    row[0] for row in projects_result if row and row[0]
                ]

        finally:
            db.close()

    except Exception as e:
        logger.exception("Failed to get conversation stats")
        stats["error"] = str(e)

    return stats
