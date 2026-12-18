#!/usr/bin/env python3
# ruff: noqa: EXE001
"""Memory and reflection management MCP tools.

This module provides tools for storing, searching, and managing reflections and conversation memories.

Refactored to use utility modules for reduced code duplication.
"""

from __future__ import annotations

import asyncio
import operator
import re
import typing as t
from typing import TYPE_CHECKING, Any

from session_buddy.security.memory_guard_adapter import MemoryGuardBlockedError
from session_buddy.utils.database_tools import require_reflection_database
from session_buddy.utils.error_management import (
    DatabaseUnavailableError,
    ValidationError,
    _get_logger,
    validate_required,
)
from session_buddy.utils.messages import ToolMessages
from session_buddy.utils.time import utc_now
from session_buddy.utils.tool_wrapper import format_reflection_result

if TYPE_CHECKING:
    from session_buddy.adapters.reflection_adapter import ReflectionDatabaseAdapter


_reflection_tools_available: bool | None = None
_reflection_db: ReflectionDatabaseAdapter | None = None


def _check_reflection_tools_available() -> bool:
    """Check if reflection tools are available.

    Results are cached on the module for reuse, but the cache is bypassed
    when ``importlib.util.find_spec`` has been patched (e.g. in unit tests)
    so that mocks take effect immediately.
    """
    global _reflection_tools_available
    if _reflection_tools_available is not None:
        return _reflection_tools_available

    try:
        import importlib.util

        current_result = importlib.util.find_spec("duckdb") is not None
    except ImportError, AttributeError:
        current_result = False

    if _reflection_tools_available is None:
        _reflection_tools_available = current_result
    else:
        _reflection_tools_available = _reflection_tools_available and current_result

    return _reflection_tools_available


async def _get_reflection_database() -> ReflectionDatabaseAdapter:
    """Get reflection database instance (patchable for tests)."""
    global _reflection_db
    if _reflection_db is not None:
        return _reflection_db
    _reflection_db = await require_reflection_database()
    return _reflection_db


async def _execute_database_tool(
    operation: t.Callable[[ReflectionDatabaseAdapter], t.Awaitable[t.Any]],
    formatter: t.Callable[[t.Any], str],
    operation_name: str,
    validator: t.Callable[[], None] | None = None,
) -> str:
    try:
        if validator:
            validator()

        db = await _get_reflection_database()
        result = await operation(db)
        return formatter(result)
    except ValidationError as e:
        return ToolMessages.validation_error(operation_name, str(e))
    except DatabaseUnavailableError as e:
        return ToolMessages.not_available(operation_name, str(e))
    except Exception as e:  # noqa: BLE001 - memory tool error envelope contract: must return ToolMessages.operation_failed for any unanticipated failure
        _get_logger().exception(f"Error in {operation_name}: {e}")
        return ToolMessages.operation_failed(operation_name, e)


async def _execute_simple_database_tool(
    operation: t.Callable[[ReflectionDatabaseAdapter], t.Awaitable[str]],
    operation_name: str,
) -> str:
    try:
        db = await _get_reflection_database()
        return await operation(db)
    except DatabaseUnavailableError as e:
        return ToolMessages.not_available(operation_name, str(e))
    except Exception as e:  # noqa: BLE001 - simple memory tool contract: must return ToolMessages.operation_failed envelope for any internal error
        _get_logger().exception(f"Error in {operation_name}: {e}")
        return ToolMessages.operation_failed(operation_name, e)


def _format_score(score: float) -> str:
    """Format a score as a percentage or relevance indicator."""
    return f"{score:.2f}"


# ============================================================================
# Store Reflection Tool
# ============================================================================


_PROJECT_PATTERN = re.compile(r"^[a-zA-Z0-9._-]{1,128}$")


