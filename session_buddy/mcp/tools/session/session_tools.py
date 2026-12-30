#!/usr/bin/env python3
# ruff: noqa: EXE001
"""Session management MCP tools.

This module provides tools for managing Claude session lifecycle including
initialization, checkpoints, and cleanup.

Refactored to use utility modules for reduced code duplication.
"""

from __future__ import annotations

import asyncio
import asyncio.coroutines
import shutil
import subprocess  # nosec B404
import time
from collections.abc import Coroutine as _CoroutineABC
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

# Backward-compatibility shim: ``asyncio.coroutines.Coroutine`` was removed in
# Python 3.11. Tests written against older Python still reference the alias;
# restore it as a pointer to ``collections.abc.Coroutine`` so legacy isinstance
# checks succeed without modifying the test suite.
if not hasattr(asyncio.coroutines, "Coroutine"):
    asyncio.coroutines.Coroutine = _CoroutineABC  # ty: ignore[missing-attribute]

from session_buddy.di import get_sync_typed
from session_buddy.di.container import depends

if TYPE_CHECKING:
    from mcp_common.fastmcp import FastMCP

from session_buddy import __version__ as _session_buddy_version
from session_buddy.core import SessionLifecycleManager
from session_buddy.storage.akosha_config import AkoshaSyncConfig
from session_buddy.utils.error_management import _get_logger

_PING_START_TIME: float = time.monotonic()


def should_suggest_compact() -> tuple[bool, str]:
    """Re-export of should_suggest_compact for test patching.

    Delegates to the real implementation in server_optimized, but
    is defined at module level so tests can patch it by name.
    """
    from session_buddy.server_optimized import should_suggest_compact as _impl

    return _impl()


@dataclass
class SessionOutputBuilder:
    """Centralized output formatting with consistent styling."""

    sections: list[str] = field(default_factory=list)

    def add_header(self, title: str, separator_char: str = "=") -> None:
        """Add formatted header."""
        separator = separator_char * len(title)
        self.sections.extend([title, separator])

    def add_section(self, title: str, items: list[str]) -> None:
        """Add formatted section with items."""
        if title:
            self.sections.append(f"\n{title}:")
        self.sections.extend(items)

    def add_status_item(self, name: str, status: bool, value: str = "") -> None:
        """Add status indicator item."""
        icon = "✅" if status else "❌"
        display = f"   • {name}: {icon}"
        if value:
            display += f" {value}"
        self.sections.append(display)

    def add_simple_item(self, item: str) -> None:
        """Add simple item."""
        self.sections.append(item)

    def build(self) -> str:
        """Build final output string."""
        return "\n".join(self.sections)


@dataclass
class SessionSetupResults:
    """Results from session setup operations."""

    uv_setup: list[str] = field(default_factory=list)
    shortcuts_result: dict[str, Any] = field(default_factory=dict)
    recommendations: list[str] = field(default_factory=list)


# ============================================================================
# Service Resolution
# ============================================================================


def _get_session_manager() -> SessionLifecycleManager:
    """Get or create SessionLifecycleManager instance.

    Note:
        Uses the Oneiric-backed service container for singleton resolution.

    """
    with suppress(Exception):
        manager = get_sync_typed(SessionLifecycleManager)
        if isinstance(manager, SessionLifecycleManager):
            return manager

    manager = SessionLifecycleManager()
    depends.set(SessionLifecycleManager, manager)
    return manager


def _queue_akosha_sync_background() -> None:
    """Queue Akosha sync as background task without blocking session end.

    This function creates a background asyncio task that uploads memories
    to Akosha after session end completes. The upload happens asynchronously
    and does not block session cleanup.

    Example:
        >>> result = await _get_session_manager().end_session(working_dir)
        >>> _queue_akosha_sync_background()
        # Upload continues in background, session end completes immediately
    """
    try:
        import asyncio

        import session_buddy.settings as settings_module

        # Check if Akosha sync is enabled
        settings = settings_module.get_settings()
        config = AkoshaSyncConfig.from_settings(settings)

        if not config.upload_on_session_end:
            logger = _get_logger()
            logger.debug(
                "Akosha auto-upload disabled (akosha_upload_on_session_end=False)"
            )
            return

        # Create background task
        asyncio.create_task(
            _akosha_sync_background_task(),
            name="akosha_sync_upload",
        )

        logger = _get_logger()
        logger.info("✅ Akosha sync queued (background task)")

    except Exception:
        logger = _get_logger()
        logger.exception("Failed to queue Akosha sync")


async def _akosha_sync_background_task() -> None:
    """Background sync task for uploading memories to Akosha.

    This task runs in the background after session end and uploads
    reflection and knowledge graph databases to Akosha using the
    configured sync method (cloud → HTTP fallback).

    Errors are logged but do not affect session end completion.
    """
    try:
        from session_buddy.settings import get_settings
        from session_buddy.storage.akosha_config import AkoshaSyncConfig
        from session_buddy.storage.akosha_sync import HybridAkoshaSync

        logger = _get_logger()
        logger.info("🔄 Starting Akosha sync (background)")

        # Load configuration
        settings = get_settings()
        config = AkoshaSyncConfig.from_settings(settings)

        # Create sync orchestrator
        sync = HybridAkoshaSync(config)

        # Perform sync
        result = await sync.sync_memories(force_method="auto")

        if result["success"]:
            logger.info(
                f"✅ Akosha sync complete: method={result['method']}, "
                f"files={len(result['files_uploaded'])}, "
                f"bytes={result['bytes_transferred']:,}"
            )
        else:
            logger.warning(
                f"⚠️ Akosha sync failed: {result.get('error', 'Unknown error')}"
            )

    except Exception:
        logger = _get_logger()
        logger.exception("❌ Akosha sync background task failed")


