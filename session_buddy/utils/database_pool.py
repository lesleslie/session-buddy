#!/usr/bin/env python3
# ruff: noqa: EXE001
"""Database connection pooling for DuckDB.

This module provides efficient connection pooling and management for DuckDB operations.
"""

import asyncio
import atexit
import threading
import typing as t
import weakref
from collections.abc import AsyncGenerator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

try:
    import duckdb

    DUCKDB_AVAILABLE = True
except ImportError:
    DUCKDB_AVAILABLE = False
    _duckdb_stub: t.Any = None
    duckdb = _duckdb_stub

from .logging import get_session_logger

# Lazy-load logger to avoid DI initialization issues during imports
_logger: t.Any = None


def _get_logger() -> t.Any:
    """Get logger instance, initializing on first use."""
    global _logger
    if _logger is None:
        try:
            _logger = get_session_logger()
        except Exception:  # noqa: BLE001 - lazy logger initialization: must fall back to stdlib logging when DI is not yet bootstrapped, regardless of failure mode
            # Fallback to basic logging if DI not initialized
            import logging

            _logger = logging.getLogger(__name__)
    return _logger


_shared_executor: ThreadPoolExecutor | None = None
_shared_executor_lock = threading.Lock()

# DuckDB creates its TaskScheduler worker threads eagerly at ``connect()``
# time -- one per ``hardware_concurrency`` core -- so a pool that opens one
# connection per caller costs 10-14 OS threads each. A test run that opens
# hundreds of them climbs into the per-user thread ceiling and then every
# test that starts a thread fails with ``RuntimeError: can't start new
# thread``.
#
# The cap is a session setting, not a connect option: DuckDB refuses to
# open the same file twice in one process with a different configuration,
# and ``threads`` IS such an option (measured: 4 vs 8 raises the same
# ConnectionException as 4 vs no config). It would not help anyway --
# DuckDB spawns its TaskScheduler threads eagerly at connect, one per
# core, whatever the setting says. Thread pressure is fixed by not
# leaking connections, not by capping the pool.
#
# The value lives in the SQL literal in ``_create_connection`` below and
# nowhere else, so there is nothing to keep in sync with it.


def _get_shared_executor() -> ThreadPoolExecutor:
    """Return the process-wide executor used for blocking DB work.

    One executor per ``DatabaseConnectionPool`` multiplied the process's
    thread count by the number of distinct database paths
    (``get_database_pool`` caches by path, so a process that touches many
    paths had a pool -- and an executor -- for each of them).
    """
    global _shared_executor
    with _shared_executor_lock:
        if _shared_executor is None:
            _shared_executor = ThreadPoolExecutor(
                max_workers=4, thread_name_prefix="session-buddy-db"
            )
        return _shared_executor


