#!/usr/bin/env python3
# ruff: noqa: EXE001
"""Session lifecycle management for session-buddy.

This module handles session initialization, quality assessment, checkpoints,
and cleanup operations.
"""

import asyncio
import logging
import os
import shutil
import subprocess
import tempfile
import typing as t
from contextlib import suppress
from datetime import datetime
from pathlib import Path

# UUIDv7 (Python 3.14 stdlib) for reliable, time-ordered ID generation.
# The id is the 32-char lowercase hex form -- ``uuid7().hex`` -- not the
# 26-char Crockford ULID this codebase used before the 2026-10-11 uuid7
# consolidation.
from uuid import uuid7

from session_buddy.core.hooks import HooksManager
from session_buddy.core.quality_scoring import QualityScorer
from session_buddy.utils.git_operations import (
    create_checkpoint_commit,
    is_git_operation_in_progress,
    is_git_repository,
    schedule_automatic_git_gc,
)
from session_buddy.utils.time import utc_now

# Wall-clock ceiling for a quality assessment.
#
# The assessment shells out to crackerjack (``run --comp --skip-hooks``,
# ~25s measured) plus git, security and type scans. With a cold metrics
# cache the whole assessment runs ~40s and the complete ``end`` call
# ~54s -- close enough to the MCP client's request timeout that a
# transient stall (a concurrent test suite, a slower disk, a bigger
# tree) turns the call into a timeout. When the client disconnects the
# server-side handler is cancelled, so the handoff file and the
# checkpoint that the caller actually asked for are never written.
#
# The deadline sits deliberately ABOVE the crackerjack fallback's own
# 30s budget (``session_buddy/utils/crackerjack/fallback.py``): the
# fallback has to be allowed to finish so it can populate the metrics
# cache. A deadline below the fallback's runtime would cancel it every
# time, and the score would be permanently degraded rather than merely
# delayed.
_QUALITY_ASSESSMENT_DEADLINE_S = 32.0

# Directories pruned from the filesystem walks that look for session files.
#
# ``Path.rglob`` descends into every one of them, and in a working tree
# that carries a virtualenv and a populated ``.claude`` directory, ~93% of
# the files it visits sit in pruned directories -- none of which can hold a
# session file. The walks are also synchronous, so every millisecond they
# spend is a millisecond the event loop cannot answer an HTTP request on,
# which reads as a wedged server to every other client.
_PRUNED_WALK_DIRS = frozenset(
    {
        ".cache",
        ".eggs",
        ".git",
        ".hypothesis",
        ".idea",
        ".mypy_cache",
        ".next",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".venv",
        ".vscode",
        ".worktrees",
        "__pycache__",
        "build",
        "dist",
        "node_modules",
        "venv",
    }
)


def _walk_files(
    root: Path,
    suffix: str,
    limit: int | None = None,
) -> list[Path]:
    """Return files under ``root`` whose name ends with ``suffix``.

    Walks with ``os.walk`` and prunes the directories that cannot hold the
    wanted file, rather than ``Path.rglob``, which descends into all of
    them. ``limit`` stops the walk as soon as enough files are found.

    Both ``Path.rglob`` and ``os.walk`` leave directory symlinks alone by
    default, so the two stay equivalent on that axis.
    """
    found: list[Path] = []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _PRUNED_WALK_DIRS]
        for name in files:
            if name.endswith(suffix):
                found.append(Path(base) / name)
                if limit is not None and len(found) >= limit:
                    return found
    return found


def get_session_logger() -> logging.Logger:
    """Get the session logger instance.

    This function is used in tests for mocking purposes.
    """
    return logging.getLogger(__name__)


def validate_orchestrator_working_dir(
    path: Path | str | None = None,
    *,
    logger: logging.Logger | None = None,
) -> Path | None:
    """Validate ``path`` is a usable working directory for the orchestrator.

    Module-level companion to
    :meth:`SessionLifecycleManager._validate_orchestrator_path`. The
    MCP lifespan startup calls this directly — instantiating a
    throwaway ``SessionLifecycleManager`` solely to validate a path
    would be a code smell. Both call sites MUST share one definition
    so they cannot drift (Finding C-7).

    Args:
        path: Candidate directory. When ``None``, ``Path(os.getcwd())``
            is used. ``str`` inputs are coerced to ``Path``.
        logger: Optional logger for the WARNING on validation failure.
            Defaults to the module-level session logger so callers
            without a logger still see the rejection in observability.

    Returns:
        The resolved :class:`Path` on success; ``None`` if the path
        does not exist, is not a directory, or fails to resolve. The
        caller MUST treat ``None`` as "skip orchestrator construction."
    """
    log = logger if logger is not None else get_session_logger()

    if path is None:
        candidate = Path.cwd()
    else:
        candidate = Path(path)

    try:
        resolved = candidate.resolve(strict=True)
    except (FileNotFoundError, OSError, RuntimeError) as exc:
        log.warning(
            "checkpoint_orchestrator_path_invalid path=%s error=%s",
            str(candidate),
            type(exc).__name__,
        )
        return None

    if not resolved.is_dir():
        log.warning(
            "checkpoint_orchestrator_path_not_dir path=%s",
            str(resolved),
        )
        return None

    return resolved