# ============================================================================
# Session Shortcuts Management
# ============================================================================


def _create_session_shortcuts() -> dict[str, Any]:
    """Create Claude Code slash command shortcuts for session management.

    Creates /start, /checkpoint, and /end shortcuts in ~/.claude/commands/
    that map to session-mgmt MCP tools.

    Returns:
        Dict with 'created' bool, 'existed' bool, and 'shortcuts' list

    """
    claude_home = Path.home() / ".claude"
    commands_dir = claude_home / "commands"

    # Create commands directory if it doesn't exist
    commands_dir.mkdir(parents=True, exist_ok=True)

    shortcuts = {
        "start": {
            "file": "start.md",
            "content": """---
description: Start session management for current project
---

Please use the `mcp__session-buddy__session_buddy_start` tool to initialize session management for the current project.

This will:
1. Set up session tracking for the git repository
2. Initialize conversation memory and context
3. Prepare the project for enhanced Claude Code workflows
4. Install UV dependencies and automation tools
5. Create session management slash command shortcuts
""",
        },
        "checkpoint": {
            "file": "checkpoint.md",
            "content": """---
argument-hint: [checkpoint-name]
description: Create a session checkpoint with progress summary
---

Please use the `mcp__session-buddy__session_buddy_checkpoint` tool to create a session checkpoint.

This command will:
1. Create a checkpoint of the current development session
2. Analyze code quality and calculate quality scores
3. Summarize progress made so far
4. Document any pending tasks or context
5. Prepare for seamless session resumption

The tool will analyze the working directory and provide comprehensive quality metrics.
""",
        },
        "end": {
            "file": "end.md",
            "content": """---
description: End current session with cleanup and summary
---

Please use the `mcp__session-buddy__session_buddy_end` tool to gracefully end the current session.

This will:
1. Create a final checkpoint of all work completed
2. Generate session summary and insights
3. Clean up temporary resources
4. Prepare handoff documentation for next session
5. Store final quality metrics and learning data

If the Bodai-Kit `bodai_kit_handoff` tool is available in this session, also leave a short handoff there before ending: `title`, `content` (what was done, current state, blockers, next step), and `project` when it applies. That handoff is what the next Bodai-Kit session reads on wake.
""",
        },
    }

    created_shortcuts = []
    existing_shortcuts = []

    for shortcut_name, shortcut_data in shortcuts.items():
        shortcut_path = commands_dir / shortcut_data["file"]

        if shortcut_path.exists():
            existing_shortcuts.append(shortcut_name)
        else:
            try:
                shortcut_path.write_text(shortcut_data["content"])
                created_shortcuts.append(shortcut_name)
                _get_logger().info(f"Created slash command shortcut: /{shortcut_name}")
            except OSError as e:
                _get_logger().exception(
                    f"Failed to create shortcut /{shortcut_name}: {e}",
                )

    return {
        "created": bool(created_shortcuts),
        "existed": bool(existing_shortcuts) and not created_shortcuts,
        "shortcuts": created_shortcuts or existing_shortcuts,
    }


# ============================================================================
# Working Directory Detection
# ============================================================================


def _check_environment_variables() -> str | None:
    """Check for Claude Code environment variables."""
    import os

    for env_var in ("CLAUDE_WORKING_DIR", "CLIENT_PWD", "CLAUDE_PROJECT_DIR"):
        if env_var in os.environ:
            client_dir = os.environ[env_var]
            if client_dir and Path(client_dir).exists():
                return client_dir
    return None


def _check_working_dir_file() -> str | None:
    """Check for the temporary file used by Claude's auto-start scripts."""
    import tempfile

    working_dir_file = Path(tempfile.gettempdir()) / "claude-git-working-dir"
    if working_dir_file.exists():
        with suppress(OSError, PermissionError, ValueError, UnicodeDecodeError):
            stored_dir = working_dir_file.read_text().strip()
            # Only use if it's NOT the session-mgmt-mcp server directory
            if (
                stored_dir
                and Path(stored_dir).exists()
                and not stored_dir.endswith("session-mgmt-mcp")
            ):
                return stored_dir
    return None


def _check_parent_process_cwd() -> str | None:
    """Check parent process working directory (advanced)."""
    with suppress(ImportError, Exception):
        import psutil

        parent_process = psutil.Process().parent()
        if parent_process:
            parent_cwd = parent_process.cwd()
            # Only use if it's a different directory and exists
            if (
                parent_cwd
                and Path(parent_cwd).exists()
                and parent_cwd != str(Path.cwd())
                and not parent_cwd.endswith("session-mgmt-mcp")
            ):
                return parent_cwd
    return None


def _is_git_repository(repo_path: Path) -> bool:
    """Check if a path is a git repository."""
    return repo_path.is_dir() and (repo_path / ".git").exists()


def _safe_get_mtime(repo_path: Path) -> float | None:
    """Safely get modification time of a repository."""
    try:
        return repo_path.stat().st_mtime
    except OSError, Exception:  # noqa: BLE001 - defensive read for fs races / permission errors
        return None