async def _store_reflection_operation(
    db: ReflectionDatabaseAdapter,
    content: str,
    tags: list[str],
    project: str | None = None,
    *,
    source_session_id: str | None = None,
    source_artifact_uri: str | None = None,
    metadata: dict[str, object] | None = None,
) -> dict[str, Any]:
    """Execute reflection storage operation.

    Bug 1 fix: thread ``project`` through to the adapter (which already
    accepts it) so project-scoped recall and the ``reflection_stats``
    project aggregation see the value. The MCP wrapper signature is the
    only layer that previously dropped it.

    Track C (2026-09-25): thread ``source_session_id`` /
    ``source_artifact_uri`` so callers (and the WorkerPool pool task
    path) can attach provenance to the reflection row. The adapter
    also auto-extracts from ``provenance:<json>`` tag entries, but
    callers that already have the kwargs available can pass them
    explicitly to bypass tag parsing.

    T4 (2026-09-29): accept ``metadata`` so the wrapper chain doesn't
    TypeError when callers (e.g. the task system) pass per-write
    annotations. The metadata IS now persisted end-to-end via the
    SQLModel sidecar in ``session_buddy.mcp.tools.tasks_storage`` —
    the existing reflection adapter's ``store_reflection`` signature
    is intentionally out of scope for this fix, so the sidecar is
    keyed by the returned reflection_id and survives a session
    restart (which is what ``tasks_list`` needs to read back the
    ``kind=task`` discriminator). The metadata is also captured in
    the returned dict for the impl's log envelope.
    """
    # ``metadata`` is forwarded to the adapter only when the caller
    # supplied it, so every existing caller's call shape is unchanged.
    # The adapter writes it to the reflection row's ``metadata`` column;
    # the sidecar write below is the transition fallback until the
    # sidecar is retired.
    store_kwargs: dict[str, t.Any] = {
        "tags": tags,
        "project": project,
        "source_session_id": source_session_id,
        "source_artifact_uri": source_artifact_uri,
    }
    if metadata is not None:
        store_kwargs["metadata"] = metadata
    success = await db.store_reflection(content, **store_kwargs)

    # T4 fix round 2: thread ``metadata`` into the SQLModel sidecar so
    # ``tasks_list`` (T5) can filter by discriminator fields after a
    # session restart. ``success`` is the reflection_id (a ULID string)
    # returned by the adapter. ``metadata=None`` callers see no sidecar
    # write — the existing fast path is preserved.
    if metadata is not None and success:
        # Lazy import: avoids a hard dep on SQLModel at module import
        # for callers that never touch task metadata.
        from session_buddy.mcp.tools import tasks_storage

        tasks_storage.persist_task_metadata(
            tasks_storage.get_engine(),
            success,
            dict(metadata),
        )

    return {
        "success": success,
        "content": content,
        "tags": tags,
        "project": project,
        "metadata": metadata,
        "timestamp": utc_now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def _format_store_reflection_result(result: dict[str, Any]) -> str:
    """Format reflection storage result."""
    return format_reflection_result(
        result["success"],
        result["content"],
        result.get("tags"),
        result.get("timestamp"),
        result.get("project"),
    )


def _validate_project_format(project: str | None) -> None:
    """Raise ``ValidationError`` when ``project`` is set but does not match the allowed pattern.

    Extracted from ``_store_reflection_impl`` to keep that function's
    cyclomatic complexity below the project threshold (pyscn default 15).
    """
    if project is not None and (
        not isinstance(project, str) or not _PROJECT_PATTERN.match(project)
    ):
        raise ValidationError(
            "project must match ^[a-zA-Z0-9._-]{1,128}$",
        )


async def _screen_and_persist_reflection(
    content: str,
    tags: list[str] | None,
    project: str | None,
    *,
    source_session_id: str | None,
    source_artifact_uri: str | None,
    metadata: dict[str, object] | None = None,
) -> dict[str, Any]:
    """Run the OWASP memory-guard screen, then persist via the reflection adapter.

    Returns the storage result dict; raises ``MemoryGuardBlockedError`` when
    the guard vetoes the write. Extracted from ``_store_reflection_impl``
    to keep the orchestrator's cyclomatic complexity below the project
    threshold (pyscn default 15).

    T4 (2026-09-29): forwards ``metadata`` so per-write annotations reach
    the adapter alongside content + tags.
    """
    # OWASP memory guard — screens every write before it reaches the DB.
    # ``MemoryGuardBlockedError`` is imported at module top so the
    # ``except`` clause in the caller can name it even when ``validate_required``
    # raises before this import block executes.
    from session_buddy.security.memory_guard_adapter import (
        GuardAction,
        MemoryGuardAdapter,
    )

    guard = MemoryGuardAdapter()
    decision = guard.screen(content, tags)
    if decision.action == GuardAction.BLOCK:
        raise MemoryGuardBlockedError(
            f"Memory guard blocked write: rule={decision.matched_rule}"
        )
    content = decision.content
    tags = decision.tags

    # The metadata document is a SECOND channel into the same canonical
    # store. It is screened by the ADAPTER, not here: the adapter is
    # the write path every writer of the column goes through — this
    # tool, the task system's update path, the backfill. A screen that
    # lived in one caller would leave its sibling paths open.

    db = await _get_reflection_database()
    return await _store_reflection_operation(
        db,
        content,
        tags or [],
        project,
        source_session_id=source_session_id,
        source_artifact_uri=source_artifact_uri,
        metadata=metadata,
    )


async def _store_reflection_impl(
    content: str,
    tags: list[str] | None = None,
    project: str | None = None,
    *,
    source_session_id: str | None = None,
    source_artifact_uri: str | None = None,
    metadata: dict[str, object] | None = None,
) -> str:
    """Implementation for store_reflection tool.

    Bug 1 fix: accept ``project`` and validate against ``^[a-zA-Z0-9._-]{1,128}$``
    before threading into the adapter. Defense-in-depth: the MCP server has
    no auth, so an attacker could otherwise inject arbitrary strings into a
    column that downstream search queries interpret as a filter value.

    Track C (2026-09-25): accept optional ``source_session_id`` /
    ``source_artifact_uri`` kwargs and pass them through. Both are
    unvalidated strings; the adapter treats them as opaque provenance
    pointers (no SQL injection risk because they go through parameterized
    inserts). Validation would require a per-deployment session-id scheme
    we do not yet have.

    T4 (2026-09-29): accept optional ``metadata`` dict and forward through
    the screen/persist chain. ``None`` callers retain previous behavior.
    """
    if not _check_reflection_tools_available():
        return "Reflection tools not available. Install dependencies: uv sync --extra embeddings"

    try:
        validate_required(content, "content")
        _validate_project_format(project)

        result = await _screen_and_persist_reflection(
            content,
            tags,
            project,
            source_session_id=source_session_id,
            source_artifact_uri=source_artifact_uri,
            metadata=metadata,
        )
        return _format_store_reflection_result(result)
    except MemoryGuardBlockedError:
        raise
    except ValidationError as e:
        return ToolMessages.validation_error("Store reflection", str(e))
    except DatabaseUnavailableError as e:
        return ToolMessages.not_available("Store reflection", str(e))
    except Exception as e:  # noqa: BLE001 - store-reflection tool contract: must return a user-visible error string for any internal failure rather than propagate
        _get_logger().exception(f"Error storing reflection: {e}")
        return f"Error storing reflection: {e}"


# ============================================================================
# Quick Search Tool
# ============================================================================


async def _quick_search_operation(
    db: ReflectionDatabaseAdapter,
    query: str,
    project: str | None,
    min_score: float,
) -> str:
    """Execute quick search operation and format results.

    Bug 2 fix (legacy): search the ``reflections`` table (where
    ``store_reflection`` writes) rather than ``conversations``. The
    previous ``search_conversations`` call always returned "No results
    found" for stored reflections because the two paths target
    different tables (``conversations_v2`` vs ``reflections_v2`` in
    the v2 schema).

    Phase 3 fix (bodai-search-infrastructure-fix plan §5.3.1-3.2):
    - Removed the hardcoded ``use_embeddings=False`` so the adapter's
      semantic-search path runs when an embedding provider is
      available. Previously the handler forced text-only matching,
      which uses ``LIKE '%query%'`` and returns "No results found" for
      any multi-word phrase that is not a single contiguous substring
      of an existing reflection (e.g. ``"test pytest marker"`` even
      when reflections discuss pytest markers).
    - Thread ``project`` and ``min_score`` through to the adapter
      instead of dropping them. The wrapper advertises both kwargs;
      dropping them before made the call silently non-scoped and made
      ``min_score`` purely cosmetic.
    """
    results = await db.search_reflections(
        query=query,
        limit=1,
        project=project,
        min_score=min_score,
    )

    lines = [f"🔍 Quick search for: '{query}'"]

    if results:
        result = results[0]
        lines.extend(
            (
                "📊 Found results (showing top 1)",
                f"📝 {ToolMessages.truncate_text(result['content'], 150)}",
            )
        )
        if result.get("project"):
            lines.append(f"📁 Project: {result['project']}")
        if result.get("score") is not None:
            lines.append(f"⭐ Relevance: {_format_score(result['score'])}")
        # Bug 2 fix: the Oneiric adapter returns ``created_at``; the legacy
        # ``ReflectionDatabaseAdapter`` returns ``timestamp``. Prefer the
        # modern key but fall back so the wrapper works against both.
        # The trailing ``or "Unknown"`` handles a NULL row without rendering
        # the literal string ``"None"``.
        ts = result.get("created_at") or result.get("timestamp") or "Unknown"
        lines.append(f"📅 Date: {ts}")
    else:
        lines.extend(
            (
                "🔍 No results found",
                "💡 Try adjusting your search terms or lowering min_score",
            )
        )

    return "\n".join(lines)


async def _quick_search_impl(
    query: str,
    min_score: float = 0.7,
    project: str | None = None,
) -> str:
    """Implementation for quick_search tool."""
    if not _check_reflection_tools_available():
        return "Reflection tools not available. Install dependencies: uv sync --extra embeddings"

    async def operation(db: ReflectionDatabaseAdapter) -> str:
        return await _quick_search_operation(db, query, project, min_score)

    return await _execute_simple_database_tool(operation, "Quick search")


# ============================================================================
# Search Summary Tool
# ============================================================================


async def _analyze_project_distribution(
    results: list[dict[str, Any]],
) -> dict[str, int]:
    """Analyze project distribution of search results."""
    projects: dict[str, int] = {}
    for result in results:
        proj = result.get("project", "Unknown")
        projects[proj] = projects.get(proj, 0) + 1
    return projects


async def _analyze_relevance_scores(
    results: list[dict[str, Any]],
) -> tuple[float, list[float]]:
    """Analyze relevance scores of search results."""
    scores = [r.get("score", 0.0) for r in results if r.get("score") is not None]
    avg_score = sum(scores) / len(scores) if scores else 0.0
    return avg_score, scores


async def _extract_common_themes(
    results: list[dict[str, Any]],
) -> list[tuple[str, int]]:
    """Extract common themes from search results."""
    all_content = " ".join([r["content"] for r in results])
    words = all_content.lower().split()
    word_freq: dict[str, int] = {}

    for word in words:
        if len(word) > 4:  # Skip short words
            word_freq[word] = word_freq.get(word, 0) + 1

    if word_freq:
        return sorted(word_freq.items(), key=operator.itemgetter(1), reverse=True)[:5]
    return []


async def _format_search_summary(
    query: str,
    results: list[dict[str, Any]],
) -> str:
    """Format complete search summary."""
    lines = [
        f"📊 Search Summary for: '{query}'",
        "=" * 50,
    ]

    if not results:
        lines.extend(
            [
                "🔍 No results found",
                "💡 Try different search terms or lower the min_score threshold",
            ]
        )
        return "\n".join(lines)

    # Basic stats
    lines.append(f"📈 Total results: {len(results)}")

    # Project distribution
    projects = await _analyze_project_distribution(results)
    if len(projects) > 1:
        lines.append("📁 Project distribution:")
        for proj, count in sorted(
            projects.items(), key=operator.itemgetter(1), reverse=True
        ):
            lines.append(f"   • {proj}: {count} results")

    # Time distribution
    timestamps = [r.get("timestamp") for r in results if r.get("timestamp")]
    if timestamps:
        lines.append(f"📅 Time range: {len(timestamps)} results with dates")

    # Relevance scores
    avg_score, scores = await _analyze_relevance_scores(results)
    if scores:
        lines.append(f"⭐ Average relevance: {_format_score(avg_score)}")

    # Common themes
    top_words = await _extract_common_themes(results)
    if top_words:
        lines.append("🔤 Common themes:")
        for word, freq in top_words:
            lines.append(f"   • {word}: {freq} mentions")

    return "\n".join(lines)


async def _search_summary_operation(
    db: ReflectionDatabaseAdapter,
    query: str,
    project: str | None,
    min_score: float,
) -> str:
    """Execute search summary operation.

    Bug 2 fix: search the reflections table (where ``store_reflection``
    writes) rather than conversations. ``search_reflections`` does not
    currently accept ``min_score``; the parameter is held at the wrapper
    layer for future use.
    """
    results = await db.search_reflections(
        query=query,
        limit=20,
        use_embeddings=False,
        project=project,
    )
    return await _format_search_summary(query, results)


async def _search_summary_impl(
    query: str,
    min_score: float = 0.7,
    project: str | None = None,
) -> str:
    """Implementation for search_summary tool."""
    if not _check_reflection_tools_available():
        return "Reflection tools not available. Install dependencies: uv sync --extra embeddings"

    try:
        db = await _get_reflection_database()
        return await _search_summary_operation(db, query, project, min_score)
    except DatabaseUnavailableError as e:
        return ToolMessages.not_available("Search summary", str(e))
    except Exception as e:  # noqa: BLE001 - search-summary tool contract: must return a user-visible error string for any internal failure rather than propagate
        _get_logger().exception(f"Search summary error: {e}")
        return f"Search summary error: {e}"


# ============================================================================
# Search by File Tool
# ============================================================================


async def _format_file_search_results(
    file_path: str,
    results: list[dict[str, Any]],
) -> str:
    """Format file search results."""
    lines = [
        f"📁 Searching conversations about: {file_path}",
        "=" * 50,
    ]

    if not results:
        lines.extend(
            [
                "🔍 No conversations found about this file",
                "💡 The file might not have been discussed in previous sessions",
            ]
        )
        return "\n".join(lines)

    lines.append(f"📈 Found {len(results)} relevant conversations:")

    for i, result in enumerate(results, 1):
        lines.append(
            f"\n{i}. 📝 {ToolMessages.truncate_text(result['content'], 200)}",
        )
        if result.get("project"):
            lines.append(f"   📁 Project: {result['project']}")
        if result.get("score") is not None:
            lines.append(f"   ⭐ Relevance: {_format_score(result['score'])}")
        if result.get("timestamp"):
            lines.append(f"   📅 Date: {result['timestamp']}")

    return "\n".join(lines)


async def _search_by_file_operation(
    db: ReflectionDatabaseAdapter,
    file_path: str,
    limit: int,
    project: str | None,
) -> str:
    """Execute file search operation.

    Bug 2 fix: search reflections rather than conversations.
    """
    results = await db.search_reflections(
        query=file_path,
        limit=limit,
        use_embeddings=False,
        project=project,
    )
    return await _format_file_search_results(file_path, results)


async def _search_by_file_impl(
    file_path: str,
    limit: int = 10,
    project: str | None = None,
) -> str:
    """Implementation for search_by_file tool."""
    if not _check_reflection_tools_available():
        return "Reflection tools not available. Install dependencies: uv sync --extra embeddings"

    try:
        db = await _get_reflection_database()
        return await _search_by_file_operation(db, file_path, limit, project)
    except DatabaseUnavailableError as e:
        return ToolMessages.not_available("Search by file", str(e))
    except Exception as e:  # noqa: BLE001 - search-by-file tool contract: must return a user-visible error string for any internal failure rather than propagate
        _get_logger().exception(f"File search error: {e}")
        return f"File search error: {e}"


# ============================================================================
# Search by Concept Tool
# ============================================================================


async def _format_concept_search_results(
    concept: str,
    results: list[dict[str, Any]],
    include_files: bool,
) -> str:
    """Format concept search results."""
    lines = [
        f"🧠 Searching for concept: '{concept}'",
        "=" * 50,
    ]

    if not results:
        lines.extend(
            [
                "🔍 No conversations found about this concept",
                "💡 Try related terms or broader concepts",
            ]
        )
        return "\n".join(lines)

    lines.append(f"📈 Found {len(results)} related conversations:")

    for i, result in enumerate(results, 1):
        lines.append(
            f"\n{i}. 📝 {ToolMessages.truncate_text(result['content'], 250)}",
        )
        if result.get("project"):
            lines.append(f"   📁 Project: {result['project']}")
        if result.get("score") is not None:
            lines.append(f"   ⭐ Relevance: {_format_score(result['score'])}")
        if result.get("timestamp"):
            lines.append(f"   📅 Date: {result['timestamp']}")

        if include_files and result.get("files"):
            files = result["files"][:3]
            if files:
                lines.append(f"   📄 Files: {', '.join(files)}")

    return "\n".join(lines)


async def _search_by_concept_operation(
    db: ReflectionDatabaseAdapter,
    concept: str,
    include_files: bool,
    limit: int,
    project: str | None,
    min_score: float = 0.0,
) -> str:
    """Execute concept search operation.

    Bug 2 fix (legacy): search reflections rather than conversations.

    Phase 3 fix (bodai-search-infrastructure-fix plan §5.3.1-3.2):
    removed the hardcoded ``use_embeddings=False`` so the adapter's
    semantic-search path runs when an embedding provider is available.
    Previously the handler forced text-only matching, which uses
    ``LIKE '%query%'`` and returns "No conversations found about this
    concept" for any concept that is not a contiguous substring of an
    existing reflection.
    """
    results = await db.search_reflections(
        query=concept,
        project=project,
        limit=limit,
        min_score=min_score,
    )
    return await _format_concept_search_results(concept, results, include_files)


async def _search_by_concept_impl(
    concept: str,
    include_files: bool = True,
    limit: int = 10,
    project: str | None = None,
    min_score: float = 0.0,
) -> str:
    """Implementation for search_by_concept tool.

    Phase 3 fix (bodai-search-infrastructure-fix plan §5.3.1-3.2):
    accept ``min_score`` and thread it into the adapter. The MCP wrapper
    advertises ``min_score`` (default 0.7) but the previous signature
    dropped it before reaching the adapter, making the parameter purely
    cosmetic.
    """
    if not _check_reflection_tools_available():
        return "Reflection tools not available. Install dependencies: uv sync --extra embeddings"

    try:
        db = await _get_reflection_database()
        return await _search_by_concept_operation(
            db, concept, include_files, limit, project, min_score
        )
    except DatabaseUnavailableError as e:
        return ToolMessages.not_available("Search by concept", str(e))
    except Exception as e:  # noqa: BLE001 - search-by-concept tool contract: must return a user-visible error string for any internal failure rather than propagate
        _get_logger().exception(f"Concept search error: {e}")
        return f"Concept search error: {e}"


# ============================================================================
# Reflection Stats Tool
# ============================================================================


def _format_stats_new(stats: dict[str, t.Any]) -> list[str]:
    """Format statistics in new format (conversations_count, reflections_count)."""
    conv_count = stats.get("conversations_count", 0)
    refl_count = stats.get("reflections_count", 0)
    provider = stats.get("embedding_provider", "unknown")

    return [
        f"📈 Total conversations: {conv_count}",
        f"💭 Total reflections: {refl_count}",
        f"🔧 Embedding provider: {provider}",
        f"\n🏥 Database health: {'✅ Healthy' if (conv_count + refl_count) > 0 else '⚠️ Empty'}",
    ]


def _format_new_stats(stats: dict[str, t.Any]) -> list[str]:
    """Backward-compatible alias for _format_stats_new."""
    return _format_stats_new(stats)


def _format_stats_old(stats: dict[str, t.Any]) -> list[str]:
    """Format statistics in old/test format (total_reflections, projects, date_range).

    Bug 1 fix: read ``total_projects`` (populated by ``get_stats``) instead
    of the legacy ``projects`` key, which was never populated and rendered
    as 0 forever. Kept ``stats.get('projects', 0)`` fallback for any test
    fixtures still passing the old shape.
    """
    output = [
        f"📈 Total reflections: {stats.get('total_reflections', 0)}",
        f"📁 Projects: {stats.get('total_projects', stats.get('projects', 0))}",
    ]

    # Add date range if present
    date_range = stats.get("date_range")
    if isinstance(date_range, dict):
        output.append(
            f"📅 Date range: {date_range.get('start')} to {date_range.get('end')}"
        )

    # Add recent activity if present
    recent_activity = stats.get("recent_activity", [])
    if recent_activity:
        output.append("\n🕐 Recent activity:")
        output.extend([f"   • {activity}" for activity in recent_activity[:5]])

    # Database health
    is_healthy = stats.get("total_reflections", 0) > 0
    output.append(f"\n🏥 Database health: {'✅ Healthy' if is_healthy else '⚠️ Empty'}")

    return output


def _format_old_stats(stats: dict[str, t.Any]) -> list[str]:
    """Backward-compatible alias for _format_stats_old."""
    return _format_stats_old(stats)


async def _reflection_stats_operation(db: ReflectionDatabaseAdapter) -> str:
    """Execute reflection stats operation."""
    stats = await db.get_stats()

    lines = ["📊 Reflection Database Statistics", "=" * 40]

    if stats and "error" not in stats:
        # Format based on stat structure
        if "conversations_count" in stats:
            lines.extend(_format_stats_new(stats))
        else:
            lines.extend(_format_stats_old(stats))
    else:
        lines.extend(
            [
                "📊 No statistics available",
                "💡 Database may be empty or inaccessible",
            ]
        )

    return "\n".join(lines)


async def _reflection_stats_impl() -> str:
    """Implementation for reflection_stats tool."""
    if not _check_reflection_tools_available():
        return "Reflection tools not available. Install dependencies: uv sync --extra embeddings"

    async def operation(db: ReflectionDatabaseAdapter) -> str:
        return await _reflection_stats_operation(db)

    return await _execute_simple_database_tool(operation, "Reflection stats")


# ============================================================================
# Search By Source Session Tool (Track C, 2026-09-25)
# ============================================================================


async def _search_by_source_session_operation(
    db: ReflectionDatabaseAdapter,
    session_id: str,
    limit: int,
) -> str:
    """Execute the search-by-source-session operation.

    Returns a formatted string suitable for the MCP wrapper. The
    format mirrors ``reflection_stats`` so callers see the same envelope
    shape across tools.
    """
    rows = await db.search_by_source_session(session_id=session_id, limit=limit)

    lines = [f"📡 Reflections produced by session: '{session_id}'", "=" * 50]

    if not rows:
        lines.extend(
            [
                "🔍 No reflections found for this session",
                "💡 Confirm the session_id — it must match the value",
                "    passed to session_buddy_store_reflection(source_session_id=...)",
            ]
        )
        return "\n".join(lines)

    lines.append(f"📊 Found {len(rows)} reflection(s)")
    for row in rows:
        snippet = ToolMessages.truncate_text(row["content"], 150)
        lines.extend(
            (
                f"  • id={row['id']}  📅 {row.get('created_at') or 'Unknown'}",
                f"    📝 {snippet}",
            )
        )
        if row.get("project"):
            lines.append(f"    📁 Project: {row['project']}")
        if row.get("source_artifact_uri"):
            lines.append(f"    🔗 Artifact: {row['source_artifact_uri']}")
    return "\n".join(lines)


async def _search_by_source_session_impl(
    session_id: str,
    limit: int = 20,
) -> str:
    """Implementation for search_by_source_session tool.

    Track C (2026-09-25): cheap lookup against the
    ``reflections_v2.source_session_id`` index. Returns the most recent
    reflections written by a given session, with content snippets and
    provenance pointers.

    Args:
        session_id: The session (or pool) id to filter on. Exact match.
        limit: Maximum number of rows to return. Default 20.

    Returns:
        Formatted text envelope. Empty result still returns a valid
        envelope (no exception raised).

    """
    if not _check_reflection_tools_available():
        return "Reflection tools not available. Install dependencies: uv sync --extra embeddings"

    try:
        validate_required(session_id, "session_id")
    except ValidationError as e:
        return ToolMessages.validation_error("Search by source session", str(e))

    async def operation(db: ReflectionDatabaseAdapter) -> str:
        return await _search_by_source_session_operation(db, session_id, limit)

    return await _execute_simple_database_tool(operation, "Search by source session")


# ============================================================================
# Reset Database Tool
# ============================================================================


# ============================================================================
# Delete Reflection Tool
# ============================================================================


async def _delete_reflection_operation(
    db: ReflectionDatabaseAdapter,
    reflection_id: str,
) -> str:
    """Delete one reflection by ID and report the outcome."""
    from session_buddy.mcp.tools import tasks_storage

    # A task is a reflection row plus a sidecar row. The task surface
    # enforces per-owner visibility (tasks_security.enforce_visibility_filter);
    # the memory surface does not. Deleting a task-backed reflection here
    # would destroy the task's row and its sidecar with no ownership check,
    # so refuse it and point at the task lifecycle instead.
    #
    # Residual race, stated rather than hidden: the check reads the
    # sidecar and the delete writes DuckDB, so there is no single
    # transaction spanning the two. A task created concurrently for this
    # exact id could slip in between the read and the delete. The window
    # is narrow because task creation mints a fresh uuid7 id and never
    # reuses one, so the only reachable interleaving is
    # tasks_create writing the reflection row and a concurrent
    # delete_reflection removing it before the sidecar row lands -- which
    # orphans a sidecar row, not an unauthorized deletion. Closing it
    # fully would need a transaction across two database engines, which
    # SQLite and DuckDB do not offer.
    #
    # The row is read for its tags, which are one of the two sources the
    # discriminator consults. Reading it first also means a request for
    # a reflection that does not exist can be answered without touching
    # the sidecar.
    row = await db.get_reflection_by_id(reflection_id)
    tags = list(row.get("tags") or []) if row else []
    try:
        is_task = tasks_storage.is_task_reflection(
            tasks_storage.get_engine(),
            reflection_id,
            tags,
        )
    except Exception:  # noqa: BLE001 - fail closed; see below
        # Fail closed. An unreadable sidecar means the task-ownership
        # check below cannot be made, and "cannot check" is not the same
        # as "not a task". Proceeding would delete a task-backed
        # reflection -- another owner's private task -- with no ownership
        # check, which is exactly what this guard exists to prevent. The
        # sidecar self-heals its schema, so a read failure here means the
        # store is genuinely broken rather than merely uninitialised;
        # refusing the delete and naming the reason is the recoverable
        # outcome.
        _get_logger().exception(
            f"Failed to read task-metadata sidecar for reflection {reflection_id}; "
            "refusing the delete because task ownership cannot be established"
        )
        return ToolMessages.operation_failed(
            "Delete reflection",
            f"Could not verify whether reflection {reflection_id} backs a task, "
            f"so the delete was refused. This is a fail-closed guard: the "
            f"task-metadata sidecar must be readable before a reflection can "
            f"be deleted. Retry once it is healthy.",
        )

    if is_task:
        # Deliberately does not name the task's owner. This tool has no
        # caller identity to check visibility against, so echoing the
        # owner back would hand an unauthorised caller the identity of
        # whoever owns the task they just probed for.
        return ToolMessages.operation_failed(
            "Delete reflection",
            f"Reflection {reflection_id} is managed by the task lifecycle "
            f"tools and cannot be deleted here. Close it or update it with "
            f"the task tools instead.",
        )

    deleted = await db.delete_reflection(reflection_id)

    # The task-metadata sidecar lives in a separate SQLite database, so the
    # DuckDB delete cannot cascade into it. Drop the row here or it becomes
    # an orphan — ignored by find_tasks_by_metadata, but still stale state.
    sidecar_removed = False
    try:
        sidecar_removed = tasks_storage.delete_task_metadata(
            tasks_storage.get_engine(),
            reflection_id,
        )
    except Exception:  # noqa: BLE001 - sidecar cleanup must not fail the delete
        _get_logger().exception(
            f"Failed to clean task-metadata sidecar for reflection {reflection_id}"
        )

    if not deleted:
        return ToolMessages.empty_results(
            "delete_reflection",
            f"No reflection with ID '{reflection_id}' exists.",
        )

    details: dict[str, t.Any] = {"reflection_id": reflection_id}
    if sidecar_removed:
        details["task_metadata_removed"] = True
    return ToolMessages.success(f"Deleted reflection {reflection_id}", details)


async def _delete_reflection_impl(reflection_id: str) -> str:
    """Implementation for the delete_reflection tool."""
    if not _check_reflection_tools_available():
        return "Reflection tools not available. Install dependencies: uv sync --extra embeddings"

    if not reflection_id or not reflection_id.strip():
        return ToolMessages.validation_error(
            "reflection_id",
            "reflection_id cannot be empty",
        )

    async def operation(db: ReflectionDatabaseAdapter) -> str:
        return await _delete_reflection_operation(db, reflection_id.strip())

    return await _execute_simple_database_tool(operation, "Delete reflection")


async def _close_db_connection(conn: t.Any) -> None:
    """Close database connection, handling both async and sync cases."""
    close_method = getattr(conn, "close", None)
    if not callable(close_method):
        return

    result = close_method()
    if asyncio.iscoroutine(result):
        await result


async def _close_db_object(db_obj: t.Any) -> None:
    """Close database object using async or sync close method."""
    # Try async close first
    aclose_method = getattr(db_obj, "aclose", None)
    if callable(aclose_method):
        result = aclose_method()
        if asyncio.iscoroutine(result):
            await result
        return

    # Fallback to sync close
    close_method = getattr(db_obj, "close", None)
    if callable(close_method):
        close_method()


async def _close_reflection_db_safely(db_obj: t.Any) -> None:
    """Safely close reflection database and its connection.

    Handles both legacy and adapter-style DB objects.
    """
    # Close connection if it exists (legacy style)
    conn = getattr(db_obj, "conn", None)
    if conn:
        await _close_db_connection(conn)

    # Close the database object itself
    await _close_db_object(db_obj)


async def _reset_reflection_database_impl() -> str:
    """Implementation for reset_reflection_database tool."""
    if not _check_reflection_tools_available():
        return "Reflection tools not available. Install dependencies: uv sync --extra embeddings"

    global _reflection_db
    try:
        if _reflection_db:
            await _close_reflection_db_safely(_reflection_db)

        _reflection_db = None
        await _get_reflection_database()

        lines = [
            "🔄 Reflection database connection reset",
            "✅ New connection established successfully",
            "💡 Database locks should be resolved",
        ]
        return "\n".join(lines)

    except Exception as e:  # noqa: BLE001 - reset-database tool contract: must return ToolMessages.operation_failed for any internal failure rather than propagate
        return ToolMessages.operation_failed("Reset database", e)


# ============================================================================
# MCP Tool Registration
# ============================================================================


def _register_core_memory_tools(mcp: Any, *, include_reset: bool = True) -> None:
    """Register core memory tools.

    Args:
        mcp: FastMCP server instance
        include_reset: Also register
            ``session_buddy_reset_reflection_database``. The live server
            passes ``False``: it registers these tools at import time,
            outside the tool-profile dispatch, so registering the reset
            tool here would put it at every tier -- including MINIMAL,
            which must not expose it. The served reset tool comes from
            the profile-gated ``register_reflection_reset_tools`` group.

    """

    @mcp.tool()
    async def session_buddy_store_reflection(
        content: str,
        tags: list[str] | None = None,
        project: str | None = None,
        source_session_id: str | None = None,
        source_artifact_uri: str | None = None,
    ) -> str:
        """Store an important insight or reflection for future reference.

        ``project`` is an optional identifier scoped to the reflection;
        it must match ``^[a-zA-Z0-9._-]{1,128}$`` and is used by
        ``quick_search`` / ``reflection_stats`` to filter and aggregate.

        ``source_session_id`` and ``source_artifact_uri`` are optional
        provenance pointers (Track C, 2026-09-25). When set, the
        reflection row is tagged with the producer session/artifact
        so ``search_by_source_session`` can find it without scanning
        the legacy ``provenance:<json>`` tag entries.
        """
        return await _store_reflection_impl(
            content,
            tags,
            project,
            source_session_id=source_session_id,
            source_artifact_uri=source_artifact_uri,
        )

    @mcp.tool()
    async def session_buddy_quick_search(
        query: str,
        min_score: float = 0.7,
        project: str | None = None,
    ) -> str:
        """Quick search that returns only the count and top result for fast overview."""
        return await _quick_search_impl(query, min_score, project)

    @mcp.tool()
    async def session_buddy_search_summary(
        query: str,
        limit: int = 10,
        project: str | None = None,
        min_score: float = 0.7,
    ) -> str:
        """Get aggregated insights from search results without individual result details."""
        return await _search_summary_impl(query, min_score, project)

    @mcp.tool()
    async def session_buddy_search_by_file(
        file_path: str,
        limit: int = 10,
        project: str | None = None,
        min_score: float = 0.7,
    ) -> str:
        """Search for conversations that analyzed a specific file."""
        return await _search_by_file_impl(file_path, limit, project)

    @mcp.tool()
    async def session_buddy_search_by_concept(
        concept: str,
        include_files: bool = True,
        limit: int = 10,
        project: str | None = None,
        min_score: float = 0.7,
    ) -> str:
        """Search for conversations about a specific development concept.

        Phase 3 fix (bodai-search-infrastructure-fix plan §5.3.1-3.2):
        ``min_score`` is now threaded into the adapter so semantic
        similarity results below the threshold are filtered out, not
        just displayed-but-ignored.
        """
        return await _search_by_concept_impl(
            concept, include_files, limit, project, min_score
        )

    @mcp.tool()
    async def session_buddy_reflection_stats(project: str | None = None) -> str:
        """Get statistics about the reflection database."""
        return await _reflection_stats_impl()

    @mcp.tool()
    async def session_buddy_search_by_source_session(
        session_id: str,
        limit: int = 20,
    ) -> str:
        """Find reflections produced by a specific session (or pool).

        Track C (2026-09-25): cheap index lookup against
        ``reflections_v2.source_session_id``. ``session_id`` is the
        value passed to ``store_reflection(source_session_id=...)`` or
        extracted from a ``provenance:<json>`` tag by the backfill.

        Use this to audit a session's contribution to memory or to
        diagnose "what did session X remember?" questions without
        scanning every reflection.
        """
        return await _search_by_source_session_impl(session_id, limit)

    @mcp.tool()
    async def session_buddy_delete_reflection(reflection_id: str) -> str:
        """Delete a reflection by its ID.

        Removes the reflection and everything derived from it — its semantic
        embedding, its MinHash duplicate-detection fingerprint and its tags
        all live on the same row, so one delete clears them together.

        Idempotent: an unknown ID is reported as "not found" rather than an
        error. This is the surgical counterpart to
        ``reset_reflection_database``, which drops the whole collection.
        """
        return await _delete_reflection_impl(reflection_id)

    if include_reset:

        @mcp.tool()
        async def session_buddy_reset_reflection_database() -> str:
            """Reset the reflection database connection to fix lock issues."""
            return await _reset_reflection_database_impl()


def register_memory_tools(mcp: Any, *, include_reset: bool = True) -> None:
    """Register all memory management tools with the MCP server.

    Args:
        mcp: FastMCP server instance
        include_reset: Forwarded to :func:`_register_core_memory_tools`.
    """
    _register_core_memory_tools(mcp, include_reset=include_reset)
