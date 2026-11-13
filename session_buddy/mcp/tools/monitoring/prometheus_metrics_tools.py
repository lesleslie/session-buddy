"""Prometheus metrics tools for Session-Buddy MCP server.

This module provides MCP tools for exposing Prometheus metrics for
session tracking and system monitoring.

Tools:
    - get_prometheus_metrics: Export metrics in Prometheus text format
    - list_session_metrics: List available session metrics with descriptions
    - get_metrics_summary: Get summary statistics of session metrics

Example:
    >>> from session_buddy.mcp.tools.monitoring.prometheus_metrics_tools import register_prometheus_metrics_tools
    >>> import fastmcp
    >>>
    >>> mcp = fastmcp.FastMCP("Session-Buddy")
    >>> register_prometheus_metrics_tools(mcp)
"""

from __future__ import annotations

import logging
from typing import Any

# Import FastMCP with type checking ignore
try:
    from mcp_common.fastmcp import FastMCP as _RealFastMCP

    FastMCP: Any = _RealFastMCP
except ImportError:
    FastMCP: Any = Any

# Import metrics module with graceful degradation
try:
    from prometheus_client import CONTENT_TYPE_LATEST as _CONTENT_TYPE_LATEST

    CONTENT_TYPE_LATEST: Any = _CONTENT_TYPE_LATEST
except ImportError:
    CONTENT_TYPE_LATEST: Any = "text/plain; version=0.0.4; charset=utf-8"

try:
    from session_buddy.mcp.metrics import get_metrics

    METRICS_AVAILABLE = True
except ImportError:
    METRICS_AVAILABLE = False


def get_prometheus_tools_logger() -> logging.Logger:
    """Get the Prometheus tools logger instance.

    This function is used in tests for mocking purposes.
    """
    return logging.getLogger(__name__)


def _collect_session_start_total(metrics: Any, summary: dict[str, Any]) -> None:
    for metric in metrics.session_start_total.collect():
        for sample in metric.samples:
            if sample.name.endswith("_total"):
                summary["total_sessions_started"] += int(sample.value)


def _collect_session_end_total(metrics: Any, summary: dict[str, Any]) -> None:
    for metric in metrics.session_end_total.collect():
        for sample in metric.samples:
            if sample.name.endswith("_total"):
                summary["total_sessions_ended"] += int(sample.value)
            # Extract status from labels
            labels = sample.labels or {}
            if labels.get("status") == "error":
                pass  # Already counted in total


def _collect_active_sessions(metrics: Any, summary: dict[str, Any]) -> None:
    for metric in metrics.active_sessions.collect():
        for sample in metric.samples:
            labels = sample.labels or {}
            component = labels.get("component_name", "unknown")
            summary["active_sessions"][component] = int(sample.value)


def _collect_session_quality_score(metrics: Any, summary: dict[str, Any]) -> None:
    for metric in metrics.session_quality_score.collect():
        for sample in metric.samples:
            labels = sample.labels or {}
            component = labels.get("component_name", "unknown")
            summary["quality_scores"][component] = float(sample.value)


def _collect_mcp_event_emit_success_total(
    metrics: Any, summary: dict[str, Any]
) -> None:
    for metric in metrics.mcp_event_emit_success_total.collect():
        for sample in metric.samples:
            if sample.name.endswith("_total"):
                summary["mcp_events_success"] += int(sample.value)


def _collect_mcp_event_emit_failure_total(
    metrics: Any, summary: dict[str, Any]
) -> None:
    for metric in metrics.mcp_event_emit_failure_total.collect():
        for sample in metric.samples:
            if sample.name.endswith("_total"):
                summary["mcp_events_failure"] += int(sample.value)