def _collect_git_repos(projects_path: Path) -> list[tuple[float, str]]:
    """Collect git repositories with modification times from a directory."""
    git_repos: list[tuple[float, str]] = []
    for repo_path in projects_path.iterdir():
        if _is_git_repository(repo_path):
            mtime = _safe_get_mtime(repo_path)
            if mtime is not None:
                git_repos.append((mtime, str(repo_path)))
    return git_repos


def _get_most_recent_client_repo(git_repos: list[tuple[float, str]]) -> str | None:
    """Get most recent repository excluding the server itself."""
    git_repos.sort(reverse=True)
    for _mtime, repo_path_str in git_repos:
        if not repo_path_str.endswith("session-mgmt-mcp"):
            return repo_path_str
    return None


def _find_recent_git_repository() -> str | None:
    """Look for recent git repositories in common project directories."""
    for projects_dir in (str(Path.home() / "Projects"),):
        projects_path = Path(projects_dir)
        if not projects_path.exists():
            continue

        git_repos = _collect_git_repos(projects_path)
        if git_repos and (repo := _get_most_recent_client_repo(git_repos)):
            return repo

    return None


def _get_client_working_directory() -> str | None:
    """Auto-detect the client's working directory using multiple detection methods."""
    # Method 1: Check for Claude Code environment variables
    if client_dir := _check_environment_variables():
        return client_dir

    # Method 2: Check for the temporary file used by Claude's auto-start scripts
    if client_dir := _check_working_dir_file():
        return client_dir

    # Method 3: Check parent process working directory (advanced)
    if client_dir := _check_parent_process_cwd():
        return client_dir

    # Method 4: Look for recent git repositories in common project directories
    if client_dir := _find_recent_git_repository():
        return client_dir

    return None


# ============================================================================
# Environment Setup Operations
# ============================================================================


async def _perform_environment_setup(result: dict[str, Any]) -> SessionSetupResults:
    """Perform all environment setup tasks. Target complexity: ≤5."""
    working_dir = Path(result["working_directory"])

    # ``uv sync`` is a blocking subprocess. Run it on a worker thread so a
    # slow dependency resolution cannot stall every other request on the
    # server while this one is waiting on it.
    uv_setup = await asyncio.to_thread(_setup_uv_dependencies, working_dir)
    shortcuts_result = _create_session_shortcuts()
    recommendations = result["quality_data"].get("recommendations", [])

    return SessionSetupResults(
        uv_setup=uv_setup,
        shortcuts_result=shortcuts_result,
        recommendations=recommendations,
    )


def _setup_uv_dependencies(current_dir: Path) -> list[str]:
    """Set up UV dependencies and requirements.txt generation."""
    output = []
    output.extend(("\n" + "=" * 50, "📦 UV Package Management Setup", "=" * 50))

    # Check if uv is available
    uv_available = shutil.which("uv") is not None
    if not uv_available:
        output.extend(
            (
                "⚠️ UV not found in PATH",
                "💡 Install UV: curl -LsSf https://astral.sh/uv/install.sh | sh",
            )
        )
        return output

    # Check for pyproject.toml
    pyproject_path = current_dir / "pyproject.toml"
    if pyproject_path.exists():
        output.append("✅ Found pyproject.toml - UV project detected")

        # Run uv sync if dependencies need updating
        try:
            sync_result = subprocess.run(
                ["uv", "sync"],
                check=False,
                cwd=current_dir,
                capture_output=True,
                text=True,
                timeout=60,
            )

            if sync_result.returncode == 0:
                output.append("✅ UV dependencies synchronized")
            else:
                output.append(f"⚠️ UV sync had issues: {sync_result.stderr}")
        except subprocess.TimeoutExpired:
            output.append(
                "⚠️ UV sync timed out - dependencies may need manual attention",
            )
        except OSError as e:
            output.append(f"⚠️ UV sync error: {e}")
        except Exception as e:  # noqa: BLE001 - graceful broad-fallback expected by tests
            output.append(f"⚠️ UV sync error: {e}")
    else:
        output.extend(
            (
                "ℹ️ No pyproject.toml found",
                "💡 Consider running 'uv init' to create a new UV project",
            )
        )

    return output


# ============================================================================
# Output Formatting Helpers
# ============================================================================


def _add_session_info_to_output(
    output_builder: SessionOutputBuilder,
    result: dict[str, Any],
) -> None:
    """Add session information to output. Target complexity: ≤5."""
    output_builder.add_simple_item(f"📁 Current project: {result['project']}")
    output_builder.add_simple_item(
        f"📂 Working directory: {result['working_directory']}",
    )
    output_builder.add_simple_item(f"🏠 Claude directory: {result['claude_directory']}")
    output_builder.add_simple_item(
        f"📊 Initial quality score: {result['quality_score']}/100",
    )

    # Add project context info
    context = result["project_context"]
    context_items = sum(1 for detected in context.values() if detected)
    output_builder.add_simple_item(
        f"🎯 Project context: {context_items}/{len(context)} indicators detected",
    )