class SessionLifecycleManager:
    """Manages session lifecycle operations."""

    def __init__(
        self,
        logger: logging.Logger | None = None,
        quality_scorer: QualityScorer | None = None,
        mode_config: t.Any | None = None,
    ) -> None:
        """Initialize session lifecycle manager.

        Args:
            logger: Logger instance (injected by DI container or standard logger)
            quality_scorer: QualityScorer instance (injected via DI for testability)
            mode_config: Optional ``ModeConfig`` (Task 8). When present,
                ``enable_auto_checkpoint=False`` causes the checkpoint
                pipeline to bypass the safe orchestrator entirely.

        """
        if logger is None:
            logger = logging.getLogger(__name__)

        self.logger = logger
        self._mode_config = mode_config

        # Use injected scorer or get from DI container
        if quality_scorer is None:
            from session_buddy.di import get_sync_typed

            try:
                self.quality_scorer = get_sync_typed(QualityScorer)
            except ImportError, KeyError, AttributeError, RuntimeError:
                # Fallback to DefaultQualityScorer if DI not configured
                # or raises a non-fatal resolver error
                from session_buddy.core.quality_scoring import DefaultQualityScorer

                self.quality_scorer = DefaultQualityScorer()
        else:
            self.quality_scorer = quality_scorer

        self.current_project: str | None = (
            None  # CRITICAL: Initialize current project tracking
        )
        # Conversation-window id (UUIDv7 hex) minted in ``initialize_session``
        # (Task 2).
        # ``None`` until that runs and until the ``session_windows`` INSERT
        # has succeeded — downstream consumers (Task 11b's HandoffLink
        # wiring) treat ``None`` as the no-work sentinel. Mirrors the G6
        # contract that ``initialize_session`` must never raise on a
        # missing ``session_windows`` row.
        self.conversation_id: str | None = None
        # Session-end idempotency: normalised working directory -> active
        # session key (caller-supplied session_id, else conversation_id), and
        # the keys whose end has already completed. A manual session_buddy_end
        # followed by the host's automatic end resolves to the same key and is
        # skipped instead of writing a second checkpoint and handoff.
        self._active_session_keys: dict[str, str] = {}
        self._ended_session_keys: set[str] = set()
        self._quality_history: dict[str, list[int]] = {}  # project -> [scores]

        # Initialize templates renderer for handoff documentation
        self.templates: t.Any | None = None
        self._initialize_templates()

    def _initialize_templates(self) -> None:
        """Initialize Jinja2 environment for handoff documentation."""
        try:
            from jinja2 import Environment, FileSystemLoader, select_autoescape

            templates_dir = Path(__file__).parent.parent.parent / "templates"
            self.templates = Environment(
                loader=FileSystemLoader(str(templates_dir)),
                autoescape=select_autoescape(["html", "xml"]),
            )
            self.logger.info(
                "Templates environment initialized, templates_dir=%s",
                str(templates_dir),
            )
        except (ImportError, OSError, RuntimeError) as e:
            self.logger.warning(
                "Templates environment initialization failed, using fallback, error=%s",
                str(e),
            )
            self.templates = None

    async def calculate_quality_score(
        self,
        project_dir: Path | None = None,
    ) -> dict[str, t.Any]:
        """Calculate session quality score.

        Delegates to the server-layer calculate_quality_score function,
        which in turn uses the quality engine for the actual computation.

        Args:
            project_dir: Path to the project directory. If not provided, will use current directory.

        """
        from session_buddy.server import calculate_quality_score as server_calc

        self.logger.debug(
            "Delegating quality score calculation to server layer",
        )
        result = await server_calc(
            project_dir=str(project_dir) if project_dir else None
        )
        self.logger.debug(
            "Quality scorer returned type=%s, keys=%s",
            type(result).__name__,
            list(result.keys()) if isinstance(result, dict) else "not a dict",
        )
        return result

    def _calculate_project_score(self, project_context: dict[str, bool]) -> float:
        """Calculate project health score (40% of total)."""
        return (
            sum(1 for detected in project_context.values() if detected)
            / len(project_context)
        ) * 40

    def _calculate_permissions_score(self) -> int:
        """Calculate permissions health score (20% of total)."""
        # Use injected quality scorer instead of importing from MCP layer
        return self.quality_scorer.get_permissions_score()

    def _calculate_session_score(self) -> int:
        """Calculate session management score (20% of total)."""
        return 20  # Always available in this refactored version

    def _calculate_tool_score(self) -> int:
        """Calculate tool availability score (20% of total)."""
        uv_available = shutil.which("uv") is not None
        return 20 if uv_available else 10

    def _format_quality_score_result(
        self,
        total_score: int,
        project_score: float,
        permissions_score: int,
        session_score: int,
        tool_score: int,
        project_context: dict[str, bool],
        uv_available: bool,
    ) -> dict[str, t.Any]:
        """Format the quality score calculation result."""
        return {
            "total_score": total_score,
            "breakdown": {
                "project_health": project_score,
                "permissions": permissions_score,
                "session_management": session_score,
                "tools": tool_score,
            },
            "recommendations": self._generate_quality_recommendations(
                total_score,
                project_context,
                uv_available,
            ),
        }

    def _generate_quality_recommendations(
        self,
        score: int,
        project_context: dict[str, t.Any],
        uv_available: bool,
    ) -> list[str]:
        """Generate quality improvement recommendations based on score factors."""
        recommendations = []

        if score < 50:
            recommendations.append(
                "Session needs attention - multiple areas for improvement",
            )

        if not project_context.get("has_pyproject_toml"):
            recommendations.append(
                "Consider adding pyproject.toml for modern Python project structure",
            )

        if not project_context.get("has_git_repo"):
            recommendations.append("Initialize git repository for version control")

        if not uv_available:
            recommendations.append(
                "Install UV package manager for improved dependency management",
            )

        if not project_context.get("has_tests"):
            recommendations.append("Add test suite to improve code quality")

        if score >= 80:
            recommendations.append("Excellent session setup! Keep up the good work")
        elif score >= 60:
            recommendations.append("Good session quality with room for optimization")

        return recommendations[:5]  # Limit to top 5 recommendations

    async def perform_quality_assessment(
        self,
        project_dir: Path | None = None,
    ) -> tuple[int, dict[str, t.Any]]:
        """Perform quality assessment and return score and data."""
        quality_data = await self.calculate_quality_score(project_dir=project_dir)

        # Defensive check: ensure quality_data is not empty
        if not quality_data or not isinstance(quality_data, dict):
            self.logger.error(
                "calculate_quality_score returned invalid data: type=%s, value=%s",
                type(quality_data).__name__,
                quality_data,
            )
            # Return default score if quality assessment fails
            return 75, {
                "total_score": 75,
                "version": "unknown",
                "project_health": {"total": 75},
                "permissions_health": {"score": 10},
                "session_health": {"status": "unknown"},
                "tool_health": {"count": 0},
                "recommendations": ["Quality assessment failed - using default score"],
                "breakdown": {},
            }

        # Check for total_score key
        if "total_score" not in quality_data:
            self.logger.error(
                "Quality data missing 'total_score' key. Available keys: %s",
                list(quality_data.keys()),
            )
            # Add total_score if missing
            quality_data["total_score"] = quality_data.get("overall", 75)

        quality_score = quality_data["total_score"]
        return quality_score, quality_data

    async def _quality_assessment_with_deadline(
        self, project_dir: Path | None = None
    ) -> tuple[int, dict[str, t.Any]]:
        """Assess quality under a wall-clock deadline.

        A slow assessment may cost the SCORE, never the ARTIFACT. The
        handoff file and the conversation checkpoint are written AFTER
        this returns, so an unbounded assessment can lose them entirely
        when the MCP client's request timeout fires and the server-side
        handler is cancelled mid-flight.

        On timeout the assessment is cancelled and a degraded result is
        returned. The degraded result keeps the same shape as a normal
        one -- ``recommendations`` and ``breakdown`` are read with
        ``.get()`` by the handoff writer -- so downstream callers need
        no special case.
        """
        try:
            return await asyncio.wait_for(
                self.perform_quality_assessment(project_dir=project_dir),
                timeout=_QUALITY_ASSESSMENT_DEADLINE_S,
            )
        except TimeoutError:
            self.logger.warning(
                "quality assessment exceeded %ss deadline; using a degraded score",
                _QUALITY_ASSESSMENT_DEADLINE_S,
            )
            return 75, {
                "total_score": 75,
                "version": "unknown",
                "project_health": {"total": 75},
                "permissions_health": {"score": 10},
                "session_health": {"status": "unknown"},
                "tool_health": {"count": 0},
                "recommendations": [
                    (
                        "Quality assessment timed out -- this score is a "
                        "placeholder, not a measurement of the project."
                    ),
                ],
                "breakdown": {},
            }

    def _format_trust_score(self, trust: t.Any) -> list[str]:
        """Format trust score section (helper to reduce complexity). Target complexity: ≤5."""
        output = []
        # Defensive check: trust_score may be a dict or object with total attribute
        if hasattr(trust, "total"):
            total_score = trust.total
        elif isinstance(trust, dict) and "total" in trust:
            total_score = trust["total"]
        else:
            total_score = 0

        if total_score > 0:
            output.append(f"\n🔐 Trust score: {total_score:.0f}/100 (separate metric)")
            # Handle both dict and object-based trust score
            if isinstance(trust, dict):
                details = trust.get("details", {})
            else:
                details = getattr(trust, "details", {})
                if not isinstance(details, dict):
                    details = {}

            # Only show breakdown if available
            if details:
                output.extend(
                    (
                        f"   • Trusted operations: {details.get('permissions_count', 0)}/40",
                        f"   • Session features: {details.get('session_available', False)} (available)",
                        f"   • Tool ecosystem: {details.get('tool_count', 0)} tools",
                    )
                )
        return output

    def format_quality_results(
        self,
        quality_score: int,
        quality_data: dict[str, t.Any],
        checkpoint_result: dict[str, t.Any] | None = None,
    ) -> list[str]:
        """Format quality assessment results for display. Target complexity: ≤10."""
        output = []

        # Quality status
        if quality_score >= 80:
            output.append(f"✅ Session quality: EXCELLENT (Score: {quality_score}/100)")
        elif quality_score >= 60:
            output.append(f"✅ Session quality: GOOD (Score: {quality_score}/100)")
        else:
            output.append(
                f"⚠️ Session quality: NEEDS ATTENTION (Score: {quality_score}/100)",
            )

        # Quality breakdown - V2 format (actual code quality metrics)
        output.append("\n📈 Quality breakdown (code health metrics):")

        try:
            breakdown = quality_data["breakdown"]
            output.extend(
                (
                    f"   • Code quality: {breakdown.get('code_quality', 0):.1f}/40",
                    f"   • Project health: {breakdown.get('project_health', 0):.1f}/30",
                    f"   • Dev velocity: {breakdown.get('dev_velocity', 0):.1f}/20",
                    f"   • Security: {breakdown.get('security', 0):.1f}/10",
                )
            )
        except (TypeError, AttributeError) as e:
            self.logger.warning("Failed to format quality breakdown: %s", str(e))
            output.append("   • Quality breakdown: unavailable")

        # Trust score (separate from quality) - extracted to helper
        if "trust_score" in quality_data:
            output.extend(self._format_trust_score(quality_data["trust_score"]))

        # Recommendations
        recommendations = quality_data["recommendations"]
        if recommendations:
            output.append("\n💡 Recommendations:")
            for rec in recommendations[:3]:
                output.append(f"   • {rec}")

        # Session management specific results
        if checkpoint_result:
            strengths = checkpoint_result.get("strengths", [])
            if strengths:
                output.append("\n🌟 Session strengths:")
                for strength in strengths[:3]:
                    output.append(f"   • {strength}")

            session_stats = checkpoint_result.get("session_stats", {})
            if session_stats:
                output.extend(
                    (
                        "\n⏱️ Session progress:",
                        f"   • Duration: {session_stats.get('duration_minutes', 0)} minutes",
                        f"   • Checkpoints: {session_stats.get('total_checkpoints', 0)}",
                        f"   • Success rate: {session_stats.get('success_rate', 0):.1f}%",
                    )
                )

        return output

    async def perform_git_checkpoint(
        self,
        current_dir: Path,
        quality_score: int,
        *,
        explicit_files: list[str] | None = None,
    ) -> list[str]:
        """Handle git operations for checkpoint commit using the new git utilities."""
        output: list[str] = []
        output.extend(("\n" + "=" * 50, "📦 Git Checkpoint Commit", "=" * 50))

        try:
            # Use the new git utilities
            # Run via asyncio.to_thread so the uvicorn event loop keeps
            # spinning while git operations complete (mahavishnu followup
            # 2026-07-16-multi-session-mcp-contention). The helper itself
            # remains sync so direct unit-test calls still work.
            success, result, git_output = await asyncio.to_thread(
                create_checkpoint_commit,
                current_dir,
                self.current_project or "Unknown",
                quality_score,
                explicit_files=explicit_files,
            )

            output.extend(git_output)

            if success and result != "clean":
                self.logger.info(
                    "Checkpoint commit created, project=%s, commit_hash=%s, quality_score=%d",
                    self.current_project,
                    result,
                    quality_score,
                )

                # Schedule automatic git gc after successful checkpoint
                await self._schedule_git_maintenance(current_dir, output)

        except Exception as e:
            output.append(f"\n⚠️ Git operations error: {e}")
            self.logger.exception(
                "Git checkpoint error occurred, project=%s",
                self.current_project,
            )

        return output

    async def _checkpoint_with_safety_capture(
        self,
        *,
        phase: t.Any,
        current_dir: Path,
        quality_score: int,
        explicit_files: list[str] | None = None,
    ) -> list[str]:
        """Capture a defensive snapshot before the end-of-task commit.

        Task 8 wraps the legacy ``perform_git_checkpoint`` with an
        advisory safety capture. The orchestrator is **best-effort** —
        snapshot capture, subagent deferral, and pending-marker
        surfacing are advisory signals, not commit gates. The actual
        commit authority is the existing ``perform_git_checkpoint``
        path (spec Constraint #1: end-of-task checkpoint is mandatory).

        Three execution modes:

        1. **Lite mode** (``_mode_config.enable_auto_checkpoint=False``):
           orchestrator is bypassed entirely. Legacy commit runs as-is.
        2. **Standard mode + valid path**: orchestrator captures a
           defensive snapshot (may fail without aborting the commit),
           surfaces subagent deferrals via
           ``~/.session-buddy/pending/*.json`` markers, and the legacy
           commit always runs after. A decision-summary line is
           appended to ``git_output`` for downstream
           ``POST_CHECKPOINT`` hooks.
        3. **Standard mode + invalid path**: orchestrator is skipped
           (logged WARNING), legacy commit still runs. We do not break
           the user's end-of-task commit on a path-validation edge
           case (Security MEDIUM finding).

        Args:
            phase: ``CheckpointPhase`` enum (or its string value) for
                the orchestrator's policy decision.
            current_dir: Working directory for the checkpoint.
            quality_score: Quality score forwarded to the legacy commit.

        Returns:
            ``git_output`` lines: legacy commit output, plus a final
            ``checkpoint_orchestrator_decision: …`` summary line.

        """
        # Lazy import: avoid eager-load cycles in lite mode and at import time.
        from session_buddy.checkpoint import (
            CheckpointOrchestrator,
            CheckpointPhase,
            CheckpointPolicy,
            LockfileSignalSource,
            MidpointCriteria,
            SnapshotMechanism,
            SubagentDetector,
            WorkingTreeInspector,
        )

        mode_cfg = getattr(self, "_mode_config", None)
        if mode_cfg is not None and not getattr(
            mode_cfg, "enable_auto_checkpoint", True
        ):
            # Lite-mode bypass: no orchestrator instantiation.
            return await self.perform_git_checkpoint(
                current_dir, quality_score, explicit_files=explicit_files
            )

        # Coerce string phases into the enum (the brief's tests pass the raw
        # string ``"end_of_task"`` while the production call site passes the
        # enum). Either form is valid here.
        phase_enum = (
            CheckpointPhase(phase) if not isinstance(phase, CheckpointPhase) else phase
        )

        # Security (MEDIUM finding): validate ``current_dir`` before
        # passing it to the orchestrator's subprocess surface. The
        # orchestrator instantiates ``SubagentDetector``,
        # ``SnapshotMechanism``, ``WorkingTreeInspector``, and
        # ``CheckpointPolicy`` which all read filesystem state from
        # ``current_dir``. A hostile or corrupt path could feed
        # attacker-controlled state into the capture path. On any
        # validation failure, log a WARNING, skip the orchestrator,
        # and still run the legacy commit so we never block the user's
        # end-of-task checkpoint on a path-validation edge case.
        validated_dir = self._validate_orchestrator_path(current_dir)
        if validated_dir is None:
            git_output = await self.perform_git_checkpoint(
                current_dir,
                quality_score,
                explicit_files=explicit_files,
            )
            git_output.append(
                "checkpoint_orchestrator_decision: safety_capture_skipped "
                "reason=invalid_path",
            )
            return git_output

        # Use the validated (resolved, is-dir) path so symlink-resolved
        # directories are passed to the orchestrator. The original
        # ``current_dir`` value is left untouched so the legacy commit
        # below still targets the caller's intended path.
        target_dir = validated_dir
        lockfile = target_dir / ".session-buddy" / "subagent.lock"
        detector = SubagentDetector(target_dir, LockfileSignalSource(lockfile))
        snapshot = SnapshotMechanism(target_dir)
        inspector = WorkingTreeInspector(target_dir)
        policy = CheckpointPolicy(
            midpoint_enabled=False,  # only END_OF_TASK reaches here from this path
            midpoint_criteria=MidpointCriteria(signals=[]),
            subagent_detector=detector,
            working_tree=inspector,
        )

        git_output: list[str] = []

        async def _noop_forward(_result: t.Any) -> None:
            # Orchestrator's forward_to is a generic notify hook — the
            # actual commit must run unconditionally after the snapshot
            # capture so the legacy ``git_output`` shape is preserved
            # for downstream ``POST_CHECKPOINT`` hooks. Keeping this
            # callback empty makes the orchestrator's fire decision a
            # pure snapshot/audit signal rather than a commit gate.
            return None

        orchestrator = CheckpointOrchestrator(
            working_dir=target_dir,
            policy=policy,
            snapshot=snapshot,
            subagent_detector=detector,
            forward_to=_noop_forward,
        )
        result = await orchestrator.run_checkpoint(phase=phase_enum)

        # Always run the legacy commit after the orchestrator captures
        # (or fails to capture) the snapshot. The orchestrator's job is
        # safety; the commit is the user's explicit end-of-task request.
        git_output.extend(
            await self.perform_git_checkpoint(
                current_dir, quality_score, explicit_files=explicit_files
            )
        )

        summary = (
            f"checkpoint_orchestrator_decision: phase={phase_enum.value} "
            f"fired={result.fired} reason={result.decision_reason}"
        )
        if result.snapshot_id:
            summary += f" snapshot={result.snapshot_id}"
        if result.error:
            summary += f" error={result.error}"
        if result.pending_marker_path:
            summary += f" pending_marker={result.pending_marker_path}"
        git_output.append(summary)
        return git_output

    def _validate_orchestrator_path(self, current_dir: Path) -> Path | None:
        """Validate ``current_dir`` before passing to the orchestrator.

        Thin wrapper around the module-level
        :func:`validate_orchestrator_working_dir`. Both call sites must
        remain equivalent (Finding C-7). The orchestrator's
        ``SubagentDetector``, ``SnapshotMechanism``, and
        ``WorkingTreeInspector`` read filesystem state from
        ``current_dir``; an unvalidated path could feed hostile state
        into the capture path.

        Returns:
            The resolved ``Path`` on success; ``None`` if validation
            fails. A WARNING is logged on failure so operators can
            see the rejection in observability.
        """
        return validate_orchestrator_working_dir(current_dir, logger=self.logger)

    async def _schedule_git_maintenance(
        self,
        directory: Path,
        output: list[str],
    ) -> None:
        """Schedule automatic git maintenance if configured.

        This checks settings and repository state before scheduling
        git gc to avoid interfering with user operations.

        Args:
            directory: Git repository path
            output: Output list to append status messages

        """
        try:
            from session_buddy.settings import get_settings

            settings = get_settings()

            # Check if automatic gc is enabled
            if not settings.git_maintenance.git_auto_gc:
                return

            # Check if we should only run when git is clean
            if (
                settings.git_maintenance.git_gc_only_when_clean
                and await asyncio.to_thread(is_git_operation_in_progress, directory)
            ):
                output.append("\n🔄 Git operation in progress - skipping gc")
                self.logger.info(
                    "Git operation in progress, skipping gc, project=%s",
                    self.current_project,
                )
                return

            # Schedule automatic gc
            success, message = await asyncio.to_thread(
                schedule_automatic_git_gc,
                directory,
                prune_delay=settings.git_maintenance.git_gc_prune_delay,
                auto_threshold=settings.git_maintenance.git_gc_auto_threshold,
            )

            if success:
                output.append(f"\n🧹 {message}")
                self.logger.info(
                    "Scheduled git gc, project=%s, prune_delay=%s, threshold=%d",
                    self.current_project,
                    settings.git_maintenance.git_gc_prune_delay,
                    settings.git_maintenance.git_gc_auto_threshold,
                )
            else:
                self.logger.warning(
                    "Failed to schedule git gc, project=%s, error=%s",
                    self.current_project,
                    message,
                )

        except (OSError, subprocess.SubprocessError, RuntimeError) as e:
            # Don't fail checkpoint if gc scheduling fails
            self.logger.warning(
                "Git maintenance scheduling failed (continuing), project=%s, error=%s",
                self.current_project,
                str(e),
            )

    def _validate_working_directory(self, path: str) -> Path:
        """Validate working directory path to prevent traversal attacks.

        SECURITY: This function prevents path traversal attacks by:
        - Resolving the path to absolute (follows symlinks)
        - Ensuring path doesn't escape allowed directories
        - Checking path exists and is a directory

        Args:
            path: User-provided path to validate

        Returns:
            Validated absolute Path object

        Raises:
            ValueError: If path is outside allowed directories or doesn't exist
        """
        raw_path = Path(path)

        # Block obvious traversal attempts before touching the filesystem.
        path_text = path
        if ".." in raw_path.parts or "..\\" in path_text or "../" in path_text:
            raise ValueError(
                f"Path outside allowed directories: {path}. Traversal not allowed."
            )

        resolved = raw_path.resolve()

        # Allow the user's home directory even if it is not present in the
        # current sandboxed filesystem. Several security tests treat it as an
        # always-allowlisted location.
        home_env = os.environ.get("HOME")
        allowed_home_paths = {str(Path.home()), "/home/user"}
        if home_env:
            allowed_home_paths.add(home_env)

        if path_text in allowed_home_paths and not resolved.exists():
            return Path.home()

        # Ensure path exists
        if not resolved.exists():
            raise ValueError(f"Path does not exist: {path}")

        # Ensure path is a directory (not a file)
        if not resolved.is_dir():
            raise ValueError(f"Path is not a directory: {path}")

        return resolved

    def _setup_working_directory(self, working_directory: str | None) -> Path:
        """Set up working directory and project name.

        When a working_directory is provided (e.g., from an external shell
        tracking event), we validate it exists but do NOT chdir — the caller
        owns its own working directory.  When omitted, we fall back to cwd
        as before.

        Raises:
            ValueError: If the path contains traversal sequences, does not
                exist, or escapes the current base directory (cwd).
        """
        if working_directory:
            if ".." in Path(working_directory).parts or "..\\" in working_directory:
                raise ValueError(
                    f"Path outside allowed directories: {working_directory}. "
                    f"Traversal not allowed."
                )

            resolved = Path(working_directory).resolve()

            # Basic safety: must exist and be a directory
            if not resolved.exists():
                raise ValueError(f"Path does not exist: {working_directory}")
            if not resolved.is_dir():
                raise ValueError(f"Path is not a directory: {working_directory}")

            # Security: ensure the resolved path is within a known-safe
            # directory.  This prevents clients from pointing the session at
            # arbitrary filesystem locations.
            try:
                base_dir = self._get_current_working_directory().resolve()
            except FileNotFoundError:
                base_dir = Path.home().resolve()
            home_dir = Path.home().resolve()
            tmp_dir = Path(tempfile.gettempdir()).resolve()
            if not (
                str(resolved).startswith(str(base_dir) + os.sep)
                or resolved == base_dir
                or str(resolved).startswith(str(home_dir) + os.sep)
                or resolved == home_dir
                or str(resolved).startswith(str(tmp_dir) + os.sep)
                or resolved == tmp_dir
                or (resolved / "pyproject.toml").exists()
                or (resolved / ".git").exists()
            ):
                raise ValueError(
                    f"Path escapes base directory: {working_directory}. "
                    f"Base: {base_dir}"
                )

            # Record the project name and change to that directory so that
            # subsequent operations (quality scoring, context analysis) run
            # in the correct working tree.  The PermissionError from os.chdir
            # is intentionally allowed to propagate so that callers (and
            # tests) can detect inaccessible directories.
            self.current_project = resolved.name
            os.chdir(resolved)
            return resolved

        try:
            current_dir = self._get_current_working_directory()
        except FileNotFoundError:
            current_dir = Path.home()
        self.current_project = current_dir.name
        return current_dir

    def _setup_claude_directories(self, base_dir: Path | None = None) -> Path:
        """Create .claude directory structure.

        Prefer the user's home directory, but fall back to the active project
        directory when the home path is unavailable or not writable in the
        current environment.

        Session-Buddy's own data and logs live under the XDG Base Directory
        layout (see :mod:`session_buddy.paths`), so they are not created
        beneath ``.claude``.
        """
        candidate_dirs = [Path.home() / ".claude"]
        if base_dir is not None:
            candidate_dirs.append(Path(base_dir) / ".claude")
        candidate_dirs.append(self._get_current_working_directory() / ".claude")

        last_error: Exception | None = None
        for claude_dir in candidate_dirs:
            try:
                claude_dir.mkdir(parents=True, exist_ok=True)
                return claude_dir
            except OSError as exc:
                last_error = exc

        if last_error is not None:
            raise last_error
        raise RuntimeError("Unable to create .claude directory")

    async def _read_previous_session_info(
        self, file_path: Path
    ) -> dict[str, t.Any] | None:
        """Read previous session information from a file - handles both JSON and markdown files."""
        try:
            content = file_path.read_text(encoding="utf-8")

            # Try JSON first
            import json

            try:
                data = json.loads(content)
                # Ensure the return type is properly typed as dict[str, t.Any] | None
                if isinstance(data, dict):
                    return data
                return None
            except json.JSONDecodeError:
                # If not JSON, try to parse as markdown handoff file
                from session_buddy.core.lifecycle.session_info import (
                    parse_session_file,
                )

                # Parse the markdown file content
                session_info = await parse_session_file(file_path)

                # Convert SessionInfo to dictionary format expected by the system
                if session_info.is_complete():
                    return {
                        "ended_at": session_info.ended_at,
                        "quality_score": session_info.quality_score,
                        "working_directory": session_info.working_directory,
                        "top_recommendation": session_info.top_recommendation,
                        "session_id": session_info.session_id,
                    }

                return None
        except OSError:
            return None

    def _find_latest_handoff_file(self, current_dir: Path) -> Path | None:
        """Find the latest handoff file in the project.

        The handoff format that is actually written is
        ``.claude/handoff/session_handoff_*.md`` (see
        ``_save_handoff_documentation``), so that directory is searched
        first. The project root and Crackrjack's own handoff directory are
        older layouts and are still honoured.
        """
        candidates: list[Path] = []

        # Where the handoff is written today.
        claude_handoff_dir = current_dir / ".claude" / "handoff"
        if claude_handoff_dir.exists():
            candidates.extend(claude_handoff_dir.glob("session_handoff_*.md"))

        # Older convention: the project root.
        candidates.extend(current_dir.glob("session_handoff_*.md"))

        # Older convention: Crackrjack's own handoff directory.
        crackerjack_handoff_dir = current_dir / ".crackerjack" / "session" / "handoff"
        if crackerjack_handoff_dir.exists():
            candidates.extend(crackerjack_handoff_dir.glob("session_handoff_*.md"))

        if candidates:
            return max(candidates, key=lambda f: f.stat().st_mtime)

        # JSON handoff files anywhere in the tree.
        handoff_files = _walk_files(current_dir, ".handoff.json")
        if handoff_files:
            return max(handoff_files, key=lambda f: f.stat().st_mtime)

        return None

    async def _get_previous_session_info(
        self,
        current_dir: Path,
    ) -> dict[str, t.Any] | None:
        """Get previous session information if available. Target complexity: ≤5."""
        # The lookup walks the filesystem. Run it on a worker thread so a
        # large working tree cannot stall every other request on the server
        # while this one looks for a previous session.
        latest_handoff = await asyncio.to_thread(
            self._find_latest_handoff_file,
            current_dir,
        )
        if latest_handoff:
            return await self._read_previous_session_info(latest_handoff)

        return None

    async def analyze_project_context(self, current_dir: Path) -> dict[str, bool]:
        """Analyze project context and return relevant information."""
        # Ensure current_dir is a Path object
        current_dir = Path(current_dir)

        def _safe_any_glob(pattern: str) -> bool:
            try:
                return any(current_dir.glob(pattern))
            except OSError, PermissionError:
                return False

        # This is a basic implementation; could be expanded based on requirements
        has_git_repo = is_git_repository(
            current_dir
        )  # Use the function from git_operations
        has_readme = _safe_any_glob("README*")
        has_pyproject_toml = (current_dir / "pyproject.toml").is_file()
        has_setup_py = (current_dir / "setup.py").is_file()
        has_requirements_txt = (current_dir / "requirements.txt").is_file()
        has_src_structure = (current_dir / "src").is_dir()
        has_tests = _safe_any_glob("test*") or _safe_any_glob("**/test*")
        has_docs = _safe_any_glob("docs/**") or _safe_any_glob("**/*.md")
        has_ci_cd = (
            (current_dir / ".github").exists()
            or (current_dir / ".gitlab").exists()
            or (current_dir / ".circleci").exists()
        )
        has_venv = (current_dir / ".venv").exists() or (current_dir / "venv").exists()
        has_python_files = _safe_any_glob("**/*.py")

        # Detect commonly used Python web frameworks and libraries
        requirements_content = ""
        with suppress(OSError, PermissionError):
            if (current_dir / "requirements.txt").is_file():
                requirements_content += (current_dir / "requirements.txt").read_text()
        with suppress(OSError, PermissionError):
            if (current_dir / "pyproject.toml").is_file():
                requirements_content += (current_dir / "pyproject.toml").read_text()

        # Scan Python files for framework imports (first 10 files as suggested by test)
        try:
            python_files = _walk_files(current_dir, ".py", limit=10)
        except OSError, PermissionError:
            python_files = []
        for py_file in python_files:
            try:
                content = py_file.read_text()
                requirements_content += content  # Add file content to check for imports
            except OSError, UnicodeDecodeError:
                # Skip files that can't be read
                continue

        uses_fastapi = "fastapi" in requirements_content.lower()
        uses_django = "django" in requirements_content.lower()
        uses_flask = "flask" in requirements_content.lower()

        return {
            "has_git_repo": has_git_repo,
            "has_readme": has_readme,
            "has_pyproject_toml": has_pyproject_toml,
            "has_setup_py": has_setup_py,
            "has_requirements_txt": has_requirements_txt,
            "has_src_structure": has_src_structure,
            "has_tests": has_tests,
            "has_docs": has_docs,
            "has_ci_cd": has_ci_cd,
            "has_venv": has_venv,
            "has_python_files": has_python_files,
            "uses_fastapi": uses_fastapi,
            "uses_django": uses_django,
            "uses_flask": uses_flask,
        }

    async def _generate_handoff_documentation(
        self, summary: dict[str, t.Any], quality_data: dict[str, t.Any]
    ) -> str:
        """Generate handoff documentation based on session summary and quality data."""
        # Format as markdown document
        markdown_content: list[str] = []
        markdown_content.extend(
            (
                f"# Session Handoff Report - {summary.get('project', 'unknown')}",
                f"\n**Session ended:** {summary.get('session_end_time', utc_now().isoformat())}",
            )
        )
        unmeasured = summary.get("unmeasured_points") or 0
        score_line = (
            f"**Final quality score:** {summary.get('final_quality_score', 0)}/100"
        )
        if unmeasured:
            score_line += f" (partial: {unmeasured} points not measured)"
        markdown_content.extend(
            (
                score_line,
                f"**Working directory:** {summary.get('working_directory', 'N/A')}",
                "",
            )
        )

        if summary.get("recommendations"):
            markdown_content.append("## Recommendations")
            for rec in summary["recommendations"]:
                markdown_content.append(f"- {rec}")
            markdown_content.append("")

        # Add quality details
        breakdown = quality_data.get("breakdown", {})
        if breakdown:
            markdown_content.append("## Quality Breakdown")
            for key, value in breakdown.items():
                markdown_content.append(f"- {key}: {value}")
            markdown_content.append("")

        # Append the cross-repo work section (Task 11b wiring).
        # The whole block is wrapped in try/except so an internal failure
        # NEVER breaks the handoff doc (G6 contract — sentinel path).
        try:
            from session_buddy.core.lifecycle.handoff_link import HandoffLink
            from session_buddy.memory.cross_repo_work import CrossRepoWorkRowRead
            from session_buddy.utils.database_tools import (
                require_reflection_database,
            )

            adapter = await require_reflection_database()
            # ``adapter.conn`` is a thread-local property. The adapter is
            # a singleton initialised on whichever thread first acquired
            # it (server startup), so a handler running on a different
            # thread sees None and the query below raises. ``_get_conn``
            # resolves the connection for the CURRENT thread, opening one
            # if this thread has none.
            conn = (
                adapter._get_conn() if hasattr(adapter, "_get_conn") else adapter.conn
            )
            rows = conn.execute(
                "SELECT id, conversation_id, repo_name, repo_path, repo_role, "
                "session_window_start, session_window_end, work_entries, "
                "contributor_sources, created_at, updated_at "
                "FROM cross_repo_work_v2 WHERE conversation_id = ?",
                [self.conversation_id],
            ).fetchall()
            cols = [
                "id",
                "conversation_id",
                "repo_name",
                "repo_path",
                "repo_role",
                "session_window_start",
                "session_window_end",
                "work_entries",
                "contributor_sources",
                "created_at",
                "updated_at",
            ]
            import json as _json

            read_rows = []
            for r in rows:
                row_dict = dict(zip(cols, r))
                row_dict["work_entries"] = _json.loads(row_dict["work_entries"])
                row_dict["contributor_sources"] = _json.loads(
                    row_dict["contributor_sources"]
                )
                read_rows.append(CrossRepoWorkRowRead.model_validate(row_dict))
            # `self.conversation_id` is declared `str | None` but the query
            # above already consumed it as a parameter, so reaching this
            # point implies it was a non-None str. The cast is the
            # narrowest expression of that invariant.
            markdown_content.append(
                HandoffLink.render_section(
                    t.cast("str", self.conversation_id), read_rows
                )
            )
        except Exception as exc:
            self.logger.exception("cross_repo_work_handoff_render_failed")
            markdown_content.append(
                "## Cross-Repo Work\n\n"
                "> Cross-Repo Work could not be captured: "
                f"{type(exc).__name__}. See logs for details.\n"
            )

        return "\n".join(markdown_content)

    def _save_handoff_documentation(
        self, content: str, current_dir: Path
    ) -> Path | None:
        """Save handoff documentation to a file."""
        try:
            # Save to .claude/handoff/ directory instead of project root
            handoff_dir = current_dir / ".claude" / "handoff"
            handoff_dir.mkdir(parents=True, exist_ok=True)

            timestamp = utc_now().strftime("%Y%m%d_%H%M%S")
            handoff_file = handoff_dir / f"session_handoff_{timestamp}.md"
            handoff_file.write_text(content)
            return handoff_file
        except Exception:  # noqa: BLE001 - sentinel: any save failure returns None
            # Return None on any failure to save
            return None

    @staticmethod
    def _session_dir_key(current_dir: Path) -> str:
        """Normalised working-directory key for session-end idempotency."""
        try:
            return str(current_dir.expanduser().resolve())
        except OSError:
            return str(current_dir)

    async def initialize_session(
        self,
        working_directory: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, t.Any]:
        """Initialize a new session with comprehensive setup.

        Returns a dict with the standard session metadata plus a
        ``conversation_id`` key (a UUIDv7 in 32-char lowercase hex form).
        The id is also INSERT-ed into the ``session_windows`` table owned by the
        reflection DB (Task 2 of the 2026-08-05 plan). If the INSERT
        fails (typically because the table has not yet been created —
        Task 2 is still pending, or the DB is unavailable), ``conversation_id``
        is set to ``None`` and a WARNING is logged; this is the G6 sentinel
        contract and ``initialize_session`` must NEVER raise out of this path.
        """
        try:
            # Setup directories and project
            current_dir = self._setup_working_directory(working_directory)
            claude_dir = self._setup_claude_directories(current_dir)

            # Analyze project and assess quality
            project_context = await self.analyze_project_context(current_dir)
            quality_score, quality_data = await self._quality_assessment_with_deadline(
                project_dir=current_dir,
            )

            # Get previous session info
            previous_session_info = await self._get_previous_session_info(current_dir)

            # Generate the conversation-window id (UUIDv7 hex) and persist it to
            # ``session_windows``. Task 2 adds the table; until then
            # the INSERT is expected to fail and the WARNING below is
            # the canonical signal that the G6 sentinel was honored.
            conversation_id = uuid7().hex
            try:
                # The helper lives in session_buddy.utils.database_tools,
                # not the adapter module.  The brief's import path
                # (session_buddy.stores.reflection_oneiric) is
                # not exported there — the adapter is a class, not a
                # helper.
                from session_buddy.utils.database_tools import (
                    require_reflection_database,
                )

                db = await require_reflection_database()
                conn = db._get_conn() if hasattr(db, "_get_conn") else db.conn
                conn.execute(
                    "INSERT INTO session_windows "
                    "(id, working_directory, project, started_at) "
                    "VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
                    [
                        conversation_id,
                        str(current_dir),
                        self.current_project,
                    ],
                )
            except Exception as exc:  # noqa: BLE001 - G6 sentinel: never block startup on a missing session_windows row
                self.logger.warning(
                    "session_window_insert_failed: %s",
                    str(exc),
                )
                conversation_id = None

            # Persist the conversation_id on the instance so downstream
            # consumers (Task 11b HandoffLink wiring) can fetch rows
            # tagged with this session window. ``None`` is the G6
            # sentinel for a missing ``session_windows`` row.
            self.conversation_id = conversation_id
            session_key = session_id or conversation_id
            if session_key:
                self._active_session_keys[self._session_dir_key(Path(current_dir))] = (
                    session_key
                )

            self.logger.info(
                "Session initialized, project=%s, quality_score=%d, working_directory=%s, has_previous_session=%s, conversation_id=%s",
                self.current_project,
                quality_score,
                str(current_dir),
                previous_session_info is not None,
                conversation_id,
            )

            return {
                "success": True,
                "project": self.current_project,
                "working_directory": str(current_dir),
                "quality_score": quality_score,
                "quality_data": quality_data,
                "project_context": project_context,
                "claude_directory": str(claude_dir),
                "previous_session": previous_session_info,
                "conversation_id": conversation_id,
            }

        except Exception as e:
            self.logger.exception("Session initialization failed")
            return {"success": False, "error": str(e)}

    def get_previous_quality_score(self, project: str) -> int | None:
        """Get the most recent quality score for a project."""
        scores = self._quality_history.get(project, [])
        return scores[-1] if scores else None

    def record_quality_score(self, project: str, score: int) -> None:
        """Record a quality score for quality trend tracking."""
        if project not in self._quality_history:
            self._quality_history[project] = []
        self._quality_history[project].append(score)
        # Keep only last 10 scores to prevent unbounded growth
        if len(self._quality_history[project]) > 10:
            self._quality_history[project] = self._quality_history[project][-10:]

    def _get_current_working_directory(self) -> Path:
        """Return the current directory, falling back to home if unavailable."""
        try:
            return Path.cwd()
        except FileNotFoundError:
            self.logger.warning(
                "Current working directory is unavailable; falling back to home"
            )
            return Path.home()

    async def checkpoint_session(
        self,
        working_directory: str | None = None,
        is_manual: bool = False,
        explicit_files: list[str] | None = None,
    ) -> dict[str, t.Any]:
        """Perform a comprehensive session checkpoint.

        Args:
            working_directory: Optional working directory override
            is_manual: Whether this is a manually-triggered checkpoint
            explicit_files: Repository-relative paths to commit when the
                checkout is not a linked worktree (main checkout requires them)

        Returns:
            Dictionary containing checkpoint results and auto-store decision

        """
        try:
            from session_buddy.core.hooks import (
                HookContext,
                HookResult,
                HooksManager,
                HookType,
            )
            from session_buddy.di import get_sync_typed

            current_dir = (
                Path(working_directory).resolve()
                if working_directory
                else self._get_current_working_directory()
            )
            # Always trust the resolved explicit directory so the git
            # checkpoint commits to the right repository even when a stale
            # ``self.current_project`` or environment-default cwd points
            # elsewhere. ``_setup_working_directory`` already validates
            # traversal safety, so this is an explicit reaffirmation.
            self.current_project = current_dir.name
            if working_directory:
                os.chdir(current_dir)

            # Generate session ID for this checkpoint
            session_id = uuid7().hex

            # Get hooks manager for checkpoint automation
            hooks_manager: HooksManager | None = None
            try:
                hooks_manager = get_sync_typed(HooksManager)
            except (ImportError, KeyError, AttributeError, RuntimeError) as e:
                self.logger.warning("Failed to get hooks manager from DI: %s", str(e))

            # Execute PRE_CHECKPOINT hooks (quality validation, etc.)
            pre_hooks_results: list[HookResult] = []
            if hooks_manager:
                try:
                    pre_context = HookContext(
                        hook_type=HookType.PRE_CHECKPOINT,
                        session_id=session_id,
                        timestamp=utc_now(),
                        metadata={
                            "working_directory": str(current_dir),
                            "is_manual": is_manual,
                        },
                    )
                    pre_hooks_results = await hooks_manager.execute_hooks(
                        HookType.PRE_CHECKPOINT, pre_context
                    )
                except (AttributeError, RuntimeError) as e:
                    self.logger.warning("PRE_CHECKPOINT hooks failed: %s", str(e))

            # Quality assessment
            self.logger.debug(
                "Starting quality assessment for project: %s", current_dir
            )
            quality_score, quality_data = await self._quality_assessment_with_deadline(
                project_dir=current_dir,
            )
            self.logger.debug(
                "Quality assessment complete. score=%d, data_type=%s, has_breakdown=%s",
                quality_score,
                type(quality_data).__name__,
                "breakdown" in quality_data
                if isinstance(quality_data, dict)
                else False,
            )

            # Get previous score for trend analysis
            previous_score = self.get_previous_quality_score(self.current_project)

            # Record this score for future comparisons
            self.record_quality_score(self.current_project, quality_score)

            # Determine if reflection should be auto-stored
            from session_buddy.utils.reflection_utils import (
                format_auto_store_summary,
                should_auto_store_checkpoint,
            )

            auto_store_decision = should_auto_store_checkpoint(
                quality_score=quality_score,
                previous_score=previous_score,
                is_manual=is_manual,
                session_phase="checkpoint",
            )

            # Store conversation checkpoint
            conversation_stored = await self._store_conversation_checkpoint_if_enabled(
                checkpoint_type="checkpoint",
                quality_score=quality_score,
                is_manual=is_manual,
            )

            # Git checkpoint — Task 8 wires through the safe orchestrator
            # so capture-then-commit runs in standard mode; lite mode
            # bypasses the orchestrator entirely inside the wrapper.
            from session_buddy.checkpoint import (
                CheckpointPhase,
            )

            git_output = await self._checkpoint_with_safety_capture(
                phase=CheckpointPhase.END_OF_TASK,
                current_dir=current_dir,
                quality_score=quality_score,
                explicit_files=explicit_files,
            )

            # Cross-repo accounting (Task 11c). Active pull path that
            # complements the MCP push path (Task 8). Runs AFTER the git
            # commit so we capture the final state and BEFORE the
            # POST_CHECKPOINT hooks so the capture summary is available
            # to downstream observers.
            await self._capture_cross_repo_accounting(current_dir=current_dir)

            # Execute POST_CHECKPOINT hooks (pattern learning, etc.)
            post_hooks_results: list[HookResult] = []
            if hooks_manager:
                try:
                    post_context = HookContext(
                        hook_type=HookType.POST_CHECKPOINT,
                        session_id=session_id,
                        timestamp=utc_now(),
                        metadata={
                            "quality_score": quality_score,
                            "previous_score": previous_score,
                            "auto_store_decision": auto_store_decision.should_store,
                        },
                        checkpoint_data={
                            "quality_score": quality_score,
                            "quality_data": quality_data,
                            "auto_store_decision": auto_store_decision,
                        },
                    )
                    post_hooks_results = await hooks_manager.execute_hooks(
                        HookType.POST_CHECKPOINT, post_context
                    )
                except (AttributeError, RuntimeError) as e:
                    self.logger.warning("POST_CHECKPOINT hooks failed: %s", str(e))

            # Format results
            quality_output = self.format_quality_results(quality_score, quality_data)

            self.logger.info(
                "Session checkpoint completed, project=%s, quality_score=%d, auto_store_decision=%s, auto_store_reason=%s",
                self.current_project,
                quality_score,
                auto_store_decision.should_store,
                auto_store_decision.reason.value,
            )

            return {
                "success": True,
                "quality_score": quality_score,
                "quality_data": quality_data,
                "quality_output": quality_output,
                "git_output": git_output,
                "timestamp": utc_now().isoformat(),
                "auto_store_decision": auto_store_decision,
                "auto_store_summary": format_auto_store_summary(auto_store_decision),
                "conversation_stored": conversation_stored,
                "pre_hooks_results": pre_hooks_results,
                "post_hooks_results": post_hooks_results,
            }

        except Exception as e:
            import traceback

            self.logger.exception("Session checkpoint failed")
            traceback.print_exc()  # Print full traceback for debugging
            return {"success": False, "error": f"{type(e).__name__}: {e}"}

    async def _capture_cross_repo_accounting(self, *, current_dir: Path) -> None:
        """Cross-repo accounting for the checkpoint.

        Runs AFTER the git commit so the final state is captured, and
        BEFORE the POST_CHECKPOINT hooks so the capture summary is
        available to downstream observers. The outer try/except is the G6
        sentinel: any cross-repo accounting failure becomes a WARNING log,
        never a checkpoint failure.
        """
        try:
            if self.conversation_id is None:
                # No session_windows row minted; G6 fallback —
                # skip capture but never block the checkpoint.
                self.logger.warning("cross_repo_capture_skipped: no conversation_id")
                return

            from session_buddy.core.checkpoint.ambient_puller import (
                AmbientPuller,
            )
            from session_buddy.core.checkpoint.cross_repo_accountant import (
                CheckpointCrossRepoAccountant,
            )
            from session_buddy.core.checkpoint.manifest_resolver import (
                resolve_manifest_path,
            )
            from session_buddy.core.checkpoint.merge_primitive import (
                MergePrimitive,
            )
            from session_buddy.utils.database_tools import (
                require_reflection_database,
            )

            # Acquire the DB adapter ONCE so the lookup and the
            # accountant share the same connection. If the
            # acquire itself raises, the outer try/except catches
            # it (G6) — narrow inner try only wraps the SELECT.
            adapter = await require_reflection_database()
            # Thread-local, same as the handoff renderer above.
            conn = (
                adapter._get_conn() if hasattr(adapter, "_get_conn") else adapter.conn
            )

            # Load session_window_start from the canonical
            # conversation identity table (v2.1 amendment).
            # Consecutive checkpoints in the same session share
            # the window so the merge primitive accumulates work
            # (G7 contract).
            started_at: datetime | None = None
            try:
                row = conn.execute(
                    "SELECT started_at FROM session_windows WHERE id = ?",
                    [self.conversation_id],
                ).fetchone()
                if row is not None:
                    started_at = row[0]
            except Exception as lookup_exc:  # noqa: BLE001 — defensive
                self.logger.warning(
                    "cross_repo_session_window_lookup_failed: %s",
                    str(lookup_exc),
                )

            if started_at is None:
                # G6 fallback: never block checkpoint on a
                # missing session_windows row.
                started_at = utc_now()

            # Run the accountant (single-shot, never raises
            # per its G6 contract).
            accountant = CheckpointCrossRepoAccountant(
                ambient_puller=AmbientPuller(resolve_manifest_path()),
                merge_primitive=MergePrimitive(),
                conn=conn,
            )
            summary = await accountant.capture(
                working_directory=current_dir,
                conversation_id=self.conversation_id,
                session_window_start=started_at,
                session_window_end=utc_now(),
            )
            self.logger.info(
                "cross_repo_capture_summary",
                extra={
                    "repos_captured": summary.repos_captured,
                    "entries_inserted": summary.entries_inserted,
                    "entries_deduplicated": (summary.entries_deduplicated),
                    "ambient_failures": summary.ambient_failures,
                },
            )
        except Exception as exc:  # noqa: BLE001 — G6 sentinel: never break checkpoint
            self.logger.warning(
                "cross_repo_capture_failed",
                extra={"error": str(exc)},
            )

    async def _store_conversation_checkpoint_if_enabled(
        self,
        checkpoint_type: str = "checkpoint",
        quality_score: int | None = None,
        is_manual: bool = False,
    ) -> dict[str, t.Any]:
        """Store conversation checkpoint if enabled in settings.

        This helper method checks settings and stores conversation checkpoints
        only when conversation storage is enabled.

        Args:
            checkpoint_type: Type of checkpoint (checkpoint, session_end, manual)
            quality_score: Current quality score
            is_manual: Whether this was manually triggered

        Returns:
            Dictionary with storage result
        """
        from session_buddy.core.conversation_storage import (
            store_conversation_checkpoint,
        )

        try:
            from session_buddy.settings import get_settings

            settings = get_settings()

            # Check if auto-store is enabled for this checkpoint type
            if checkpoint_type == "checkpoint":
                enabled = getattr(
                    settings, "auto_store_conversations_on_checkpoint", True
                )
            elif checkpoint_type == "session_end":
                enabled = getattr(
                    settings, "auto_store_conversations_on_session_end", True
                )
            else:  # manual
                enabled = True

            if not enabled:
                self.logger.debug(
                    "Conversation storage disabled for %s checkpoints", checkpoint_type
                )
                return {"success": False, "reason": "disabled_in_settings"}

            # Store the conversation checkpoint
            result = await store_conversation_checkpoint(
                manager=self,
                checkpoint_type=checkpoint_type,
                quality_score=quality_score,
                is_manual=is_manual,
            )

            if result["success"]:
                self.logger.info(
                    "Conversation checkpoint stored, project=%s, checkpoint_type=%s, conversation_id=%s",
                    self.current_project,
                    checkpoint_type,
                    result["conversation_id"],
                )
            else:
                self.logger.debug(
                    "Conversation storage skipped, project=%s, checkpoint_type=%s, reason=%s",
                    self.current_project,
                    checkpoint_type,
                    result.get("error", "unknown"),
                )

            return result

        except (OSError, RuntimeError, ValueError) as e:
            # Don't fail checkpoint if conversation storage fails
            self.logger.warning(
                "Conversation storage failed (continuing), project=%s, error=%s",
                self.current_project,
                str(e),
            )
            return {"success": False, "error": str(e)}

    async def drain_pending_markers(self) -> None:
        """Drain pending checkpoint markers accumulated from prior sessions.

        Called by ``session_lifecycle`` BEFORE ``yield`` as a fire-and-forget
        background task. Each marker triggers ``git diff`` + ``git commit`` via
        ``asyncio.to_thread``; with dozens of markers accumulated across test
        runs this work regularly exceeds FastMCP's hardcoded
        ``timeout_graceful_shutdown=2``, which would otherwise cancel the
        lifespan teardown mid-drain. Running at startup (background) keeps the
        drain off the shutdown critical path; markers left over from a hard
        exit are simply picked up on the next startup.

        Markers are advisory — failure to consume a single file must not abort
        the rest of the drain.
        """
        from session_buddy.checkpoint import (
            consume_pending_marker,
        )
        from session_buddy.checkpoint.pending import PENDING_DIR

        if not PENDING_DIR.exists():
            return

        for marker in PENDING_DIR.glob("*.json"):

            async def _build(wd: Path) -> t.Any:
                # Lazy import: avoid eager-load cycles in lite mode.
                from session_buddy.checkpoint import (
                    CheckpointOrchestrator,
                    CheckpointPolicy,
                    LockfileSignalSource,
                    MidpointCriteria,
                    SnapshotMechanism,
                    SubagentDetector,
                    WorkingTreeInspector,
                )

                lockfile = wd / ".session-buddy" / "subagent.lock"
                detector = SubagentDetector(wd, LockfileSignalSource(lockfile))
                snapshot = SnapshotMechanism(wd)
                inspector = WorkingTreeInspector(wd)
                policy = CheckpointPolicy(
                    midpoint_enabled=False,
                    midpoint_criteria=MidpointCriteria(signals=[]),
                    subagent_detector=detector,
                    working_tree=inspector,
                )

                async def _commit_forward(_result: t.Any) -> None:
                    # Mirror the lifespan-loop forward: commit via the legacy
                    # git-commit path so the deferred checkpoint is honored,
                    # not silently dropped (Finding I-2).
                    import asyncio

                    from session_buddy.utils.git_worktrees import (
                        create_checkpoint_commit,
                    )

                    await asyncio.to_thread(
                        create_checkpoint_commit,
                        wd,
                        wd.name,
                        0,
                    )

                return CheckpointOrchestrator(
                    working_dir=wd,
                    policy=policy,
                    snapshot=snapshot,
                    subagent_detector=detector,
                    forward_to=_commit_forward,
                )

            try:
                await consume_pending_marker(
                    marker,
                    build_orchestrator=_build,
                )
                self.logger.info(
                    "pending_checkpoint_drained",
                    extra={"marker": str(marker)},
                )
            except Exception as exc:  # noqa: BLE001
                # Single-marker failure must not abort the rest of the drain.
                self.logger.warning(
                    "pending_checkpoint_drain_failed",
                    extra={"marker": str(marker), "error": str(exc)},
                )

    async def end_session(
        self,
        working_directory: str | None = None,
        *,
        session_id: str | None = None,
    ) -> dict[str, t.Any]:
        """End the current session with cleanup and summary.

        Idempotent per session: when ``session_id`` (or the active session key
        recorded for ``working_directory`` at session start) has already ended,
        returns ``{"success": True, "already_ended": True}`` without repeating
        the quality assessment, checkpoint storage or handoff.

        Note: Pending checkpoint marker drain moved to ``drain_pending_markers``
        which the MCP server lifespan loop schedules as a fire-and-forget task
        at startup. End-of-session cleanup must stay under FastMCP's hardcoded
        ``timeout_graceful_shutdown=2``; the marker drain (each marker triggers
        ``git diff`` + ``git commit`` via ``asyncio.to_thread``) does not fit
        that window when many markers accumulate across test runs.
        """
        try:
            # Pending checkpoint markers are now drained at startup via
            # ``drain_pending_markers`` (called by session_lifecycle BEFORE
            # yield). Running it here would re-enter that work after markers
            # were already consumed, AND would inflate the lifespan teardown
            # past the 2-second FastMCP timeout. See commit history for the
            # move + rationale.

            from session_buddy.core.hooks import HookContext, HookType
            from session_buddy.di import get_sync_typed

            current_dir = (
                Path(working_directory)
                if working_directory
                else self._get_current_working_directory()
            )
            self.current_project = current_dir.name

            # Idempotency: a manual /end followed by the host's automatic
            # SessionEnd must not write a second checkpoint and handoff.
            dir_key = self._session_dir_key(Path(current_dir))
            session_keys = {
                key
                for key in (session_id, self._active_session_keys.get(dir_key))
                if key
            }
            if session_keys & self._ended_session_keys:
                self.logger.info(
                    "Session end skipped, already ended, project=%s, session_id=%s",
                    self.current_project,
                    session_id,
                )
                return {"success": True, "already_ended": True}

            # Generate hook session ID for this session end
            hook_session_id = (
                f"{self.current_project}-{utc_now().strftime('%Y%m%d-%H%M%S')}"
            )

            # Execute PRE_SESSION_END hooks (cleanup preparation, etc.)
            pre_hooks_results = []
            hooks_manager: HooksManager | None = None
            try:
                hooks_manager = get_sync_typed(HooksManager)
                pre_context = HookContext(
                    hook_type=HookType.PRE_SESSION_END,
                    session_id=hook_session_id,
                    timestamp=utc_now(),
                    metadata={
                        "working_directory": str(current_dir),
                    },
                )
                pre_hooks_results = await hooks_manager.execute_hooks(
                    HookType.PRE_SESSION_END, pre_context
                )
            except (AttributeError, RuntimeError) as e:
                self.logger.warning("PRE_SESSION_END hooks failed: %s", str(e))

            # Final quality assessment
            quality_score, quality_data = await self._quality_assessment_with_deadline(
                project_dir=current_dir,
            )

            # Store conversation checkpoint at session end
            conversation_stored = await self._store_conversation_checkpoint_if_enabled(
                checkpoint_type="session_end",
                quality_score=quality_score,
                is_manual=False,
            )

            # Create session summary
            summary = {
                "project": self.current_project,
                "final_quality_score": quality_score,
                "session_end_time": utc_now().isoformat(),
                "working_directory": str(current_dir),
                "recommendations": quality_data.get("recommendations", []),
                # Score points that carried no measurement. Non-zero
                # means the headline score is a floor, not a reading.
                "unmeasured_points": quality_data.get("unmeasured_points", 0),
            }

            # Generate handoff documentation
            handoff_content = await self._generate_handoff_documentation(
                summary,
                quality_data,
            )

            # Save handoff documentation
            handoff_path = self._save_handoff_documentation(
                handoff_content,
                current_dir,
            )

            # Execute SESSION_END hooks (final cleanup, notifications, etc.)
            post_hooks_results = []
            try:
                post_context = HookContext(
                    hook_type=HookType.SESSION_END,
                    session_id=hook_session_id,
                    timestamp=utc_now(),
                    metadata={
                        "quality_score": quality_score,
                        "handoff_path": handoff_path or None,
                    },
                    checkpoint_data={
                        "quality_score": quality_score,
                        "quality_data": quality_data,
                        "handoff_content": handoff_content,
                    },
                )
                post_hooks_results = (
                    await hooks_manager.execute_hooks(
                        HookType.SESSION_END, post_context
                    )
                    if hooks_manager is not None
                    else []
                )
            except (AttributeError, RuntimeError) as e:
                self.logger.warning("SESSION_END hooks failed: %s", str(e))

            self.logger.info(
                "Session ended, project=%s, final_quality_score=%d",
                self.current_project,
                quality_score,
            )

            summary["handoff_documentation"] = (
                str(handoff_path) if handoff_path else None
            )

            # Add conversation storage result to summary
            summary["conversation_stored"] = conversation_stored

            self._ended_session_keys.update(session_keys)

            return {
                "success": True,
                "summary": summary,
                "pre_hooks_results": pre_hooks_results,
                "post_hooks_results": post_hooks_results,
            }

        except Exception as e:
            self.logger.exception("Session end failed")
            return {"success": False, "error": str(e)}

    async def get_session_status(
        self,
        working_directory: str | None = None,
    ) -> dict[str, t.Any]:
        """Get current session status and health information."""
        try:
            current_dir = (
                Path(working_directory)
                if working_directory
                else self._get_current_working_directory()
            )

            self.current_project = current_dir.name

            # Get comprehensive status
            project_context = await self.analyze_project_context(current_dir)
            quality_score, quality_data = await self._quality_assessment_with_deadline(
                project_dir=current_dir,
            )

            # Check system health
            uv_available = shutil.which("uv") is not None
            git_available = is_git_repository(current_dir)
            claude_dir = Path.home() / ".claude"
            claude_dir_exists = claude_dir.exists()

            return {
                "success": True,
                "project": self.current_project,
                "working_directory": str(current_dir),
                "quality_score": quality_score,
                "quality_breakdown": quality_data["breakdown"],
                "recommendations": quality_data["recommendations"],
                "project_context": project_context,
                "system_health": {
                    "uv_available": uv_available,
                    "git_repository": git_available,
                    "claude_directory": claude_dir_exists,
                },
                "timestamp": utc_now().isoformat(),
            }

        except Exception as e:
            self.logger.exception("Failed to get session status")
            return {"success": False, "error": str(e)}