class DatabaseConnectionPool:
    """Thread-safe connection pool for DuckDB."""

    def __init__(self, db_path: str, max_connections: int = 5) -> None:
        self.db_path = db_path
        self.max_connections = max_connections
        self._pool: list[Any] = []
        self._pool_lock = threading.Lock()
        self._active_connections: dict[int, Any] = {}
        # Deprecated: the executor is process-wide now, see
        # ``_get_shared_executor``. Kept only so the attribute still
        # exists for introspection.
        self._executor: ThreadPoolExecutor | None = None
        self._closed = False

        # Ensure database directory exists
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

        # NOTE: no per-instance ``atexit.register(self.close_all)`` here.
        # The module-level ``atexit.register(close_all_pools)`` already
        # closes every pool in ``_connection_pools``; registering per
        # instance grew the process-global atexit list once per pool for
        # no benefit.

    def _create_connection(self) -> Any:
        """Create a new DuckDB connection."""
        if not DUCKDB_AVAILABLE:
            msg = "DuckDB not available"
            raise ImportError(msg)

        try:
            # Use consistent config to avoid "different configuration" errors when
            # other parts of the codebase have already opened the same database file.
            # Do NOT add ``threads`` here -- see the comment above for why the
            # thread cap is a session setting and not a connect option.
            conn = (
                duckdb.connect(self.db_path, config={"allow_unsigned_extensions": True})
                if duckdb
                else None
            )
            # Set optimal pragmas for performance
            if conn:
                # The thread cap is a literal. DuckDB does accept a bound
                # parameter here (measured against the pinned 2.0.0:
                # "PRAGMA threads=?" applies threads=4), but the literal
                # is the statement this branch's base has been running
                # in production, and building the statement from a
                # Python constant tripped semgrep's
                # ``formatted-sql-query`` / ``sqlalchemy-execute-raw-query``
                # rules.
                conn.execute("PRAGMA threads=4")
                conn.execute("PRAGMA memory_limit='1GB'")
                conn.execute("PRAGMA temp_directory='/tmp'")
            return conn
        except Exception as e:
            _get_logger().exception(f"Failed to create database connection: {e}")
            raise

    def get_connection(self) -> Any:
        """Get a connection from the pool or create a new one."""
        if self._closed:
            msg = "Connection pool is closed"
            raise RuntimeError(msg)

        with self._pool_lock:
            if self._pool:
                conn = self._pool.pop()
                self._active_connections[id(conn)] = conn
                return conn
            if len(self._active_connections) < self.max_connections:
                conn = self._create_connection()
                self._active_connections[id(conn)] = conn
                return conn
            msg = f"Maximum connections ({self.max_connections}) reached"
            raise RuntimeError(
                msg,
            )

    def release_if_idle(self) -> bool:
        """Close this pool's idle connections, keeping the pool usable.

        Returns ``True`` when the pool was idle and its connections were
        released, ``False`` when a connection is checked out and the pool
        must be left alone.

        The check and the close happen under ``_pool_lock`` -- the same
        lock ``get_connection`` takes -- so a connection cannot be
        checked out between them and then closed mid-query.

        The pool is deliberately NOT marked closed. Eviction removes a
        pool from the cache, but a caller may still hold a reference to
        it and keep using it; closing it outright would hand that caller
        a ``RuntimeError("Connection pool is closed")`` on its next
        checkout. A released pool simply opens a fresh connection.
        """
        with self._pool_lock:
            if self._active_connections:
                return False
            for conn in self._pool:
                # Best-effort release of an idle connection: a failure to
                # close one must not stop the rest.
                with suppress(Exception):
                    conn.close()
            self._pool.clear()
            return True

    def return_connection(self, conn: Any) -> None:
        """Return a connection to the pool."""
        if self._closed or not conn:
            return

        with self._pool_lock:
            conn_id = id(conn)
            if conn_id in self._active_connections:
                del self._active_connections[conn_id]
                if len(self._pool) < self.max_connections:
                    self._pool.append(conn)
                else:
                    try:
                        conn.close()
                    except Exception as e:  # noqa: BLE001 - best-effort connection close during pool management: must log and continue rather than propagate
                        _get_logger().warning(f"Error closing excess connection: {e}")

    @asynccontextmanager
    async def get_async_connection(self) -> AsyncGenerator[Any]:
        """Async context manager for getting database connections."""
        conn = None
        try:
            # Get connection in executor to avoid blocking
            loop = asyncio.get_event_loop()
            conn = await loop.run_in_executor(self._get_executor(), self.get_connection)
            yield conn
        except Exception as e:
            _get_logger().exception(f"Database connection error: {e}")
            raise
        finally:
            if conn:
                # Return connection in executor
                loop = asyncio.get_event_loop()
                await loop.run_in_executor(
                    self._get_executor(),
                    self.return_connection,
                    conn,
                )

    def _get_executor(self) -> Any:
        """Get the process-wide executor used for blocking DB work."""
        return _get_shared_executor()

    async def execute_query(
        self,
        query: str,
        parameters: tuple[Any, ...] | None = None,
    ) -> Any:
        """Execute a query using a pooled connection."""
        async with self.get_async_connection() as conn:
            loop = asyncio.get_event_loop()

            def _execute() -> Any:
                try:
                    if parameters:
                        return conn.execute(query, parameters).fetchall()
                    return conn.execute(query).fetchall()
                except Exception as e:
                    _get_logger().exception(f"Query execution failed: {e}")
                    raise

            return await loop.run_in_executor(self._get_executor(), _execute)

    async def execute_many(self, query: str, parameter_list: list[Any]) -> Any:
        """Execute a query multiple times with different parameters."""
        async with self.get_async_connection() as conn:
            loop = asyncio.get_event_loop()

            def _execute_many() -> Any:
                try:
                    results = []
                    for params in parameter_list:
                        result = conn.execute(query, params).fetchall()
                        results.append(result)
                    return results
                except Exception as e:
                    _get_logger().exception(f"Batch query execution error: {e}")
                    raise

            return await loop.run_in_executor(self._get_executor(), _execute_many)

    def get_stats(self) -> dict[str, Any]:
        """Get connection pool statistics."""
        with self._pool_lock:
            return {
                "total_connections": len(self._active_connections) + len(self._pool),
                "active_connections": len(self._active_connections),
                "pooled_connections": len(self._pool),
                "max_connections": self.max_connections,
                "pool_utilization": len(self._active_connections)
                / self.max_connections,
                "db_path": self.db_path,
            }

    def close_all(self) -> None:
        """Close all connections and clean up."""
        if self._closed:
            return

        self._closed = True

        with self._pool_lock:
            # Close pooled connections
            for conn in self._pool:
                try:
                    conn.close()
                except Exception as e:  # noqa: BLE001 - best-effort pool shutdown: log and continue so all remaining connections are still closed
                    _get_logger().warning(f"Error closing pooled connection: {e}")

            # Close active connections
            for conn in self._active_connections.values():
                try:
                    conn.close()
                except Exception as e:  # noqa: BLE001 - best-effort pool shutdown: log and continue so all remaining connections are still closed
                    _get_logger().warning(f"Error closing active connection: {e}")

            self._pool.clear()
            self._active_connections.clear()

        # The executor is process-wide now (see ``_get_shared_executor``);
        # a pool no longer owns one. The process-wide executor is shut
        # down by ``close_all_pools``, not by an individual pool.
        self._executor = None

        _get_logger().info("Database connection pool closed")