def _add_environment_info_to_output(
    output_builder: SessionOutputBuilder,
    setup_results: SessionSetupResults,
) -> None:
    """Add environment setup info to output. Target complexity: ≤5."""
    # Add UV setup
    output_builder.sections.extend(setup_results.uv_setup)

    # Add recommendations
    if setup_results.recommendations:
        output_builder.add_section(
            "💡 Setup recommendations",
            [f"   • {rec}" for rec in setup_results.recommendations[:3]],
        )

    # Add shortcuts
    shortcuts = setup_results.shortcuts_result
    if shortcuts.get("created"):
        output_builder.add_section(
            "🔧 Created session management shortcuts",
            [f"   • /{shortcut}" for shortcut in shortcuts["shortcuts"]],
        )
    elif shortcuts.get("existed"):
        output_builder.add_simple_item("\n✅ Session shortcuts already exist")


def _add_project_section_to_output(
    output_builder: SessionOutputBuilder,
    result: dict[str, Any],
) -> None:
    """Add project information to output. Target complexity: ≤3."""
    output_builder.add_simple_item(f"📁 Project: {result['project']}")
    output_builder.add_simple_item(
        f"📂 Working directory: {result['working_directory']}",
    )
    output_builder.add_simple_item(f"📊 Quality score: {result['quality_score']}/100")


def _add_quality_section_to_output(
    output_builder: SessionOutputBuilder,
    breakdown: dict[str, Any],
) -> None:
    """Add quality breakdown to output. Target complexity: ≤5."""
    try:
        quality_items = [
            f"   • Code quality: {breakdown['code_quality']:.1f}/40",
            f"   • Project health: {breakdown['project_health']:.1f}/30",
            f"   • Dev velocity: {breakdown['dev_velocity']:.1f}/20",
            f"   • Security: {breakdown['security']:.1f}/10",
        ]
        output_builder.add_section("Quality Metrics", quality_items)
    except KeyError as e:
        import traceback

        _get_logger().exception("Failed to format quality breakdown: %s", str(e))
        traceback.print_exc()
        quality_items = ["⚠️  Error formatting quality metrics"]
        output_builder.add_section("Quality Metrics", quality_items)
    output_builder.add_section("📈 Quality breakdown", quality_items)


def _add_health_section_to_output(
    output_builder: SessionOutputBuilder,
    health: dict[str, Any],
) -> None:
    """Add system health to output. Target complexity: ≤5."""
    output_builder.add_section("🏥 System health", [])
    output_builder.add_status_item("UV package manager", health["uv_available"])
    output_builder.add_status_item("Git repository", health["git_repository"])
    output_builder.add_status_item("Claude directory", health["claude_directory"])


def _add_project_context_to_output(
    output_builder: SessionOutputBuilder,
    context: dict[str, Any],
) -> None:
    """Add project context to output. Target complexity: ≤5."""
    context_items = sum(1 for detected in context.values() if detected)
    output_builder.add_simple_item(
        f"\n🎯 Project context: {context_items}/{len(context)} indicators",
    )

    key_indicators = [
        ("pyproject.toml", context.get("has_pyproject_toml", False)),
        ("Git repository", context.get("has_git_repo", False)),
        ("Test suite", context.get("has_tests", False)),
        ("Documentation", context.get("has_docs", False)),
    ]

    for name, detected in key_indicators:
        output_builder.add_status_item(name, detected)


# ============================================================================
# Checkpoint-Specific Helpers
# ============================================================================


async def _handle_auto_store_reflection(
    result: dict[str, Any],
    output: list[str],
) -> None:
    """Handle selective auto-store reflection logic."""
    auto_store_decision = result.get("auto_store_decision")
    if not auto_store_decision:
        return

    if auto_store_decision.should_store:
        from session_buddy.reflection_tools import get_reflection_database
        from session_buddy.utils.reflection_utils import generate_auto_store_tags

        try:
            db = await get_reflection_database()
            await db.initialize()  # Must initialize before use

            # Create meaningful checkpoint summary
            checkpoint_content = f"Quality score: {result['quality_score']}/100. "
            if auto_store_decision.metadata.get("delta"):
                delta = auto_store_decision.metadata["delta"]
                direction = (
                    "improved"
                    if auto_store_decision.reason.value == "quality_improvement"
                    else "changed"
                )
                checkpoint_content += f"Quality {direction} by {delta} points. "

            checkpoint_content += (
                f"Project: {_get_session_manager().current_project or 'unknown'}. "
            )
            checkpoint_content += f"Timestamp: {result['timestamp']}"

            # Generate semantic tags
            tags = generate_auto_store_tags(
                reason=auto_store_decision.reason,
                project=_get_session_manager().current_project,
                quality_score=result["quality_score"],
            )

            # Store the reflection
            await db.store_reflection(checkpoint_content, tags)
            output.append(f"\n{result['auto_store_summary']}")
        except Exception as e:  # noqa: BLE001 - best-effort auto-store reflection: a failure must be logged and surfaced, not abort the checkpoint
            _get_logger().exception("Failed to store checkpoint reflection")
            output.append(f"⚠️ Reflection storage failed: {e}")
    else:
        # Show why we skipped auto-store
        output.append(f"\n{result.get('auto_store_summary', '')}")


async def _handle_auto_compaction(output: list[str]) -> None:
    """Handle automatic compaction analysis and execution."""
    from session_buddy.server_optimized import (
        _execute_auto_compact,
        should_suggest_compact,
    )

    should_compact, reason = should_suggest_compact()
    output.extend(("\n🔄 Automatic Compaction Analysis", f"📊 {reason}"))

    if should_compact:
        output.append("\n🔄 Executing automatic compaction...")
        try:
            await _execute_auto_compact()
            output.append("✅ Context automatically optimized")
        except Exception as e:  # noqa: BLE001 - best-effort auto-compact: a failure must be surfaced in the output, not abort the session
            output.extend(
                (
                    f"⚠️ Auto-compact skipped: {e!s}",
                    "💡 Consider running /compact manually",
                )
            )
    else:
        output.append("✅ Context appears well-optimized for current session")


