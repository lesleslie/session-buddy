"""Memory health metrics for reflection and error monitoring.

This module provides comprehensive health analysis for the session memory system:
- Stale reflection detection and cleanup recommendations
- Error hot-spot identification from causal chain data
- Reflection database statistics and maintenance insights
- Memory optimization recommendations

Architecture:
    MemoryHealthAnalyzer → HealthMetrics → MemoryHealthStore
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import duckdb

from session_buddy.reflection.storage import REFLECTIONS_TABLE

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReflectionHealthMetrics:
    """Health metrics for the reflection database.

    Attributes:
        total_reflections: Total number of stored reflections
        stale_reflections: Number of reflections older than threshold
        stale_threshold_days: Days before reflection is considered stale
        avg_reflection_age_days: Average age of all reflections
        tags_distribution: Count of reflections per tag
        storage_size_bytes: Estimated database storage size
        last_reflection_timestamp: Most recent reflection timestamp
        first_reflection_timestamp: Oldest reflection timestamp
    """

    total_reflections: int
    stale_reflections: int
    stale_threshold_days: int
    avg_reflection_age_days: float
    tags_distribution: dict[str, int]
    storage_size_bytes: int
    last_reflection_timestamp: datetime | None
    first_reflection_timestamp: datetime | None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "total_reflections": self.total_reflections,
            "stale_reflections": self.stale_reflections,
            "stale_threshold_days": self.stale_threshold_days,
            "avg_reflection_age_days": self.avg_reflection_age_days,
            "tags_distribution": self.tags_distribution,
            "storage_size_mb": round(self.storage_size_bytes / 1024 / 1024, 2),
            "last_reflection_timestamp": (
                self.last_reflection_timestamp.isoformat()
                if self.last_reflection_timestamp
                else None
            ),
            "first_reflection_timestamp": (
                self.first_reflection_timestamp.isoformat()
                if self.first_reflection_timestamp
                else None
            ),
        }


@dataclass(frozen=True)
class ErrorHotSpotMetrics:
    """Metrics for error patterns and hot-spots.

    Attributes:
        total_errors: Total unique errors tracked
        most_common_error_types: Error types with frequency
        avg_resolution_time_minutes: Average time to fix errors
        fastest_resolution_minutes: Quickest fix time
        slowest_resolution_minutes: Longest fix time
        unresolved_errors: Number of errors without successful fix
        recent_error_rate: Errors per day in last 30 days
    """

    total_errors: int
    most_common_error_types: list[tuple[str, int]]
    avg_resolution_time_minutes: float
    fastest_resolution_minutes: float | None
    slowest_resolution_minutes: float | None
    unresolved_errors: int
    recent_error_rate: float  # errors per day

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "total_errors": self.total_errors,
            "most_common_error_types": [
                {"error_type": error_type, "count": count}
                for error_type, count in self.most_common_error_types
            ],
            "avg_resolution_time_minutes": round(self.avg_resolution_time_minutes, 2),
            "fastest_resolution_minutes": round(self.fastest_resolution_minutes, 2)
            if self.fastest_resolution_minutes
            else None,
            "slowest_resolution_minutes": round(self.slowest_resolution_minutes, 2)
            if self.slowest_resolution_minutes
            else None,
            "unresolved_errors": self.unresolved_errors,
            "recent_error_rate": round(self.recent_error_rate, 2),
        }


class MemoryHealthAnalyzer:
    """Analyze memory health and error patterns.

    Provides comprehensive health analysis for:
        - Reflection database maintenance
        - Error pattern detection
        - Storage optimization recommendations

    Usage:
        >>> analyzer = MemoryHealthAnalyzer()
        >>> await analyzer.initialize()
        >>> reflection_health = await analyzer.get_reflection_health()
        >>> error_hotspots = await analyzer.get_error_hotspots()
    """

    def __init__(
        self,
        db_path: str | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize memory health analyzer.

        Args:
            db_path: Path to the DuckDB file holding the reflections. When
                None, the analyzer reads the **live** store -- the
                connection the registered reflection adapter holds -- so
                the metrics are the store's. A directory is still
                accepted and read as ``<dir>/reflections.db``, which is
                how the older call sites passed it.
            logger: Optional logger instance
        """
        import os

        if db_path is None:
            # Lazy import to avoid circular dependency with session_buddy.settings
            from session_buddy.settings import get_database_path

            db_path = str(get_database_path())
            # The live store is one DuckDB file, not a directory beside
            # it. A caller that passes a path passes a directory, which
            # is read as ``<dir>/reflections.db`` -- the older
            # convention, kept so those call sites still work.
            self._own_file: str | None = db_path
        else:
            self._own_file = None
        self.db_path = os.path.expanduser(db_path)
        self.logger = logger or logging.getLogger(__name__)
        self._conn: Any = None

    def _get_conn(self) -> Any:
        """The live store's connection, or one of our own.

        The live path is the registered reflection adapter: it holds the
        DuckDB connection to the store the fleet actually writes to, and
        the analyzer reads through it. Opening a second connection to
        the same file would fail -- DuckDB holds a process-wide lock --
        and opening the file the analyzer used to open
        (``<data_dir>/memory/reflections.db``) read a database no writer
        ever created, so every count came back zero and the tools
        reported a healthy, empty store.
        """
        if self._conn is None:
            live = self._live_connection()
            self._conn = live if live is not None else self._own_connection()
        return self._conn

    def _live_connection(self) -> Any | None:
        """The registered reflection adapter's connection, when it has one."""
        if self._own_file is None:
            # An explicit path means this store, not the live one.
            return None
        try:
            from session_buddy.adapters.reflection_adapter_oneiric import (
                ReflectionDatabaseAdapterOneiric,
            )
            from session_buddy.di import depends

            adapter = depends.get_sync(ReflectionDatabaseAdapterOneiric)
        except Exception:  # pragma: no cover - the adapter is optional  # noqa: BLE001 - an optional adapter must not break the reader
            return None
        if adapter is None:
            return None
        try:
            return adapter._get_conn()
        except Exception:  # noqa: BLE001 - an unopened adapter is not an error here
            # The adapter has not opened its connection yet. Nothing to
            # read through; the caller falls back to its own.
            return None

    def _own_connection(self) -> Any:
        """Open the file ourselves, for a store the adapter does not own."""
        if self._own_file is not None:
            return duckdb.connect(self._own_file)
        db_file = f"{self.db_path}/reflections.db"
        return duckdb.connect(db_file)

    async def initialize(self) -> None:
        """Initialize the analyzer (ensures the database is ready).

        When the reflection adapter is registered but has not opened its
        connection, it is initialized here -- the analyzer reads the
        live store, and the live store's connection is the adapter's.
        """
        await self._initialize_live_store()
        _ = self._get_conn()
        self.logger.info("Memory health analyzer initialized")

    async def _initialize_live_store(self) -> None:
        """Open the registered reflection adapter's connection, if it is idle."""
        if self._own_file is None:
            # An explicit path means this store, not the live one.
            return
        try:
            from session_buddy.adapters.reflection_adapter_oneiric import (
                ReflectionDatabaseAdapterOneiric,
            )
            from session_buddy.di import depends

            adapter = depends.get_sync(ReflectionDatabaseAdapterOneiric)
        except Exception:  # pragma: no cover - the adapter is optional  # noqa: BLE001 - an optional adapter must not break the reader
            return
        if adapter is None:
            return
        if getattr(adapter, "_initialized", False):
            return
        try:
            await adapter.initialize()
        except Exception as exc:  # noqa: BLE001 - a store that will not open is reported, not raised
            self.logger.warning("memory health: the live store did not open: %s", exc)

    async def get_reflection_health(
        self, stale_threshold_days: int = 90
    ) -> ReflectionHealthMetrics:
        """Analyze reflection database health.

        Args:
            stale_threshold_days: Days before reflection is considered stale

        Returns:
            Reflection health metrics with staleness analysis
        """
        conn = self._get_conn()

        # Check if the reflections table exists.
        #
        # The check has to name the SAME table the queries below read.
        # Hardcoding the retired V1 name here made a V2-only database look
        # empty -- every count came back zero because the probe looked for
        # a table that no longer exists.
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        table_check = conn.execute(
            f"""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_name = '{REFLECTIONS_TABLE}'
        """
        ).fetchone()

        if not table_check:
            # No reflections table yet
            return ReflectionHealthMetrics(
                total_reflections=0,
                stale_reflections=0,
                stale_threshold_days=stale_threshold_days,
                avg_reflection_age_days=0.0,
                tags_distribution={},
                storage_size_bytes=0,
                last_reflection_timestamp=None,
                first_reflection_timestamp=None,
            )

        # Total reflections
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        total_result = conn.execute(
            f"SELECT COUNT(*) FROM {REFLECTIONS_TABLE}"
        ).fetchone()
        total_reflections = total_result[0] if total_result else 0

        if total_reflections == 0:
            return ReflectionHealthMetrics(
                total_reflections=0,
                stale_reflections=0,
                stale_threshold_days=stale_threshold_days,
                avg_reflection_age_days=0.0,
                tags_distribution={},
                storage_size_bytes=0,
                last_reflection_timestamp=None,
                first_reflection_timestamp=None,
            )

        # Timestamp range
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        timestamps = conn.execute(
            f"SELECT MIN(timestamp), MAX(timestamp) FROM {REFLECTIONS_TABLE}"
        ).fetchone()

        first_timestamp, last_timestamp = timestamps

        # Calculate stale reflections
        stale_cutoff = datetime.now(UTC) - timedelta(days=stale_threshold_days)
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        stale_result = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM {REFLECTIONS_TABLE}
            WHERE timestamp < ?
        """,
            [stale_cutoff],
        ).fetchone()
        stale_reflections = stale_result[0] if stale_result else 0

        # Average age
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        avg_age_result = conn.execute(
            f"""
            SELECT AVG(DATEDIFF('day', timestamp, CURRENT_TIMESTAMP))
            FROM {REFLECTIONS_TABLE}
        """
        ).fetchone()
        avg_age = (
            float(avg_age_result[0]) if avg_age_result and avg_age_result[0] else 0.0
        )

        # Tag distribution — DuckDB does not allow `unnest()` directly in
        # the SELECT list of a grouped query, so we wrap it in a subquery.
        # `tag` is a reserved word in DuckDB, hence the quoted alias.
        try:
            # DuckDB connection, not SQLAlchemy; the only interpolated
            # value is a module-level table-name constant.
            # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
            tags_result = conn.execute(
                f"""
                SELECT "tag", COUNT(*) AS count
                FROM (
                    SELECT unnest(tags) AS "tag"
                    FROM {REFLECTIONS_TABLE}
                    WHERE tags IS NOT NULL
                )
                GROUP BY "tag"
                ORDER BY count DESC
                """
            ).fetchall()
            tags_distribution = {row[0]: row[1] for row in tags_result}
        except duckdb.Error:
            logger.exception("Failed to compute tag distribution")
            tags_distribution = {}

        # Storage size — DuckDB has no `pg_database_size` (that's Postgres).
        # Use `pragma_database_size()` which returns bytes for the connected DB.
        try:
            size_result = conn.execute("SELECT pragma_database_size()").fetchone()
            storage_size = int(size_result[0]) if size_result and size_result[0] else 0
        except duckdb.Error:
            logger.exception("Failed to read database size")
            storage_size = 0

        return ReflectionHealthMetrics(
            total_reflections=total_reflections,
            stale_reflections=stale_reflections,
            stale_threshold_days=stale_threshold_days,
            avg_reflection_age_days=abs(avg_age),
            tags_distribution=tags_distribution,
            storage_size_bytes=storage_size,
            last_reflection_timestamp=last_timestamp,
            first_reflection_timestamp=first_timestamp,
        )

    async def get_error_hotspots(self) -> ErrorHotSpotMetrics:
        """Analyze error patterns and hot-spots.

        Returns:
            Error hot-spot metrics with pattern analysis
        """
        conn = self._get_conn()

        # Check if causal chain tables exist
        error_table_check = conn.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_name = 'causal_error_events'
        """
        ).fetchone()

        if not error_table_check:
            # No error tracking yet
            return ErrorHotSpotMetrics(
                total_errors=0,
                most_common_error_types=[],
                avg_resolution_time_minutes=0.0,
                fastest_resolution_minutes=None,
                slowest_resolution_minutes=None,
                unresolved_errors=0,
                recent_error_rate=0.0,
            )

        # Total unique errors
        total_errors_result = conn.execute(
            "SELECT COUNT(*) FROM causal_error_events"
        ).fetchone()
        total_errors = total_errors_result[0] if total_errors_result else 0

        if total_errors == 0:
            return ErrorHotSpotMetrics(
                total_errors=0,
                most_common_error_types=[],
                avg_resolution_time_minutes=0.0,
                fastest_resolution_minutes=None,
                slowest_resolution_minutes=None,
                unresolved_errors=0,
                recent_error_rate=0.0,
            )

        # Most common error types
        error_types_result = conn.execute(
            """
            SELECT error_type, COUNT(*) as count
            FROM causal_error_events
            GROUP BY error_type
            ORDER BY count DESC
            LIMIT 10
        """
        ).fetchall()

        most_common_error_types = [(row[0], row[1]) for row in error_types_result]

        # Resolution time statistics
        resolution_stats = conn.execute(
            """
            SELECT
                MIN(resolution_time_minutes) as min_time,
                MAX(resolution_time_minutes) as max_time,
                AVG(resolution_time_minutes) as avg_time
            FROM causal_chains
        """
        ).fetchone()

        min_time, max_time, avg_time = resolution_stats

        # Unresolved errors (errors without causal chain)
        unresolved_result = conn.execute(
            """
            SELECT COUNT(DISTINCT e.id)
            FROM causal_error_events e
            LEFT JOIN causal_chains c ON e.id = c.error_id
            WHERE c.id IS NULL
        """
        ).fetchone()
        unresolved_errors = unresolved_result[0] if unresolved_result else 0

        # Recent error rate (last 30 days)
        recent_cutoff = datetime.now(UTC) - timedelta(days=30)
        recent_errors_result = conn.execute(
            """
            SELECT COUNT(*)
            FROM causal_error_events
            WHERE timestamp >= ?
        """,
            [recent_cutoff],
        ).fetchone()
        recent_error_count = recent_errors_result[0] if recent_errors_result else 0
        recent_error_rate = recent_error_count / 30.0  # errors per day

        return ErrorHotSpotMetrics(
            total_errors=total_errors,
            most_common_error_types=most_common_error_types,
            avg_resolution_time_minutes=float(avg_time or 0),
            fastest_resolution_minutes=float(min_time) if min_time else None,
            slowest_resolution_minutes=float(max_time) if max_time else None,
            unresolved_errors=unresolved_errors,
            recent_error_rate=recent_error_rate,
        )

    async def get_cleanup_recommendations(self) -> list[dict[str, Any]]:
        """Generate cleanup and optimization recommendations.

        Returns:
            List of recommendation dictionaries with action, priority, and details
        """
        recommendations = []

        # Analyze reflection health
        reflection_health = await self.get_reflection_health()
        error_hotspots = await self.get_error_hotspots()

        # Stale reflection cleanup
        if reflection_health.stale_reflections > 0:
            stale_pct = (
                reflection_health.stale_reflections
                / reflection_health.total_reflections
                * 100
                if reflection_health.total_reflections > 0
                else 0
            )
            recommendations.append(
                {
                    "action": "clean_stale_reflections",
                    "priority": "medium" if stale_pct < 20 else "high",
                    "category": "maintenance",
                    "details": (
                        f"Remove {reflection_health.stale_reflections} stale reflections "
                        f"({stale_pct:.1f}% of total) older than "
                        f"{reflection_health.stale_threshold_days} days"
                    ),
                    "estimated_impact": "Reduces database size by unknown amount",
                }
            )

        # Large storage size
        storage_mb = reflection_health.storage_size_bytes / 1024 / 1024
        if storage_mb > 100:  # 100MB threshold
            recommendations.append(
                {
                    "action": "optimize_storage",
                    "priority": "low" if storage_mb < 500 else "medium",
                    "category": "optimization",
                    "details": f"Database size is {storage_mb:.1f}MB - consider archiving old reflections",
                    "estimated_impact": "Reduces storage requirements",
                }
            )

        # High error rate
        if error_hotspots.recent_error_rate > 2.0:
            recommendations.append(
                {
                    "action": "investigate_error_pattern",
                    "priority": "high",
                    "category": "quality",
                    "details": (
                        f"High error rate: {error_hotspots.recent_error_rate:.1f} errors/day "
                        f"over last 30 days"
                    ),
                    "estimated_impact": "Improves code quality and development velocity",
                }
            )

        # Unresolved errors
        if error_hotspots.unresolved_errors > 5:
            recommendations.append(
                {
                    "action": "review_unresolved_errors",
                    "priority": "medium",
                    "category": "debugging",
                    "details": (
                        f"{error_hotspots.unresolved_errors} errors have no recorded fix - "
                        "review and document solutions"
                    ),
                    "estimated_impact": "Builds debugging intelligence knowledge base",
                }
            )

        # Common error types
        if error_hotspots.most_common_error_types:
            top_error_type, top_count = error_hotspots.most_common_error_types[0]
            if top_count >= 3:
                recommendations.append(
                    {
                        "action": "address_recurring_error",
                        "priority": "high" if top_count >= 5 else "medium",
                        "category": "quality",
                        "details": (
                            f"'{top_error_type}' occurs {top_count} times - "
                            "consider systemic fix or improved documentation"
                        ),
                        "estimated_impact": "Reduces recurring debugging time",
                    }
                )

        return recommendations

    def close(self) -> None:
        """Close database connection."""
        if self._conn:
            self._conn.close()
            self._conn = None


# Dependency injection key
DEPENDENCY_KEY = "memory_health_analyzer"


#: The analyzer used when the DI container was never configured. One per
#: process: a second DuckDB connection to the same file is a lock
#: conflict.
_fallback_analyzer: MemoryHealthAnalyzer | None = None


def get_memory_health_analyzer() -> MemoryHealthAnalyzer:
    """Get or create memory health analyzer instance.

    This is the preferred way to access the analyzer,
    using dependency injection for testability.

    The analyzer is registered in the DI container (see
    ``session_buddy.di.configure``), so the production path gets the
    registered singleton -- the one that reads the live store. The
    fallback here is for a process that never configured the container:
    it keeps one module-level instance rather than a new one per call,
    because a second DuckDB connection to the same file is a lock
    conflict.

    Returns:
        Shared MemoryHealthAnalyzer instance
    """
    global _fallback_analyzer

    from session_buddy.di import depends

    analyzer = depends.get_sync(MemoryHealthAnalyzer)
    if analyzer is None:
        if _fallback_analyzer is None:
            _fallback_analyzer = MemoryHealthAnalyzer()
        analyzer = _fallback_analyzer
    return analyzer