# Global connection pool instance
_connection_pools: dict[str, DatabaseConnectionPool] = {}
_pools_lock = threading.Lock()

#: Every pool ever created, cached or not.
#:
#: Eviction removes a pool from ``_connection_pools`` but a caller may
#: still hold a reference to it and keep using it, so the exit-time
#: cleanup walks this set instead of the cache -- otherwise an
#: evicted-but-still-held pool's DuckDB connections would never be
#: closed. A ``WeakSet`` keeps the set from pinning pools nobody holds.
_all_pools: weakref.WeakSet[DatabaseConnectionPool] = weakref.WeakSet()

#: Upper bound on the number of cached pools. ``get_database_pool`` caches
#: by path, so a long-lived process that touches many database paths
#: accumulated a pool (and its open DuckDB instances) for every one of
#: them. The bound is a SOFT cap: pools with a connection checked out are
#: not evicted, because closing a pool another thread is mid-query on
#: breaks that query.
_MAX_CACHED_POOLS = 32


def get_database_pool(db_path: str, max_connections: int = 5) -> DatabaseConnectionPool:
    """Get or create a database connection pool for the given path."""
    with _pools_lock:
        if db_path not in _connection_pools:
            # Evict the oldest pool so a long-lived process that touches
            # many paths does not accumulate connections indefinitely.
            # ``_connection_pools`` is insertion-ordered, so the first
            # eligible key is the oldest -- oldest-first eviction, not LRU.
            #
            # An evicted pool is RELEASED, not closed: it keeps working
            # for a caller that still holds it, and only its idle
            # connections are closed. Closing it outright handed that
            # caller a ``RuntimeError("Connection pool is closed")`` on
            # its next checkout.
            #
            # Only pools with no connection checked out are eligible:
            # closing a connection another thread is mid-query on breaks
            # that query. If every cached pool is busy, the bound is
            # exceeded rather than breaking in-flight work.
            while len(_connection_pools) >= _MAX_CACHED_POOLS:
                victim_path = None
                for path, pool in _connection_pools.items():
                    if pool.release_if_idle():
                        victim_path = path
                        break
                if victim_path is None:
                    break
                _connection_pools.pop(victim_path, None)
            pool = DatabaseConnectionPool(db_path, max_connections)
            _all_pools.add(pool)
            _connection_pools[db_path] = pool
        return _connection_pools[db_path]


def close_all_pools() -> None:
    """Close every database connection pool, and the shared executor.

    The name understates it: this also shuts down the process-wide
    executor the pools share, and resets it to ``None`` so a later call
    lazily creates a fresh one (a shut-down executor rejects new work).

    It closes the pools that are in the cache AND the ones that were
    evicted from it but are still held by a caller -- a ``WeakSet`` of
    every pool ever created is what makes those reachable here.

    In production only the ``atexit`` hook calls this, so nothing is
    scheduled afterwards. A caller that captured the executor object
    before the shutdown would get "cannot schedule new futures after
    shutdown"; ``_get_shared_executor()`` always returns the CURRENT
    executor rather than caching one, so no pool holds a stale
    reference.
    """
    global _shared_executor

    with _pools_lock:
        pools = list(_connection_pools.values())
        _connection_pools.clear()

    # Also close the pools that were evicted from the cache but are still
    # held by a caller -- they are no longer in ``_connection_pools``.
    for pool in list(_all_pools):
        if not any(pool is cached for cached in pools):
            pools.append(pool)

    for pool in pools:
        pool.close_all()

    # Shut down the process-wide executor that replaced the per-pool ones.
    # It is reset to ``None`` so a later call lazily creates a fresh one
    # (a shutdown executor rejects new work).
    with _shared_executor_lock:
        executor = _shared_executor
        _shared_executor = None
    if executor is not None:
        executor.shutdown(wait=True)


# Register cleanup on module exit
atexit.register(close_all_pools)