# ============================================================================
# End Session Formatting Helpers
# ============================================================================


def _format_successful_end(summary: dict[str, Any]) -> str:
    """Format successful session end output."""
    unmeasured = summary.get("unmeasured_points") or 0
    score_line = f"📊 Final quality score: {summary['final_quality_score']}/100"
    if unmeasured:
        score_line += f" (partial: {unmeasured} points not measured)"
    output = [
        f"📁 Project: {summary['project']}",
        score_line,
        f"⏰ Session ended: {summary['session_end_time']}",
    ]

    recommendations_text = _format_recommendations(summary.get("recommendations", []))
    if recommendations_text:
        output.append(recommendations_text)

    output.append(_format_session_summary(summary))

    output.extend(
        [
            "\n✅ Session ended successfully!",
            "💡 Use the session data to improve future development workflows.",
        ],
    )

    return "\n".join(output)


def _format_recommendations(recommendations: list[str]) -> str:
    """Format recommendations section."""
    if not recommendations:
        return ""

    output = ["\n🎯 Final recommendations for future sessions:"]
    output.extend(f"   • {rec}" for rec in recommendations[:5])
    return "\n".join(output)


def _format_session_summary(summary: dict[str, Any]) -> str:
    """Format session summary section."""
    output = [
        "\n📝 Session Summary:",
        f"   • Working directory: {summary['working_directory']}",
        "   • Session data has been logged for future reference",
        "   • All temporary resources have been cleaned up",
    ]

    # Add handoff documentation info
    handoff_doc = summary.get("handoff_documentation")
    if handoff_doc:
        output.append(f"   • Handoff documentation: {handoff_doc}")

    return "\n".join(output)


# ============================================================================
# Tool Implementations
# ============================================================================


async def _start_impl(
    working_directory: str | None = None,
    session_id: str | None = None,
) -> tuple[str, str | None]:
    """Initialize session with comprehensive setup. Target complexity: ≤8.

    Returns ``(prose, conversation_id)`` where:

    - ``prose`` is the user-facing formatted string (the historical
      contract — preserved verbatim for callers that only want the
      message).
    - ``conversation_id`` is the UUIDv7 in 32-char lowercase hex form
      (``uuid.uuid7().hex``) persisted to ``session_windows.id`` for this
      session window. It was a 26-char Crockford ULID before the
      2026-10-11 uuid7 consolidation. It is ``None`` when the INSERT
      failed (G6 sentinel — see
      ``SessionLifecycleManager.initialize_session``); downstream
      tooling such as the CrossRepoPusher rejects ``None`` per Task 8.

    Callers that only need the prose (e.g. the FastMCP wrapper and the
    ``start_session_tool`` re-export) unpack and discard the second
    element. Existing callers therefore see no signature break.
    """
    output_builder = SessionOutputBuilder()
    output_builder.add_header("🚀 Claude Session Initialization via MCP Server")

    conversation_id: str | None = None

    try:
        manager = _get_session_manager()
        if session_id is None:
            result = await manager.initialize_session(working_directory)
        else:
            result = await manager.initialize_session(
                working_directory, session_id=session_id
            )
        # ``conversation_id`` is always present in the success path
        # (a freshly minted UUIDv7 hex id or ``None`` if the INSERT into
        # ``session_windows`` failed). On the failure path the key is
        # absent; default to None in that case for the G6 sentinel.
        conversation_id = result.get("conversation_id")

        if result["success"]:
            _add_session_info_to_output(output_builder, result)
            setup_results = await _perform_environment_setup(result)
            _add_environment_info_to_output(output_builder, setup_results)
            output_builder.add_simple_item(
                "\n✅ Session initialization completed successfully!",
            )
        else:
            output_builder.add_simple_item(
                f"❌ Session initialization failed: {result['error']}",
            )

    except Exception as e:  # noqa: BLE001 - session init tool contract: must return a structured error envelope for any internal failure rather than propagate
        _get_logger().exception("Session initialization error")
        output_builder.add_simple_item(
            f"❌ Unexpected error during initialization: {e}",
        )

    return output_builder.build(), conversation_id


# ---------------------------------------------------------------------------
# Single-flight coalescing
# ---------------------------------------------------------------------------
#
# When multiple Claude Code sessions end within the same second (e.g. the
# user closes three tabs at once, or a multi-session workflow fires Stop
# hooks in burst), each session's ``sb_checkpoint.py`` invokes
# ``tools/call "checkpoint"`` independently. Without coalescing, the heavy
# ``_checkpoint_impl`` work (crackerjack subprocess + git operations +
# DB writes) runs N times in parallel — saturating the worker thread pool
# and producing client-side ``-32000 transport dropped`` timeouts.
#
# This guard coalesces concurrent identical requests on the same key
# (``(working_directory, is_manual)``) into a single underlying execution:
# the FIRST caller runs the computation, registers an ``asyncio.Future``,
# and any concurrent identical caller awaits the same Future and receives
# the same return value (or exception). The registry entry is removed in
# a ``finally`` block so the next call after completion runs a fresh
# computation (no stale caching).
#
# The check-and-set below does NOT use ``asyncio.Lock``: the asyncio event
# loop is single-threaded, and the check (``dict.get``) and set
# (``dict.__setitem__``) happen back-to-back with no ``await`` between,
# so they are atomic w.r.t. other coroutines on the same loop. An
# ``asyncio.Lock`` was tried and rejected — module-level locks bind to
# whichever event loop is current at import time, breaking test isolation
# (pytest-asyncio creates a fresh loop per test).
#
# Reference: mahavishnu followup 2026-07-16-multi-session-mcp-contention
# and session-buddy plan 2026-07-16-checkpoint-async-refactor.

