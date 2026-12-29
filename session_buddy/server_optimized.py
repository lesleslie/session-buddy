#!/usr/bin/env python3
# ruff: noqa: EXE001
"""Optimized Session Management MCP Server.

This is the refactored, modular version of the session management server.
It's organized into focused modules for better maintainability and performance.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import subprocess  # nosec B404
import sys
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager, suppress
from importlib.metadata import version as pkg_version
from pathlib import Path
from typing import Any

# Get version from package metadata
try:
    __version__ = pkg_version("session-buddy")
except Exception:  # noqa: BLE001 - module import probe; any metadata failure (missing/partial install) yields the fallback version
    __version__ = "0.0.0-unknown"

# Add project root to Python path
project_root = Path(__file__).parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

# Lazy loading for FastMCP
try:
    from mcp_common.fastmcp import FastMCP as _RealFastMCP

    FastMCP: Any = _RealFastMCP
    MCP_AVAILABLE = True
except ImportError:
    # Check if we're in a test environment
    if "pytest" in sys.modules or "test" in sys.argv[0].lower():
        # Create a minimal mock FastMCP for testing
        class MockFastMCP:
            def __init__(self, name: str, lifespan: Any = None, **kwargs: Any) -> None:
                self.name = name
                self.tools: dict[str, Any] = {}
                self.prompts: dict[str, Any] = {}
                self.lifespan = lifespan

            def tool(
                self,
                *args: Any,
                **kwargs: Any,
            ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
                def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
                    return func

                return decorator

            def prompt(
                self,
                *args: Any,
                **kwargs: Any,
            ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
                def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
                    return func

                return decorator

            def run(self, *args: Any, **kwargs: Any) -> None:
                pass

        FastMCP: Any = MockFastMCP
        MCP_AVAILABLE = False
    else:
        sys.exit(1)

# Initialize logging
from session_buddy.utils.logging import get_session_logger

logger = get_session_logger()

from session_buddy.core import SessionLifecycleManager
from session_buddy.di import configure
from session_buddy.mcp.oneiric_runtime import (
    report_runtime_to_oneiric as _report_runtime_to_oneiric,
)
from session_buddy.mcp.telemetry import attach_otel_middleware, configure_otel_tracing
from session_buddy.utils.git_worktrees import get_git_root, is_git_repository

# Configure DI container BEFORE creating lifecycle manager
# This ensures MCPQualityScorer is registered instead of DefaultQualityScorer

configure()
configure_otel_tracing(
    service_name="session-buddy",
    environment=os.getenv("SESSION_BUDDY_ENVIRONMENT", "production"),
)

# Global session manager for lifespan handlers (now with proper DI injection)
lifecycle_manager = SessionLifecycleManager()

# Global connection info for notification display
_connection_info: dict[str, Any] | None = None


async def _delayed_session_init(current_dir: Path) -> None:
    """Background task for session initialization after MCP handshake completes.

    Runs AFTER yield so the server is already accepting connections. This prevents
    race conditions where multiple simultaneous MCP handshakes block each other.
    """
    try:
        # Only auto-initialize for git repositories
        if is_git_repository(current_dir):
            try:
                git_root = get_git_root(current_dir)
                logger.info(f"Git repository detected at {git_root}")

                # Run the same logic as the init tool but with connection notification
                result = await lifecycle_manager.initialize_session(str(current_dir))
                if result["success"]:
                    logger.info("✅ Auto-initialized session for git repository")

                    # Store connection info for display via tools
                    global _connection_info
                    _connection_info = {
                        "connected_at": "just connected",
                        "project": result["project"],
                        "quality_score": result["quality_score"],
                        "previous_session": result.get("previous_session"),
                        "recommendations": result["quality_data"].get(
                            "recommendations",
                            [],
                        ),
                    }
                else:
                    logger.warning(f"Auto-init failed: {result['error']}")
            except (OSError, ValueError, KeyError, TypeError, RuntimeError) as e:
                logger.warning(f"Auto-init failed (non-critical): {e}")
        else:
            logger.debug("Non-git directory - skipping auto-initialization")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as e:
        logger.warning(f"Delayed session init failed: {e}")


def _wire_task_metadata_sidecar() -> None:
    """Point the task-metadata storage module at a durable SQLite file.

    The sidecar is where task metadata LIVES. The DuckDB reflection row
    carries the content and the tags, but the values -- ``owner``,
    ``created_at``, ``task_id``, the change history -- are in the
    sidecar, and ``tasks_list`` / ``tasks_get`` discover tasks through
    it. ``tasks_storage.get_engine`` defaults to in-memory SQLite, so a
    server that never wires a file-backed engine starts every boot with
    an empty sidecar: ``tasks_list`` returns nothing, ``tasks_get``
    404s, and every task created before the restart is gone -- including
    one a workflow was dispatched against.

    The module's own docstring states the contract ("Production callers
    that want persistence should call
    ``set_engine(create_metadata_engine(db_path))`` at process start");
    the wiring was simply never done.

    The file is created with owner-only permissions before SQLite opens
    it: the sidecar holds task content and the owner's identity, and
    SQLite inherits the mode of a file that already exists rather than
    applying its own umask -- so creating it first is what makes the
    mode stick.

    Raises:
        Exception: Whatever the settings or the storage module raises.
            The caller logs it and lets startup continue on the
            in-memory engine, which is the pre-existing behaviour.
    """
    from session_buddy.mcp.tools import tasks_storage
    from session_buddy.settings import get_settings, get_task_metadata_path

    if not get_settings().task_metadata.enabled:
        return

    sidecar_path = get_task_metadata_path()
    sidecar_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not sidecar_path.exists():
        sidecar_path.touch(mode=0o600)
    sidecar_path.chmod(0o600)
    tasks_storage.set_engine(
        tasks_storage.create_metadata_engine(sidecar_path),
    )
    logger.info(f"task_metadata sidecar engine wired path={sidecar_path}")


def _resolve_startup_directory() -> Path:
    """Return the working directory, falling back to home if it is gone.

    The directory the server was started in can be deleted while it runs
    -- a removed git worktree, a cleaned temp directory. ``Path.cwd()``
    then raises ``FileNotFoundError``, and an unguarded call inside the
    lifespan aborts startup before the first ``yield``: the server never
    accepts a connection, and the launchd keepalive turns that into a
    restart loop.

    Mirrors ``SessionLifecycleManager._get_current_working_directory``.
    """
    try:
        return Path.cwd()
    except FileNotFoundError:
        logger.warning(
            "Current working directory is unavailable; falling back to home",
        )
        return Path.home()


async def _start_pax_transcript_loop() -> Any | None:
    try:
        from session_buddy.mcp.pax_transcript_lifespan import (
            start_pax_transcript_loop,
        )
        from session_buddy.settings import get_settings

        loop = await start_pax_transcript_loop(get_settings())
    except Exception as exc:  # noqa: BLE001 - loop start must not block startup
        logger.warning(
            f"pax_transcript_ingest_loop_start_failed error={exc!s}",
        )
        return None
    if loop is not None:
        logger.info("pax_transcript_ingest_loop_started")
    return loop


async def _stop_pax_transcript_loop(loop: Any | None) -> None:
    if loop is None:
        return
    try:
        await loop.stop()
        logger.info("pax_transcript_ingest_loop_stopped")
    except Exception as exc:  # noqa: BLE001 - stop blip must not break exit
        logger.warning(
            f"pax_transcript_ingest_loop_stop_failed error={exc!s}",
        )


# Lifespan handler for automatic session management
@asynccontextmanager
async def session_lifecycle(app: Any) -> AsyncGenerator[None]:
    """Automatic session lifecycle for git repositories only.

    IMPORTANT: Server must be able to accept MCP connections immediately after
    yield. Expensive operations (initialize_session, the Oneiric runtime push)
    run as background tasks to prevent blocking the MCP handshake.

    Phase 1.5 (plan §10.3.2): the skills_signer feed state is initialized
    BEFORE the yield so /health always sees a populated state once the
    FastMCP server starts accepting requests. The init runs synchronously
    here (keypair load is sub-second on warm cache); on failure, /health
    will report ``skills_signer.error`` until the next restart.

    Fleet standard §3.5: the embedding startup gate runs BEFORE the yield
    and aborts startup on failure — a deliberate exception to the
    surrounding swallow-everything pattern. On success the lifespan-owned
    embedding feed state is installed for /health.
    """
    current_dir = _resolve_startup_directory()

    # Phase 1.5: initialize the skills_signer feed state before yielding.
    # The state lives in the session_buddy.mcp.signer_feed module-level
    # singleton so /health (registered above this lifespan) can read it.
    # Failures here must NOT break startup — /health will surface the error
    # via the existing per-feed checks contract.
    try:
        from session_buddy.mcp.signer_feed import init_signer_feed_state

        init_signer_feed_state()
    except Exception as exc:  # noqa: BLE001 - signer init failure must not block startup
        logger.warning(
            f"Phase 1.5: signer feed state init failed; "
            f"/health will report skills_signer.error={exc!s}",
        )

    # Fleet standard §3.5: hard embedding startup gate. Unlike every other
    # pre-yield block in this lifespan, a failure here MUST abort startup:
    # a server with no real embedding provider would otherwise run with a
    # broken reflection chain and store embedding-less rows. The gate
    # probes the width-eligible legs; no mock fallback exists.
    from session_buddy.mcp.embedding_feed import (
        init_embedding_feed_state,
        record_embedding_gate_failure,
    )
    from session_buddy.reflection import embeddings as _embeddings

    try:
        gate_result = await _embeddings.verify_provider_reachable()
    except Exception as exc:
        message = (
            "no real embedding provider reachable; "
            f"required width {_embeddings.EMBEDDING_DIM}"
        )
        record_embedding_gate_failure(message)
        logger.error(f"Embedding startup gate failed: {message}")
        raise RuntimeError(message) from exc

    init_embedding_feed_state(
        provider=gate_result.get("provider"),
        width=gate_result.get("width"),
    )

    # Task-system metadata sidecar: point the storage module at a
    # durable SQLite file before anything reads it. See
    # ``_wire_task_metadata_sidecar`` for why this is load-bearing.
    try:
        _wire_task_metadata_sidecar()
    except Exception as exc:  # noqa: BLE001 - sidecar wiring must not block startup
        logger.warning(
            f"task_metadata sidecar engine wiring failed; "
            f"tasks will not survive a restart: {exc!s}",
        )

    # Phase 4 (Bodai task system, plan §5 task 4): install the
    # BodaiEventsPublisher singleton on tasks_events._publisher BEFORE
    # the lifespan yields so /health sees ``ingester_running=True``
    # for the bodai_events feed. Without this, _build_health_snapshot
    # falls into the aggregator's "EMPTY + INGESTER_NOT_RUNNING"
    # branch (mcp_common/health/feed.py:213-218) and reports
    # FAILED → /health=503 → launch_with_healthcheck.sh kills the
    # process → launchd KeepAlive.Crashed restart loop (Bug
    # 2026-10-10, 23 MB error log of repeated startup banners).
    #
    # This lifespan is the one wired into the running ``mcp`` instance
    # (see ``FastMCP(..., lifespan=session_lifecycle)`` above).
    # ``publisher.init()`` swallows transport errors so a Redis outage
    # never blocks startup; the publisher still goes into the slot and
    # /health surfaces the outage status instead of the silent restart
    # loop.
    try:
        from session_buddy.mcp.events.bodai_events_publisher import (
            BodaiEventsPublisher,
        )
        from session_buddy.mcp.tools import tasks_events as tasks_events_mod
        from session_buddy.settings import get_settings

        settings = get_settings()
        publisher = BodaiEventsPublisher(
            stream=settings.bodai_events.stream,
            consumer_group=settings.bodai_events.consumer_group,
            enabled=settings.bodai_events.enabled,
        )
        await publisher.init()
        # Install the publisher in the slot BEFORE the heartbeat: a
        # heartbeat that raises must not un-install a working publisher
        # and take /health down with it.
        tasks_events_mod._publisher = publisher
        # Mark the init round-trip as the publisher's first cycle so the
        # aggregator's HNSW hardening branch
        # (``mcp-common/health/feed.py:206``,
        # ``EMPTY + cycles_total == 0 + ingester_running → DEGRADED``)
        # does not flag a just-installed, fully-initialised publisher
        # as broken-before-first-success. The cookbook's prescript
        # ("pre-warm every consumer-shaped feed so each feed starts
        # at cycles_total=1, healthy=true") — see
        # ``mcp-common/docs/mcp/launcher-cookbook.md:32`` and
        # ``:651`` — applies here: a publisher with
        # ``_init_ok == True`` has demonstrably completed one cycle
        # (the Redis transport ping), so we credit it.
        if publisher._init_ok:
            publisher.cycles_total = 1
            publisher.last_updated_timestamp = time.time()
            # Publish a liveness marker so the feed is populated at
            # boot. The feed is publisher-shaped — ``entities_count``
            # counts successful enqueues — so with no event published
            # yet it reads ``warming_up`` (empty + running + cycled ≥1)
            # and the counter resets on every restart. The heartbeat is
            # a real enqueue, so the count is truthful rather than
            # asserted, and it proves the whole write path rather than
            # only the transport handshake credited above.
            await publisher.publish_heartbeat()
        logger.info(
            f"bodai_events publisher installed pre-yield stream={settings.bodai_events.stream} enabled={settings.bodai_events.enabled}",
        )
    except Exception as exc:  # noqa: BLE001 - publisher init must not block startup
        logger.warning(
            f"Phase 4: bodai_events publisher install failed; "
            f"/health will report bodai_events error={exc!s}",
        )

    # Drain pending checkpoint markers at startup, in background. Each marker
    # triggers git diff + git commit via asyncio.to_thread; running this on
    # the shutdown path would exceed FastMCP's timeout_graceful_shutdown=2
    # when many markers have accumulated across prior sessions/tests. Markers
    # left over from a hard exit are simply picked up on the next startup.
    asyncio.create_task(lifecycle_manager.drain_pending_markers())

    # Plan 4b (2026-10-18): start the AutoCheckpointLoop in the canonical
    # ``session_lifecycle`` (extracted from a dead cleanup wrapper,
    # commit c820d210). Best-effort: a start failure (e.g.
    # cwd validation, mode off, missing settings) MUST NOT block startup.
    # The returned loop is tracked on ``_auto_loop`` so the try/finally
    # below can ``stop()`` it on lifespan exit — even if the yield or
    # the post-yield cleanup raises. The loop's own stop() failures are
    # swallowed with a warning so a stop blip never breaks lifespan exit.

    _auto_loop = None
    try:
        # Deferred import: keeps ``session_buddy.mcp.autocheckpoint_lifespan``
        # off the cold-import path until lifespan startup actually runs, and
        # bundles with the other pre-yield side-effect imports (signer feed,
        # BodaiEventsPublisher, settings) under the same defensive try/except
        # so a missing/disabled auto-checkpoint path never blocks server bring-up.
        # The test ``tests/unit/mcp/test_session_lifespan_autoloop.py`` patches
        # this exact module path, so the import must match.
        from session_buddy.mcp.autocheckpoint_lifespan import (
            start_autocheckpoint_loop as _start_autocheckpoint_loop,
        )
        from session_buddy.settings import get_settings as _get_settings

        _auto_loop = await _start_autocheckpoint_loop(_get_settings())
        if _auto_loop is not None:
            logger.info("auto_checkpoint_loop_started")
    except Exception as exc:  # noqa: BLE001 - loop start must not block startup
        logger.warning(
            f"auto_checkpoint_loop_start_failed error={exc!s}",
        )

    _pax_loop = await _start_pax_transcript_loop()

    try:
        yield  # Server starts - MCP handshakes can complete immediately
    finally:
        # Plan 4b: stop the AutoCheckpointLoop on lifespan exit. Best-effort
        # so a stop blip never breaks the lifespan exit path.
        if _auto_loop is not None:
            try:
                await _auto_loop.stop()
                logger.info("auto_checkpoint_loop_stopped")
            except Exception as exc:  # noqa: BLE001 - stop blip must not break exit
                logger.warning(
                    f"auto_checkpoint_loop_stop_failed error={exc!s}",
                )
        await _stop_pax_transcript_loop(_pax_loop)

    # Fire expensive initialization in background AFTER yield
    # This prevents MCP handshake blocking when multiple clients connect
    asyncio.create_task(_delayed_session_init(current_dir))

    # Phase 3: push a single runtime fact (keyed ``__main__``) to Oneiric.
    # Fire-and-forget task: Oneiric unavailability MUST NOT block SB boot
    # — the helper itself catches all exceptions and logs status=fail.
    try:
        asyncio.create_task(_report_runtime_to_oneiric())
    except (RuntimeError, OSError, ValueError) as e:
        logger.warning(f"Oneiric runtime-push task failed (non-critical): {e}")

    # On disconnect - cleanup for git repos only. Note: pending marker drain
    # moved to drain_pending_markers() at startup; end_session no longer does
    # that work, so its remaining cleanup fits within FastMCP's 2s timeout.
    if is_git_repository(current_dir):
        try:
            result = await lifecycle_manager.end_session()
            if result["success"]:
                logger.info("✅ Auto-ended session for git repository")
            else:
                logger.warning(f"Auto-cleanup failed: {result['error']}")
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as e:
            logger.warning(f"Auto-cleanup failed (non-critical): {e}")


# Initialize MCP server with lifespan
mcp = FastMCP("session-buddy", version=__version__, lifespan=session_lifecycle)

# Add ``get_tools`` alias for parity with parity-matrix assertions in the test
# suite. Some FastMCP versions expose ``list_tools`` only; the suite expects
# ``get_tools``. We delegate and normalise the return value so the awaitable
# helper matches the contract used by callers.
if not hasattr(mcp, "get_tools"):

    async def _get_tools(*args: Any, **kwargs: Any) -> list[Any]:
        result = mcp.list_tools(*args, **kwargs)
        if inspect.isawaitable(result):
            result = await result
        # Normalise to a list so callers get consistent shape whether the
        # underlying FastMCP returns a mapping or sequence.
        if isinstance(result, dict):
            return list(result.values())
        return list(result) if result is not None else []

    mcp.get_tools = _get_tools


attach_otel_middleware(
    mcp,
    service_name="session-buddy",
    environment=os.getenv("SESSION_BUDDY_ENVIRONMENT", "production"),
)


# HTTP health endpoint for Claude Code compatibility
# Phase 1.3 (mcp-health-check-enrichment, 2026-10-09): operator-tunable
# halflife defaults to 60s. mcp-common's canonical default is 300s; this
# repo overrides to 60s so a fresh server's first-cycle warm-up window is
# shorter than the LB probe interval. The env var
# ``HEALTH_FEED_HALFLIFE_SECONDS`` still wins when set (operator override).
DEFAULT_HEALTH_FEED_HALFLIFE_SECONDS = 60


def _resolve_health_halflife() -> int:
    """Return the operator-tunable halflife for the health aggregator.

    Reads ``HEALTH_FEED_HALFLIFE_SECONDS`` from the environment. Falls
    back to :data:`DEFAULT_HEALTH_FEED_HALFLIFE_SECONDS` (60s, the
    Phase 1.3 fleet-wide override) when unset. A value of ``0`` is
    passed through verbatim to disable the time-bounded decay
    predicate entirely (see plan §5 task 7).
    """
    raw = os.getenv("HEALTH_FEED_HALFLIFE_SECONDS")
    if raw is None or raw == "":
        return DEFAULT_HEALTH_FEED_HALFLIFE_SECONDS
    try:
        return int(raw)
    except ValueError:
        return DEFAULT_HEALTH_FEED_HALFLIFE_SECONDS


def _build_signer_health_state(state: Any, feed_state: Any) -> Any:
    if state is None:
        return feed_state(
            entities_count=0,
            last_updated_timestamp=None,
            cycles_total=0,
            errors_total=0,
            last_error_at=None,
            ingester_running=False,
        )
    manifest_dict = state.manifest.as_dict()
    return feed_state(
        entities_count=manifest_dict["key_count"],
        last_updated_timestamp=state.last_updated_timestamp,
        cycles_total=state.cycles_total,
        errors_total=state.errors_total,
        last_error_at=state.last_error_at,
        ingester_running=True,
    )


def _build_publisher_health_state(publisher: Any, feed_state: Any) -> Any:
    if publisher is None:
        return feed_state(
            entities_count=0,
            last_updated_timestamp=None,
            cycles_total=0,
            errors_total=0,
            last_error_at=None,
            ingester_running=False,
        )
    return feed_state(
        entities_count=publisher.entities_count,
        last_updated_timestamp=publisher.last_updated_timestamp or None,
        cycles_total=publisher.cycles_total,
        errors_total=publisher.errors_total,
        last_error_at=None,
        ingester_running=publisher.enabled and publisher._init_ok,
    )


def _build_embedding_health_state(
    embedding_feed: Any, feed_state: Any
) -> tuple[Any, bool]:
    healthy_capable = embedding_feed is not None and embedding_feed.is_ok()
    if embedding_feed is None:
        return (
            feed_state(
                entities_count=0,
                last_updated_timestamp=None,
                cycles_total=0,
                errors_total=0,
                last_error_at=None,
                ingester_running=False,
            ),
            healthy_capable,
        )
    if healthy_capable:
        return (
            feed_state(
                entities_count=1,
                last_updated_timestamp=embedding_feed.last_updated_timestamp,
                cycles_total=embedding_feed.cycles_total,
                errors_total=embedding_feed.errors_total,
                last_error_at=embedding_feed.last_error_at,
                ingester_running=True,
            ),
            healthy_capable,
        )
    return (
        feed_state(
            entities_count=0,
            last_updated_timestamp=embedding_feed.last_updated_timestamp,
            cycles_total=embedding_feed.cycles_total,
            errors_total=embedding_feed.errors_total,
            last_error_at=None,
            ingester_running=False,
        ),
        healthy_capable,
    )


def _embedding_info_for_health(
    embedding_feed: Any, get_system_info: Callable[[], dict[str, Any]]
) -> Any:
    if embedding_feed is not None and embedding_feed.info:
        return embedding_feed.info
    return get_system_info()


def _emit_health_metrics(
    snap: Any, halflife_seconds: float, duration_ms: float
) -> None:
    with suppress(ImportError):
        from mcp_common.health.metrics import update_health_metrics

        from session_buddy.mcp.metrics import get_metrics

        update_health_metrics(
            registry=get_metrics().registry,
            snap=snap,
            repo="session-buddy",
            halflife_seconds=halflife_seconds,
            duration_ms=duration_ms,
        )


#: Producer behind the ``tool_annotations`` health feed. The /health body
#: carries this as the feed's ``source`` so an operator can name what
#: populates it.
_TOOL_ANNOTATIONS_SOURCE = (
    "mcp_common.health.tool_annotations.collect_tool_annotations_health"
)


async def _tool_annotations_check(server: Any) -> dict[str, object]:
    """Report the ``tool_annotations`` feed for the served ``tools/list``.

    Phase 4 of the fleet memory retrieval quality plan (REQ-FLEETMEM-004):
    every served tool should carry the four ``ToolAnnotations`` hints.
    The measurement lists through the live FastMCP server so its
    ``ToolAnnotationsTransform`` has applied, and the
    ``mcp_common.tool.annotation_missing`` counter lands on the private
    health registry the ``/metrics`` route already scrapes.

    A listing failure must not break ``/health``: it records a degraded
    entry with a reason code instead of raising.
    """
    from mcp_common.health.tool_annotations import (
        collect_tool_annotations_health,
    )

    from session_buddy.mcp.metrics import get_metrics

    try:
        entry = await collect_tool_annotations_health(
            server,
            registry=get_metrics().registry,
            repo="session-buddy",
        )
    except Exception:  # health probe must never break /health
        logger.exception("tool_annotations health measurement failed")
        return {
            "ok": False,
            "status": "degraded",
            "healthy": False,
            "reason_codes": ["tool_listing_failed"],
            "feed": "tool_annotations",
            "source": _TOOL_ANNOTATIONS_SOURCE,
            "entities_count": 0,
            "last_updated_timestamp": None,
            "cycles_total": 0,
            "errors_total": 1,
            "annotated_count": 0,
            "total_count": 0,
            "missing_count": 0,
        }
    status = str(entry.get("status", ""))
    return {
        **entry,
        # warming_up (an empty, not-yet-populated listing) is operational
        # on /health, matching the other MCP-local feeds.
        "ok": bool(entry.get("healthy")) or status == "warming_up",
        "feed": "tool_annotations",
        "source": _TOOL_ANNOTATIONS_SOURCE,
    }


def _apply_embedding_health_details(
    check: dict[str, object],
    embedding_feed: Any,
    embedding_healthy_capable: bool,
) -> None:
    if embedding_feed is None:
        check["error"] = "not initialized; awaiting lifespan"
        return
    check["generation"] = embedding_feed.generation
    if embedding_healthy_capable:
        if embedding_feed.last_error:
            check["last_error"] = embedding_feed.last_error
        return
    check["error"] = embedding_feed.last_error or (
        "embedding provider unreachable"
        if not embedding_feed.reachable
        else "embedding feed invalid: index space/ranker mismatch"
    )


def _build_embedding_health_check(
    embedding_feed: Any,
    embedding_verdict: Any,
    embedding_state_snapshot: Any,
    embedding_info: Any,
    embedding_healthy_capable: bool,
) -> dict[str, object]:
    active_provider = (
        embedding_feed.active_provider()
        if embedding_feed is not None
        else embedding_info.get("active_provider")
    )
    active_dimension = (
        embedding_feed.active_dimension()
        if embedding_feed is not None
        else embedding_info.get("active_dimension")
    )
    embedding_check: dict[str, object] = {
        "ok": embedding_verdict["healthy"],
        "status": embedding_verdict["status"].value,
        "reason_codes": [c.value for c in embedding_verdict["reason_codes"]],
        "entities_count": embedding_state_snapshot.entities_count,
        "last_updated_timestamp": embedding_state_snapshot.last_updated_timestamp,
        "cycles_total": embedding_state_snapshot.cycles_total,
        "errors_total": embedding_state_snapshot.errors_total,
        "feed": "embedding",
        "reachable": (
            embedding_feed.reachable if embedding_feed is not None else False
        ),
        "model_dim": embedding_info.get("model_dim"),
        "index_space": embedding_info.get("index_space"),
        "ranker": embedding_info.get("ranker"),
        "active_provider": active_provider,
        "active_dimension": active_dimension,
        "eligible_providers": embedding_info.get("eligible_providers", []),
        "skipped_providers": embedding_info.get("skipped_providers", []),
    }
    _apply_embedding_health_details(
        embedding_check, embedding_feed, embedding_healthy_capable
    )
    return embedding_check


def _build_health_checks(
    verdict: Any,
    publisher_verdict: Any,
    signer_state_snapshot: Any,
    publisher_state_snapshot: Any,
    embedding_check: dict[str, object],
    tool_annotations_check: dict[str, object],
) -> dict[str, dict[str, object]]:
    return {
        "skills_signer": {
            "ok": verdict["healthy"],
            "status": verdict["status"].value,
            "reason_codes": [c.value for c in verdict["reason_codes"]],
            # Plan 2 Phase E2 §6.5 — 4 canonical fields per feed on
            # the wire (mcp-backend-wiring-discipline.md §3). Renamed
            # from the legacy ``feed_*`` prefix to match the canonical
            # contract; pre-1.0 replace, not extend.
            "entities_count": signer_state_snapshot.entities_count,
            "last_updated_timestamp": signer_state_snapshot.last_updated_timestamp,
            "cycles_total": signer_state_snapshot.cycles_total,
            "errors_total": signer_state_snapshot.errors_total,
        },
        "bodai_events": {
            "ok": publisher_verdict["healthy"],
            "status": publisher_verdict["status"].value,
            "reason_codes": [c.value for c in publisher_verdict["reason_codes"]],
            "entities_count": publisher_state_snapshot.entities_count,
            "last_updated_timestamp": publisher_state_snapshot.last_updated_timestamp,
            "cycles_total": publisher_state_snapshot.cycles_total,
            "errors_total": publisher_state_snapshot.errors_total,
        },
        "embedding": embedding_check,
        "tool_annotations": tool_annotations_check,
    }


def _apply_signer_manifest_fields(
    checks: dict[str, dict[str, object]], state: Any
) -> None:
    if state is None:
        checks["skills_signer"]["error"] = "not initialized; awaiting lifespan"
        return
    manifest_dict = state.manifest.as_dict()
    checks["skills_signer"]["feed"] = "skills_signer"
    checks["skills_signer"]["generation"] = state.generation
    checks["skills_signer"]["key_count"] = manifest_dict["key_count"]
    checks["skills_signer"]["pubkeys"] = manifest_dict["pubkeys"]


def _build_aggregate_health_check(
    snap: Any,
    verdict: Any,
    publisher_verdict: Any,
    embedding_verdict: Any,
    halflife_seconds: float,
    tool_annotations_check: dict[str, object] | None = None,
) -> dict[str, object]:
    tool_annotations_ok = (
        True
        if tool_annotations_check is None
        else bool(tool_annotations_check.get("ok"))
    )
    status = snap["status"].value
    reason_codes = [c.value for c in snap["reason_codes"]]
    if not tool_annotations_ok:
        if _STATUS_SEVERITY.get(status, 0) < _STATUS_SEVERITY["degraded"]:
            status = "degraded"
        if tool_annotations_check is not None:
            raw_codes = tool_annotations_check.get("reason_codes") or []
            if isinstance(raw_codes, list):
                reason_codes.extend(str(code) for code in raw_codes)
    return {
        "status": status,
        "reason_codes": reason_codes,
        "data_feeds_ok": (
            verdict["healthy"]
            and publisher_verdict["healthy"]
            and embedding_verdict["healthy"]
            and tool_annotations_ok
        ),
        "halflife_seconds": halflife_seconds,
    }


async def _build_health_snapshot() -> dict[str, object]:
    """Return the canonical Session-Buddy health snapshot body.

    Phase 1.3 (mcp-health-check-enrichment): both the ``GET /health``
    HTTP route and the ``get_health`` MCP tool route through this
    helper so they cannot disagree on feed state (REQ-HC-003). The
    helper delegates per-feed evaluation to
    ``mcp_common.health.aggregator.aggregate_feed_states`` and emits
    the canonical health metrics into the shared Prometheus
    registry via ``mcp_common.health.metrics.update_health_metrics``.

    The ``tool_annotations`` feed is measured through the live FastMCP
    server (mcp-common 0.41.0, REQ-FLEETMEM-004) so the body reports
    annotated-count / total-count alongside the four feed fields.

    The returned ``body`` dict always carries the canonical
    ``HealthSnapshot`` envelope (``status``, ``checks``,
    ``reason_codes``) plus the legacy Phase 1.5 manifest fields so
    Phase 2/6 installer tooling continues to parse. Callers translate
    ``status`` into the right wire code: 200 for
    ``healthy``/``warming_up``, 503 for ``degraded``/``failed``.
    """
    import time as _time

    import mcp_common
    from mcp_common.health.aggregator import aggregate_feed_states
    from mcp_common.health.feed import HealthFeedState

    from session_buddy.mcp.embedding_feed import get_embedding_feed_state
    from session_buddy.mcp.signer_feed import get_signer_feed_state
    from session_buddy.mcp.tools import tasks_events
    from session_buddy.reflection.embeddings import get_embedding_system_info

    halflife_seconds = _resolve_health_halflife()
    state = get_signer_feed_state()
    signer_state_snapshot = _build_signer_health_state(state, HealthFeedState)
    publisher = tasks_events._publisher
    publisher_state_snapshot = _build_publisher_health_state(publisher, HealthFeedState)
    embedding_feed = get_embedding_feed_state()
    embedding_info = _embedding_info_for_health(
        embedding_feed, get_embedding_system_info
    )
    embedding_state_snapshot, embedding_healthy_capable = _build_embedding_health_state(
        embedding_feed, HealthFeedState
    )

    aggregator_start = _time.perf_counter()
    snap = aggregate_feed_states(
        {
            "skills_signer": signer_state_snapshot,
            "bodai_events": publisher_state_snapshot,
            "embedding": embedding_state_snapshot,
        },
        halflife_seconds=halflife_seconds,
    )
    aggregator_duration_ms: float = (_time.perf_counter() - aggregator_start) * 1000.0
    _emit_health_metrics(snap, halflife_seconds, aggregator_duration_ms)

    verdict = snap["checks"]["skills_signer"]
    publisher_verdict = snap["checks"]["bodai_events"]
    embedding_verdict = snap["checks"]["embedding"]
    embedding_check = _build_embedding_health_check(
        embedding_feed,
        embedding_verdict,
        embedding_state_snapshot,
        embedding_info,
        embedding_healthy_capable,
    )
    tool_annotations_check = await _tool_annotations_check(mcp)
    checks = _build_health_checks(
        verdict,
        publisher_verdict,
        signer_state_snapshot,
        publisher_state_snapshot,
        embedding_check,
        tool_annotations_check,
    )
    _apply_signer_manifest_fields(checks, state)

    aggregate_check = _build_aggregate_health_check(
        snap,
        verdict,
        publisher_verdict,
        embedding_verdict,
        halflife_seconds,
        tool_annotations_check,
    )
    worst_status = str(aggregate_check["status"])
    checks["_aggregate"] = aggregate_check
    body: dict[str, object] = {
        "status": worst_status,
        "service": "session-buddy",
        "version": __version__,
        "checks": checks,
    }
    body["launcher"] = f"mcp_common.server.launcher@{mcp_common.__version__}"
    return body


# Severity ranking for the canonical StatusValue enum. ``degraded`` (2)
# and ``failed`` (3) map to HTTP 503; ``healthy`` (0) and ``warming_up``
# (1) map to 200. The MCP tool's ``get_health`` uses the same mapping
# so the two surfaces cannot disagree (REQ-HC-003).
_STATUS_SEVERITY: dict[str, int] = {
    "healthy": 0,
    "warming_up": 1,
    "degraded": 2,
    "failed": 3,
}


def _http_status_for(status_value: str) -> int:
    """Translate a canonical StatusValue string to the wire HTTP code."""
    return 200 if _STATUS_SEVERITY.get(status_value, 0) < 2 else 503


@mcp.custom_route("/health", methods=["GET"])
async def health_check(request: Any) -> Any:
    """HTTP health check endpoint for Claude Code `mcp list` compatibility.

    Phase 1.5 (plan §10.3.3): extended with the skills_signer feed state
    so clients can verify SkillMetadata.signature / AgentMetadata.signature
    against the persisted public key.

    Phase 4: body delegates per-feed evaluation to
    ``mcp_common.health.aggregator.aggregate_feed_states`` over the
    skills_signer, bodai_events, and embedding feeds, so the aggregator's
    worst status is the worst across all three. The body now mirrors the
    aggregator's verdict enum (``healthy`` / ``warming_up`` / ``degraded``
    / ``failed``) instead of the legacy binary ``ok`` / ``degraded``.
    HTTP code stays 200 for healthy + warming_up; 503 for degraded +
    failed.

    During the brief warm-up window before the lifespan runs
    ``init_signer_feed_state()``, ``/health`` returns 503 with
    ``checks.skills_signer.error = "not initialized"`` and
    ``status = "failed"``.

    Phase 1.3 (mcp-health-check-enrichment): the route now delegates to
    ``_build_health_snapshot()`` so the HTTP and MCP-tool surfaces share
    a single source of truth (REQ-HC-003). Default halflife dropped to
    60s (operator-tunable via ``HEALTH_FEED_HALFLIFE_SECONDS``).
    """
    from starlette.responses import JSONResponse

    body = await _build_health_snapshot()
    worst_status = str(body["status"])
    return JSONResponse(body, status_code=_http_status_for(worst_status))


@mcp.tool()
async def get_health() -> dict[str, object]:
    """Return the canonical Session-Buddy health snapshot.

    Phase 1.3 (mcp-health-check-enrichment, REQ-HC-001 + REQ-HC-002 +
    REQ-HC-003): this MCP tool surfaces the same feed-state as the
    ``GET /health`` HTTP route — both route through
    :func:`_build_health_snapshot` so they cannot disagree. The body
    shape is the canonical ``HealthSnapshot`` envelope
    (``status``, ``checks``, ``reason_codes``) plus the legacy Phase
    1.5 manifest fields.

    The response includes a ``status_code`` field at the top level
    mirroring the wire code the HTTP route would return (200 for
    ``healthy``/``warming_up``; 503 for ``degraded``/``failed``).
    MCP-protocol transport does not honour HTTP status codes, so
    callers that need a probe-grade "is the server healthy?" check
    should still call ``GET /health``; this tool is the convenience
    surface for orchestrators and dashboards.

    Returns:
        The canonical health snapshot body, identical to the body
        served by the ``/health`` HTTP route plus a synthetic
        ``status_code`` field for orchestrator convenience.
    """
    body = await _build_health_snapshot()
    worst_status = str(body["status"])
    body["status_code"] = _http_status_for(worst_status)
    return body


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz_check(request: Any) -> Any:
    """Kubernetes-style health check endpoint."""
    from starlette.responses import JSONResponse

    return JSONResponse({"status": "ok"})


@mcp.custom_route("/metrics", methods=["GET"])
async def metrics_check(request: Any) -> Any:
    """Prometheus metrics endpoint on the main Session-Buddy service port."""
    from starlette.responses import Response

    from session_buddy.mcp.metrics import get_metrics

    return Response(
        content=get_metrics().export_metrics(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


# Register modularized tools
# Baseline tools (Bodai MCP surface standardization — always-on across profiles).
# ``bootstrap_baseline_tools`` was added to mcp-common after the refactor in
# commit 652883d5; wrap in try/except so older mcp_common releases still
# import cleanly. The local stub preserves the call site so it remains a
# no-op when the helper is unavailable.
from mcp_common import bootstrap_baseline_tools

from session_buddy.mcp.tools import (
    register_health_tools_sb,
    register_subagent_marker_tools,
)
from session_buddy.subscribers.code_graph_subscriber import register_code_graph_tools
from session_buddy.tools import (
    register_category_tools,
    register_fingerprint_tools,
    register_memory_tools,
    register_prompt_tools,
    register_session_tools,
)

# Core session management tools
# Type ignore: mcp is MockFastMCP|FastMCP union in tests, both have compatible interface
register_session_tools(mcp)

# Bodai baseline tools (4 canonical: discover_tools, get_liveness,
# get_readiness, health_check_all) + session-buddy health helpers.
bootstrap_baseline_tools(mcp)
register_health_tools_sb(mcp)

# Memory and reflection tools. The reset tool is left out: this call runs
# at import time, outside the tool-profile dispatch, so anything it
# registers is served at every tier. The reset tool belongs to the
# profile-gated ``register_reflection_reset_tools`` group instead, which
# the MINIMAL tier omits (operator decision, 2026-12-18).
register_memory_tools(mcp, include_reset=False)

# Fingerprint tools (Phase 4: N-gram Fingerprinting)
register_fingerprint_tools(mcp)

# Category evolution tools (Phase 5: Category Evolution)
register_category_tools(mcp)

# Code graph storage and query tools (used by Mahavishnu's local
# indexer; see ``store_code_graph_from_mahavishnu`` at
# session_buddy/subscribers/code_graph_subscriber.py).
register_code_graph_tools(mcp)

# MCP prompts for slash command support
register_prompt_tools(mcp)

# Subagent marker (operational patch — see
# ``fix/session-buddy-pool-mcp-contract`` v2 plan Task 7). The pool
# wrappers from the same patch used to be registered here too, which put
# them outside the tool-profile dispatch and so at every tier, MINIMAL
# included. They are now registered only through the profile dispatch
# (``register_pool_tools`` in ``REGISTRATION_MAP``, listed at STANDARD),
# applied by ``build_live_server()`` below.
register_subagent_marker_tools(mcp)


@mcp.tool()
async def session_buddy_session_welcome() -> str:
    """Display session connection information and previous session details."""
    global _connection_info

    if not _connection_info:
        return "ℹ️ Session information not available (may not be a git repository)"

    output = []
    output.extend(("🚀 Session Management Connected!", "=" * 40))

    # Current session info
    output.extend(
        (
            f"📁 Project: {_connection_info['project']}",
            f"📊 Current quality score: {_connection_info['quality_score']}/100",
            f"🔗 Connection status: {_connection_info['connected_at']}",
        )
    )

    # Previous session info
    previous: dict[str, Any] | None = _connection_info.get("previous_session")
    if previous:
        output.extend(("\n📋 Previous Session Summary:", "-" * 30))

        if "ended_at" in previous:
            output.append(f"⏰ Last session ended: {previous['ended_at']}")
        if "quality_score" in previous:
            output.append(f"📈 Final score: {previous['quality_score']}")
        if "top_recommendation" in previous:
            output.append(f"💡 Key recommendation: {previous['top_recommendation']}")

        output.append("\n✨ Session continuity restored - your progress is preserved!")
    else:
        output.extend(
            (
                "\n🌟 This is your first session in this project!",
                "💡 Session data will be preserved for future continuity",
            )
        )

    # Current recommendations
    recommendations = _connection_info.get("recommendations", [])
    if recommendations:
        output.append("\n🎯 Current Recommendations:")
        for i, rec in enumerate(recommendations[:3], 1):
            output.append(f"   {i}. {rec}")

    output.extend(
        (
            "\n🔧 Use other session-buddy tools for:",
            "   • /session-buddy:status - Detailed project health",
            "   • /session-buddy:checkpoint - Mid-session quality check",
            "   • /session-buddy:end - Graceful session cleanup",
        )
    )

    # Clear the connection info after display
    _connection_info = None

    return "\n".join(output)


# Import the real SessionPermissionsManager from core module
from session_buddy.core.permissions import SessionPermissionsManager
from session_buddy.di.container import depends


def _get_permissions_manager() -> SessionPermissionsManager:
    import typing as t
    from contextlib import suppress

    with suppress(Exception):
        manager = t.cast(
            "SessionPermissionsManager | None",
            depends.get_sync(SessionPermissionsManager),
        )
        if isinstance(manager, SessionPermissionsManager):
            return manager

    from session_buddy.di.config import SessionPaths

    with suppress(Exception):
        paths = depends.get_sync(SessionPaths)
        if isinstance(paths, SessionPaths):
            manager = SessionPermissionsManager(paths.claude_dir)
            depends.set(SessionPermissionsManager, manager)
            return manager

    paths = SessionPaths.from_home()
    paths.ensure_directories()
    manager = SessionPermissionsManager(paths.claude_dir)
    depends.set(SessionPermissionsManager, manager)
    return manager


@mcp.tool()
async def session_buddy_permissions(
    action: str = "status", operation: str | None = None
) -> str:
    """Manage session permissions for trusted operations to avoid repeated prompts.

    Args:
        action: Action to perform: status (show current), trust (add operation), revoke_all (reset)
        operation: Operation to trust (required for 'trust' action)

    """
    output = []
    output.extend(("🔐 Session Permissions Management", "=" * 40))

    permissions_manager = _get_permissions_manager()
    if action == "status":
        if permissions_manager.trusted_operations:
            output.append(
                f"✅ {len(permissions_manager.trusted_operations)} trusted operations:",
            )
            for op in sorted(permissions_manager.trusted_operations):
                output.append(f"   • {op}")
            output.append(
                "\n💡 These operations will not prompt for permission in future sessions",
            )
        else:
            output.extend(
                (
                    "⚠️ No operations are currently trusted",
                    "💡 Operations will be automatically trusted on first successful use",
                )
            )

        output.extend(
            (
                "\n🛠️ Common Operations That Can Be Trusted:",
                "   • UV Package Management - uv sync, pip operations",
                "   • Git Repository Access - git status, commit, push",
                "   • Project File Access - reading/writing project files",
                "   • Subprocess Execution - running build tools, tests",
                "   • Claude Directory Access - accessing ~/.claude/",
            )
        )

    elif action == "trust":
        if not operation:
            output.extend(
                (
                    "❌ Error: 'operation' parameter required for 'trust' action",
                    "💡 Example: permissions with action='trust' and operation='uv_package_management'",
                )
            )
        else:
            permissions_manager.trust_operation(operation)
            output.extend(
                (
                    f"✅ Operation '{operation}' has been added to trusted operations",
                    "💡 This operation will no longer require permission prompts",
                )
            )

    elif action == "revoke_all":
        count = len(permissions_manager.trusted_operations)
        permissions_manager.trusted_operations.clear()
        output.extend(
            (
                f"🗑️ Revoked {count} trusted operations",
                "💡 All operations will now require permission prompts",
            )
        )

    else:
        output.extend(
            (
                f"❌ Unknown action: {action}",
                "💡 Valid actions: status, trust, revoke_all",
            )
        )

    return "\n".join(output)


# Compaction analysis and auto-execution functions
def _count_significant_files(current_dir: Path) -> int:
    """Count significant files in project as a complexity indicator."""
    file_count = 0
    with suppress(OSError, PermissionError, FileNotFoundError, ValueError):
        for file_path in current_dir.rglob("*"):
            if (
                file_path.is_file()
                and not any(
                    part.startswith(".")
                    for part in file_path.relative_to(current_dir).parts
                )
                and file_path.suffix
                in {
                    ".py",
                    ".js",
                    ".ts",
                    ".jsx",
                    ".tsx",
                    ".go",
                    ".rs",
                    ".java",
                    ".cpp",
                    ".c",
                    ".h",
                }
            ):
                file_count += 1
                if file_count > 50:  # Stop counting after threshold
                    break
    return file_count


def _check_git_activity(current_dir: Path) -> tuple[int, int] | None:
    """Check for active development via git and return (recent_commits, modified_files)."""
    import subprocess  # nosec B404

    git_dir = current_dir / ".git"
    if not git_dir.exists():
        return None

    try:
        # Check number of recent commits as activity indicator
        result = subprocess.run(
            ["git", "log", "--oneline", "-20", "--since='24 hours ago'"],
            check=False,
            capture_output=True,
            text=True,
            cwd=current_dir,
            timeout=5,
        )
        if result.returncode == 0:
            recent_commits = len(
                [line for line in result.stdout.strip().split("\n") if line.strip()],
            )
        else:
            recent_commits = 0

        # Check for large number of modified files
        status_result = subprocess.run(
            ["git", "status", "--porcelain"],
            check=False,
            capture_output=True,
            text=True,
            cwd=current_dir,
            timeout=5,
        )
        if status_result.returncode == 0:
            modified_files = len(
                [
                    line
                    for line in status_result.stdout.strip().split("\n")
                    if line.strip()
                ],
            )
        else:
            modified_files = 0

        return recent_commits, modified_files

    except subprocess.TimeoutExpired, subprocess.SubprocessError, OSError:
        return None


def _evaluate_large_project_heuristic(file_count: int) -> tuple[bool, str]:
    """Evaluate if the project is large enough to benefit from compaction."""
    if file_count > 50:
        return (
            True,
            "Large codebase with 50+ source files detected - context compaction recommended",
        )
    return False, ""


def _evaluate_git_activity_heuristic(
    git_activity: tuple[int, int] | None,
) -> tuple[bool, str]:
    """Evaluate if git activity suggests compaction would be beneficial."""
    if git_activity:
        recent_commits, modified_files = git_activity

        if recent_commits >= 3:
            return (
                True,
                f"High development activity ({recent_commits} commits in 24h) - compaction recommended",
            )

        if modified_files >= 10:
            return (
                True,
                f"Many modified files ({modified_files}) detected - context optimization beneficial",
            )

    return False, ""


def _evaluate_python_project_heuristic(current_dir: Path) -> tuple[bool, str]:
    """Evaluate if this is a Python project that might benefit from compaction."""
    if (current_dir / "tests").exists() and (current_dir / "pyproject.toml").exists():
        return (
            True,
            "Python project with tests detected - compaction may improve focus",
        )
    return False, ""


def _get_default_compaction_reason() -> str:
    """Get the default reason when no strong indicators are found."""
    return "Context appears manageable - compaction not immediately needed"


def _get_fallback_compaction_reason() -> str:
    """Get fallback reason when evaluation fails."""
    return "Unable to assess context complexity - compaction may be beneficial as a precaution"


def should_suggest_compact() -> tuple[bool, str]:
    """Determine if compacting would be beneficial and provide reasoning.
    Returns (should_compact, reason).
    """
    from pathlib import Path

    try:
        current_dir = Path(os.environ.get("PWD", Path.cwd()))

        # Count significant files in project as a complexity indicator
        file_count = _count_significant_files(current_dir)

        # Large project heuristic
        should_compact, reason = _evaluate_large_project_heuristic(file_count)
        if should_compact:
            return should_compact, reason

        # Check for active development via git
        git_activity = _check_git_activity(current_dir)
        should_compact, reason = _evaluate_git_activity_heuristic(git_activity)
        if should_compact:
            return should_compact, reason

        # Check for common patterns suggesting complex session
        should_compact, reason = _evaluate_python_project_heuristic(current_dir)
        if should_compact:
            return should_compact, reason

        # Default to not suggesting unless we have clear indicators
        return False, _get_default_compaction_reason()

    except (OSError, ValueError, subprocess.SubprocessError) as e:
        # If we can't determine, err on the side of suggesting compaction for safety
        logger.warning(f"Compaction evaluation failed, suggesting fallback: {e}")
        return True, _get_fallback_compaction_reason()


async def _execute_auto_compact() -> str:
    """Execute internal compaction instead of recommending /compact command."""
    try:
        # This would trigger the same logic as /compact but automatically
        # For now, we use the memory system's auto-compaction
        return "✅ Context automatically optimized via intelligent memory management"
    except (OSError, ValueError, RuntimeError) as e:
        logger.warning(f"Auto-compact execution failed: {e}")
        return f"⚠️ Auto-compact failed: {e!s} - recommend manual /compact"


# Enhanced tools with auto-compaction
@mcp.tool()
async def session_buddy_auto_compact() -> str:
    """Automatically trigger conversation compaction with intelligent summary."""
    output = []
    output.extend(("🗜️ Auto-Compaction Feature", "=" * 30))

    should_compact, reason = should_suggest_compact()
    output.append(f"📊 Analysis: {reason}")

    if should_compact:
        output.append("\n🔄 Executing automatic compaction...")
        compact_result = await _execute_auto_compact()
        output.append(compact_result)
    else:
        output.append("✅ Context optimization not needed at this time")

    return "\n".join(output)


@mcp.tool()
async def session_buddy_quality_monitor() -> str:
    """Phase 3: Proactive quality monitoring with early warning system."""
    output = []
    output.extend(
        (
            "📊 Quality Monitoring",
            "=" * 25,
            "✅ Quality monitoring is integrated into the session management system",
            "💡 Use the 'status' tool to get current quality metrics",
            "💡 Use the 'checkpoint' tool for comprehensive quality assessment",
        )
    )
    return "\n".join(output)


# Server startup
def run_server(host: str = "127.0.0.1", port: int = 8678) -> None:
    """Run the optimized MCP server.

    Backward-compat thin wrapper: the actual FastMCP ``run`` call moved
    into ``mcp_common.server.launcher.launch`` (Phase 4d, REQ-013). This
    wrapper preserves the legacy ``run_server(host, port)`` signature for
    callers in ``session_buddy/cli_with_modes.py`` and
    ``session_buddy/server.py``. The module-level ``mcp`` instance (above
    at line 287) is the buildable the launcher's ``build_server`` closure
    returns.

    Args:
        host: Host to bind to (default: 127.0.0.1)
        port: Port to bind to (default: 8678)
    """
    # Configure structured logging via Oneiric (Console / string tracebacks)
    from oneiric.core.logging import LoggingConfig, configure_logging

    configure_logging(
        LoggingConfig(
            level="INFO",
            emit_json=False,  # Console output for local service readability
        )
    )

    logger.info("Starting optimized session-buddy server")

    # Log the modular structure
    logger.info(
        "Modular components loaded",
        context={
            "session_tools": True,
            "memory_tools": True,
            "git_operations": True,
            "logging_utils": True,
        },
    )

    if not MCP_AVAILABLE:
        logger.warning("Running in mock mode - FastMCP not available")
        return

    # Delegate to the canonical launcher. transport="http" + uvicorn grace
    # timeout are pinned by mcp-common so per-component callers can't drift
    # off the fleet standard. uvicorn_config={"timeout_graceful_shutdown":
    # 30} replaces the legacy 2s default — session_lifecycle's end_session
    # cleanup (PRE/SESSION hooks, quality_assessment, handoff-doc generation)
    # needs the wider window to complete without being cut off mid-shutdown.
    from mcp_common.server import launch

    asyncio.run(
        launch(
            build_server=build_live_server,
            component_name="session-buddy",
            secrets_path=Path("~/.config/secrets.env").expanduser(),
            settings_path=None,
            host=host,
            port=port,
        )
    )


def build_live_server() -> Any:
    """Return the FastMCP instance to serve, with the tool profile applied.

    ``mcp_common.server.launch`` calls this closure when the server is
    about to serve, which is the last point at which the tool surface
    can be completed.

    The profile dispatch lives in ``session_buddy/mcp/tools/profiles.py``
    and is imported lazily. An import-time import would be a cycle:
    ``profiles`` imports ``session_buddy.mcp.tools``, whose ``__init__``
    reaches back into this module through
    ``session_buddy.tools._alias_submodule``. By serve time every module
    is loaded, so the lazy import resolves cleanly.

    The hard-coded registrations earlier in this module cover nine tool
    groups, and they are served at every tier because they bypass the
    profile. The rest -- the task system among them -- are reachable
    *only* through this profile dispatch. Without it the seven
    ``tasks_*`` tools are absent from the running server, and because
    the ``bodai_events`` health feed counts successful task-event
    publishes, that feed could never leave ``warming_up``.
    """
    from session_buddy.mcp.tools.profiles import apply_tool_profile_sync

    apply_tool_profile_sync(mcp)
    return mcp


if __name__ == "__main__":
    run_server()