def register_prometheus_metrics_tools(mcp: FastMCP) -> None:
    """Register Prometheus metrics tools with the MCP server.

    Args:
        mcp: FastMCP instance to register tools with

    Example:
        >>> from fastmcp import FastMCP
        >>> mcp = FastMCP("Session-Buddy")
        >>> register_prometheus_metrics_tools(mcp)
    """
    logger = get_prometheus_tools_logger()

    if not METRICS_AVAILABLE:
        logger.warning("Prometheus metrics not available, skipping tool registration")

        @mcp.tool()
        async def session_buddy_get_prometheus_metrics() -> str:
            """Get Prometheus metrics (not available).

            Returns error message indicating metrics are not available.
            """
            return "Error: Prometheus metrics module not available. Install prometheus_client to enable metrics."
    else:

        @mcp.tool()
        async def session_buddy_get_prometheus_metrics() -> str:
            """Export all Session-Buddy metrics in Prometheus text format.

            The output combines the session-tracking metrics
            (managed by the ``SessionMetrics`` singleton on its
            own private registry) and the Conscious Agent counters
            (managed by ``session_buddy.metrics`` on the global
            Prometheus registry). Akosha's fitness analyzer
            scrapes this endpoint to observe the Conscious
            Agent's pruning + distillation activity (Phase 1.5
            Item 6).
            """
            try:
                from prometheus_client import REGISTRY, generate_latest

                metrics = get_metrics()
                session_data = metrics.export_metrics()
                # Conscious Agent counters live on the global
                # REGISTRY (see ``session_buddy.metrics``).
                conscious_data = generate_latest(REGISTRY)
                return session_data.decode("utf-8") + conscious_data.decode("utf-8")

            except Exception:
                logger.exception("Failed to export Prometheus metrics")
                return "# Error exporting metrics: see server logs"

    @mcp.tool()
    async def session_buddy_list_session_metrics() -> dict[str, Any]:
        """List all available session metrics with descriptions."""
        return {
            "session_lifecycle_metrics": {
                "session_start_total": {
                    "type": "Counter",
                    "description": "Total number of session start events tracked",
                    "labels": ["component_name", "shell_type"],
                },
                "session_end_total": {
                    "type": "Counter",
                    "description": "Total number of session end events tracked",
                    "labels": ["component_name", "status"],
                },
                "session_duration_seconds": {
                    "type": "Histogram",
                    "description": "Session duration in seconds",
                    "labels": ["component_name"],
                    "buckets": [
                        60,
                        300,
                        900,
                        1800,
                        3600,
                        7200,
                        14400,
                        28800,
                    ],
                },
            },
            "mcp_event_metrics": {
                "mcp_event_emit_success_total": {
                    "type": "Counter",
                    "description": "Total number of successful MCP event emissions",
                    "labels": ["component_name", "event_type"],
                },
                "mcp_event_emit_failure_total": {
                    "type": "Counter",
                    "description": "Total number of failed MCP event emissions",
                    "labels": ["component_name", "event_type", "error_type"],
                },
                "mcp_event_emit_duration_seconds": {
                    "type": "Histogram",
                    "description": "MCP event emission duration in seconds",
                    "labels": ["component_name", "event_type"],
                    "buckets": [
                        0.001,
                        0.005,
                        0.01,
                        0.025,
                        0.05,
                        0.1,
                        0.25,
                        0.5,
                        1.0,
                        2.5,
                        5.0,
                        10.0,
                    ],
                },
            },
            "system_health_metrics": {
                "active_sessions": {
                    "type": "Gauge",
                    "description": "Number of currently active sessions",
                    "labels": ["component_name"],
                },
                "session_quality_score": {
                    "type": "Gauge",
                    "description": "Session quality score (0-100)",
                    "labels": ["component_name"],
                },
            },
        }

    @mcp.tool()
    async def session_buddy_get_metrics_summary() -> dict[str, Any]:
        """Get summary statistics of session metrics."""
        try:
            metrics = get_metrics()

            # Extract metrics values
            summary = {
                "total_sessions_started": 0,
                "total_sessions_ended": 0,
                "active_sessions": {},
                "quality_scores": {},
                "mcp_events_success": 0,
                "mcp_events_failure": 0,
            }

            # Get session start totals
            _collect_session_start_total(metrics, summary)

            # Get session end totals
            _collect_session_end_total(metrics, summary)

            # Get active sessions
            _collect_active_sessions(metrics, summary)

            # Get quality scores
            _collect_session_quality_score(metrics, summary)

            # Get MCP event totals
            _collect_mcp_event_emit_success_total(metrics, summary)

            _collect_mcp_event_emit_failure_total(metrics, summary)

            return summary

        except Exception as e:
            logger.exception("Failed to get metrics summary")
            return {
                "error": str(e),
                "total_sessions_started": 0,
                "total_sessions_ended": 0,
                "active_sessions": {},
                "quality_scores": {},
                "mcp_events_success": 0,
                "mcp_events_failure": 0,
            }

    logger.info("Prometheus metrics tools registered successfully")


__all__ = ["register_prometheus_metrics_tools"]