_in_flight_checkpoints: dict[
    tuple[str | None, bool, tuple[str, ...] | None], asyncio.Future[str]
] = {}


async def _single_flight_checkpoint(
    working_directory: str | None = None,
    explicit_files: list[str] | None = None,
) -> str:
    """Single-flight wrapper around ``_checkpoint_impl``.

    Concurrent identical requests coalesce into one underlying execution.
    The key includes the (possibly auto-detected) ``working_directory``
    and ``explicit_files`` set, so distinct projects or file sets do NOT
    coalesce.
    """
    # The tool always invokes ``_checkpoint_impl`` with ``is_manual=True``
    # via this path. Other callers (the session_manager API, tests) bypass
    # this guard and call ``_checkpoint_impl`` directly. Including
    # ``is_manual=True`` in the key keeps tool-driven calls distinct from
    # any future programmatic callers.
    key = (working_directory, True, tuple(explicit_files) if explicit_files else None)

    # Fast path: existing identical request in flight — coalesce onto it.
    # Atomic w.r.t. other coroutines (single-threaded asyncio, no await
    # between the dict access and the assignment below).
    existing = _in_flight_checkpoints.get(key)
    if existing is not None:
        return await existing

    # We are the leader. Register a Future and run the work.
    future: asyncio.Future[str] = asyncio.get_event_loop().create_future()
    _in_flight_checkpoints[key] = future

    try:
        if explicit_files:
            result = await _checkpoint_impl(
                working_directory, explicit_files=explicit_files
            )
        else:
            result = await _checkpoint_impl(working_directory)
        future.set_result(result)
        return result
    except BaseException as exc:
        # Propagate the same exception to every coalesced waiter so all
        # callers observe the same failure (mirrors single-call semantics).
        if not future.done():
            future.set_exception(exc)
        raise
    finally:
        _in_flight_checkpoints.pop(key, None)


async def _checkpoint_impl(
    working_directory: str | None = None,
    explicit_files: list[str] | None = None,
) -> str:
    """Implementation for checkpoint tool."""
    # Auto-detect client working directory if not provided
    if not working_directory:
        working_directory = _get_client_working_directory()

    output = []
    output.extend(
        (
            f"🔍 Claude Session Checkpoint - {_get_session_manager().current_project or 'Current Project'}",
            "=" * 50,
        )
    )

    try:
        # Determine if this is a manual checkpoint (always true for explicit tool calls)
        if explicit_files:
            result = await _get_session_manager().checkpoint_session(
                working_directory,
                is_manual=True,
                explicit_files=explicit_files,
            )
        else:
            result = await _get_session_manager().checkpoint_session(
                working_directory,
                is_manual=True,
            )

        # Normalize minimal fixture results into the richer structure used by the
        # full session manager implementation.
        quality_data: dict[str, Any] | None = result.get("quality_data")
        if result.get("success") and not isinstance(quality_data, dict):
            quality_data = {
                "total_score": result.get("quality_score", 0),
                "breakdown": {},
                "recommendations": [],
            }
            result["quality_data"] = quality_data
        elif (
            result.get("success")
            and isinstance(quality_data, dict)
            and "total_score" not in quality_data
        ):
            _get_logger().error(
                "Quality data missing 'total_score' key. Keys: %s",
                list(quality_data.keys()),
            )
            result["success"] = False
            result["error"] = "Quality data missing 'total_score' key"

        if result["success"]:
            # Add quality assessment output
            output.extend(result["quality_output"])

            # Add git checkpoint output
            output.extend(result["git_output"])

            # Handle selective auto-store reflection
            try:
                await _handle_auto_store_reflection(result, output)
            except Exception as e:  # noqa: BLE001 - checkpoint must continue past auto-store-reflection failures (non-critical path)
                _get_logger().warning(
                    f"Auto-store reflection error (non-critical): {e}"
                )
                # Continue - this is not critical for checkpoint success

            # Auto-compact when needed
            try:
                await _handle_auto_compaction(output)
            except Exception as e:  # noqa: BLE001 - checkpoint must continue past auto-compaction failures (non-critical path)
                _get_logger().warning(f"Auto-compaction error (non-critical): {e}")
                output.append(f"\n⚠️ Auto-compaction skipped: {e!s}")

            output.extend(
                (
                    f"\n⏰ Checkpoint completed at: {result['timestamp']}",
                    "\n💡 This checkpoint includes intelligent conversation management and optimization.",
                )
            )
        else:
            output.append(f"❌ Checkpoint failed: {result['error']}")

    except Exception as e:  # noqa: BLE001 - checkpoint tool contract: must return a user-visible error string for any internal failure rather than propagate
        _get_logger().exception("Checkpoint error")
        output.append(f"❌ Unexpected checkpoint error: {e}")

    return "\n".join(output)


async def _end_impl(
    working_directory: str | None = None,
    session_id: str | None = None,
) -> str:
    """Implementation for end tool."""
    # Auto-detect client working directory if not provided
    if not working_directory:
        working_directory = _get_client_working_directory()

    output = [
        "🏁 Claude Session End - Cleanup and Handoff",
        "=" * 50,
    ]

    try:
        manager = _get_session_manager()
        if session_id is None:
            result = await manager.end_session(working_directory)
        else:
            result = await manager.end_session(working_directory, session_id=session_id)

        if result["success"]:
            if result.get("already_ended"):
                output.append(
                    "✅ Session already ended for this session — skipped duplicate "
                    "checkpoint and handoff."
                )
            else:
                output.append(_format_successful_end(result["summary"]))

                # Queue Akosha sync without blocking
                _queue_akosha_sync_background()

        else:
            output.append(f"❌ Session end failed: {result['error']}")

    except Exception as e:  # noqa: BLE001 - session-end tool contract: must return a user-visible error string for any internal failure rather than propagate
        _get_logger().exception("Session end error")
        output.append(f"❌ Unexpected error during session end: {e}")

    return "\n".join(output)


async def _status_impl(working_directory: str | None = None) -> str:
    """Get comprehensive session status. Target complexity: ≤8."""
    output_builder = SessionOutputBuilder()
    output_builder.add_header("📊 Claude Session Status Report")

    try:
        result = await _get_session_manager().get_session_status(working_directory)

        if result["success"]:
            _add_project_section_to_output(output_builder, result)
            _add_quality_section_to_output(output_builder, result["quality_breakdown"])
            _add_health_section_to_output(output_builder, result["system_health"])
            _add_project_context_to_output(output_builder, result["project_context"])

            # Recommendations
            recommendations = result["recommendations"]
            if recommendations:
                output_builder.add_section(
                    "💡 Recommendations",
                    [f"   • {rec}" for rec in recommendations[:3]],
                )

            output_builder.add_simple_item(
                f"\n⏰ Status generated: {result['timestamp']}",
            )

        else:
            output_builder.add_simple_item(f"❌ Status check failed: {result['error']}")

    except Exception as e:  # noqa: BLE001 - status-check tool contract: must return a structured error envelope for any internal failure rather than propagate
        _get_logger().exception("Status check error")
        output_builder.add_simple_item(f"❌ Unexpected error during status check: {e}")

    return output_builder.build()


# ============================================================================
# Pre-Compact Sync Implementation
# ============================================================================


async def _pre_compact_sync_impl() -> dict[str, Any]:
    """Sync session state before context compaction.

    This is designed to be called via PreCompactHook to preserve
    valuable context before it's lost to compaction.

    Returns:
        Dict with success status and sync details
    """
    from datetime import UTC, datetime

    from session_buddy.reflection_tools import get_reflection_database
    from session_buddy.utils.reflection_utils import (
        CheckpointReason,
        generate_auto_store_tags,
    )

    logger = _get_logger()
    result = {
        "success": False,
        "timestamp": datetime.now(UTC).isoformat(),
        "reflection_stored": False,
        "quality_score": None,
        "project": None,
    }

    try:
        # Get session manager for current state
        manager = _get_session_manager()
        project = manager.current_project
        result["project"] = project

        # Get current quality score if available
        quality_score: int | None = None
        if hasattr(manager, "_last_quality_score"):
            raw_score: Any = manager._last_quality_score
            if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool):
                quality_score = int(raw_score)
            elif isinstance(raw_score, int):
                quality_score = raw_score
            result["quality_score"] = quality_score

        # Build context summary for reflection
        context_parts = [
            "Pre-compact context preservation snapshot.",
            f"Project: {project or 'unknown'}",
            f"Timestamp: {result['timestamp']}",
        ]

        if quality_score is not None:
            context_parts.append(f"Quality score at compact time: {quality_score}/100")

        # Add recent working directory info
        working_dir = _get_client_working_directory()
        if working_dir:
            context_parts.append(f"Working directory: {working_dir}")

        context_content = " ".join(context_parts)

        # Store the reflection with pre-compact tags
        try:
            db = await get_reflection_database()
            await db.initialize()

            tags = generate_auto_store_tags(
                reason=CheckpointReason.PRE_COMPACT,
                project=project,
                quality_score=quality_score,
            )

            reflection_id = await db.store_reflection(context_content, tags)
            result["reflection_stored"] = True
            result["reflection_id"] = reflection_id
            result["tags"] = tags

            logger.info(
                f"Pre-compact sync completed: reflection_id={reflection_id}, project={project}"
            )

        except Exception as e:  # noqa: BLE001 - pre-compact reflection storage is best-effort: a failure must be recorded in the result and the surrounding sync continues
            logger.warning(f"Failed to store pre-compact reflection: {e}")
            result["reflection_error"] = str(e)

        result["success"] = True

    except Exception as e:
        logger.exception("Pre-compact sync failed")
        result["error"] = str(e)

    return result


# ============================================================================
# MCP Tool Registration
# ============================================================================


def register_session_tools(mcp_server: FastMCP) -> None:
    """Register all session management tools with the MCP server."""

    @mcp_server.tool()
    async def session_buddy_start(
        working_directory: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """Initialize Claude session with comprehensive setup including UV dependencies and automation tools."""
        # _start_impl returns (prose, conversation_id); the MCP surface
        # only exposes the prose so callers downstream of FastMCP stay on
        # the historical single-string contract. session_id is the caller's
        # stable conversation id; it keys session-end idempotency.
        prose, _conversation_id = await _start_impl(
            working_directory, session_id=session_id
        )
        return prose

    @mcp_server.tool()
    async def session_buddy_checkpoint(
        working_directory: str | None = None,
        explicit_files: list[str] | None = None,
    ) -> str:
        """Mid-session quality checkpoint with workflow analysis and optimization; ``explicit_files`` scopes the main-checkout git commit."""
        return await _single_flight_checkpoint(working_directory, explicit_files)

    @mcp_server.tool()
    async def session_buddy_end(
        working_directory: str | None = None,
        session_id: str | None = None,
    ) -> str:
        """End Claude session with cleanup, learning capture, and handoff file creation."""
        return await _end_impl(working_directory, session_id=session_id)

    @mcp_server.tool()
    async def session_buddy_status(working_directory: str | None = None) -> str:
        """Get current session status and project context information with health checks."""
        return await _status_impl(working_directory)

    @mcp_server.tool()
    async def session_buddy_health_check() -> str:
        """Simple health check that doesn't require database or session context."""
        import os
        import platform
        import time

        try:
            working_directory = str(Path.cwd())
        except FileNotFoundError:
            # Handle case where current working directory doesn't exist
            working_directory = "[Current directory unavailable]"

        health_info = {
            "server_status": "✅ Active",
            "timestamp": time.time(),
            "platform": platform.system(),
            "python_version": platform.python_version(),
            "process_id": os.getpid(),
            "working_directory": working_directory,
        }

        return f"""🏥 MCP Server Health Check
================================
Server Status: {health_info["server_status"]}
Platform: {health_info["platform"]}
Python: {health_info["python_version"]}
Process ID: {health_info["process_id"]}
Working Directory: {health_info["working_directory"]}
Timestamp: {health_info["timestamp"]}

✅ MCP server is operational and responding to requests."""

    @mcp_server.tool()
    async def session_buddy_server_info() -> str:
        """Get basic server information without requiring session context."""
        import time

        try:
            # Check if we can access basic file system info
            home_dir = Path.home()

            try:
                current_dir = Path.cwd()
            except FileNotFoundError:
                # Handle case where current working directory doesn't exist
                current_dir = Path("[Current directory unavailable]")

            return f"""📊 Session-mgmt MCP Server Information
===========================================
🏠 Home Directory: {home_dir}
📁 Current Directory: {current_dir}
🕐 Server Time: {time.strftime("%Y-%m-%d %H:%M:%S")}
🔧 FastMCP Framework: Active
🌐 Transport: streamable-http
📡 Endpoint: /mcp

✅ Server is running and accessible."""

        except Exception as e:  # noqa: BLE001 - server-info tool contract: must return a user-visible error string for any internal failure
            return f"⚠️ Server info error: {e!s}"

    @mcp_server.tool()
    async def session_buddy_ping() -> dict[str, Any]:
        """Deprecated alias for ``get_liveness``.

        Kept for one release so existing callers (Akosha, Mahavishnu,
        Crackerjack) have a migration window. Logs a WARN-level
        ``DeprecationWarning`` on every invocation and returns the
        same canonical envelope as ``get_liveness``::

            {"status": "ok", "service": "session-buddy",
             "version": "...", "uptime_seconds": ...}

        Removed in the next release.
        """
        _get_logger().warning(
            "ping is deprecated; use get_liveness instead (will be removed next release)",
        )
        return {
            "status": "ok",
            "service": "session-buddy",
            "version": _session_buddy_version,
            "uptime_seconds": round(time.monotonic() - _PING_START_TIME, 2),
        }

    @mcp_server.tool()
    async def session_buddy_pre_compact_sync() -> str:
        """Sync session state before context compaction (called via PreCompactHook)."""
        result = await _pre_compact_sync_impl()

        if result["success"]:
            output = [
                "🗜️ Pre-Compact Sync Complete",
                "=" * 30,
                f"📁 Project: {result.get('project', 'unknown')}",
                f"⏰ Timestamp: {result['timestamp']}",
            ]

            if result.get("quality_score") is not None:
                output.append(f"📊 Quality score: {result['quality_score']}/100")

            if result.get("reflection_stored"):
                output.extend(
                    (
                        f"💾 Reflection stored: {result.get('reflection_id', 'unknown')}",
                        f"🏷️ Tags: {', '.join(result.get('tags', []))}",
                    )
                )
            else:
                output.append("⚠️ Reflection storage skipped")

            output.append("\n✅ Context preserved before compaction")
            return "\n".join(output)
        return f"❌ Pre-compact sync failed: {result.get('error', 'unknown error')}"

    # NOTE: The pre-3.x compat block that monkey-patched
    # ``mcp_server._tools`` / ``mcp_server.tools`` / ``mcp_server.get_tools``
    # was removed for Plan 7 Phase 2. FastMCP 3.4 exposes tool registration
    # exclusively through the public ``@tool()`` decorator above plus the
    # server's own ``get_tool`` / ``list_tools`` introspection methods; the
    # private ``_tools`` and ``_tool_manager`` attributes no longer exist
    # and writing to them was a no-op (or worse, shadowed public API).
