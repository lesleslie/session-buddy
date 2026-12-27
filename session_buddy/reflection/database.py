"""Core database management for reflection storage.

Provides the main ReflectionDatabase class with connection management,
thread-safe operations, and integration with embeddings/search/storage modules.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, Self

if TYPE_CHECKING:
    import duckdb
    # onnxruntime removed — using HTTP embedding providers

try:
    import duckdb

    DUCKDB_AVAILABLE = True
except ImportError:
    DUCKDB_AVAILABLE = False

# HTTP embedding providers (llama-server) handle embeddings
# No local ONNX runtime needed
ONNX_AVAILABLE = False  # Kept for compatibility but always False

logger = logging.getLogger(__name__)


class DatabaseLockedError(RuntimeError):
    """Raised when the DuckDB file is exclusively locked by another process.

    This is a normal condition when a long-running session-buddy instance
    already owns the lock. Callers (e.g. shutdown checkpoint) should catch
    this and skip storage rather than surfacing it as an error.
    """


from session_buddy.memory.duckdb_open import (
    is_wal_poison,
    open_healthy_duckdb,
    purge_wal,
)
from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM, coerce_embedding

# Import schema initialization
# Import embedding generation
from session_buddy.reflection.embeddings import (
    generate_embedding,
)
from session_buddy.reflection.schema import initialize_schema

# Import search operations
from session_buddy.reflection.search import (
    search_conversations,
    search_reflections,
)
from session_buddy.reflection.storage import (
    CONVERSATIONS_TABLE,
    REFLECTIONS_TABLE,
    store_conversation,
    store_reflection,
)

# Import storage operations
from session_buddy.reflection.storage import (
    get_reflection as _get_reflection_storage,
)

_DB_PATH_UNSET = object()


class ReflectionDatabase:
    """Manages DuckDB database for conversation memory and reflection.

    This is the NEW modular implementation that replaces the monolithic
    reflection_tools.py implementation. Use this class for all new code.

    Example:
        >>> from session_buddy.reflection import ReflectionDatabase
        >>>
        >>> async with ReflectionDatabase() as db:
        ...     # Store conversation
        ...     conv_id = await db.store_conversation(
        ...         "Hello world",
        ...         {"project": "test"}
        ...     )
        ...
        ...     # Search conversations
        ...     results = await db.search_conversations("hello")
    """

    def __init__(
        self,
        db_path: str | None | object = _DB_PATH_UNSET,
        enable_embeddings: bool = True,
    ) -> None:
        """Initialize database instance.

        Args:
            db_path: Path to database file (uses default if None)
            enable_embeddings: Generate embeddings for stored conversations and
                reflections, and search them by vector similarity. Disable to
                fall back to text-only search.
        """
        if db_path is None:
            msg = "db_path cannot be None"
            raise TypeError(msg)

        if db_path is _DB_PATH_UNSET:
            from session_buddy.settings import get_database_path

            resolved_path = str(get_database_path())
        else:
            resolved_path = os.path.expanduser(str(db_path))

        # Special-case empty path: treat as in-memory to avoid filesystem issues
        if resolved_path in {"", ":memory:"}:
            self.db_path = ":memory:"
            self.is_temp_db = True
        else:
            self.db_path = resolved_path
            self.is_temp_db = False

        # Use thread-local storage for connections to avoid threading issues
        self.local = threading.local()
        self.lock = threading.RLock()  # Re-entrant for nested access in temp DB
        # Shared connection for in-memory (temp) databases. ``None`` until
        # ``initialize()`` creates it, and ``None`` again after ``close()``
        # releases it -- so the "is there one yet?" test is ``is None``,
        # not ``hasattr``.
        self._shared_conn: duckdb.DuckDBPyConnection | None = None

        # Every connection this instance opens, keyed by ``id()``.
        #
        # ``self.local`` is a ``threading.local``, so a connection opened
        # on an executor thread is invisible from the event-loop thread.
        # ``close()`` runs on the event-loop thread, so without this
        # registry it could not reach -- let alone close -- a connection
        # that a worker thread opened, and that connection leaked along
        # with the DuckDB TaskScheduler threads it holds.
        #
        # The registry is deliberately thread-agnostic: it is the single
        # place ``close()`` enumerates connections from.
        self._live_conns: dict[int, duckdb.DuckDBPyConnection] = {}
        # An RLock, not a Lock: the temp-DB path holds it while opening
        # and binding a connection, and both of those take it again.
        self._live_conns_lock = threading.RLock()
        # Bumped by ``close()``. A thread-local connection whose recorded
        # generation is stale was closed by a previous ``close()``, so
        # ``_get_conn`` must open a fresh one instead of handing back a
        # closed connection.
        self._conn_generation = 0

        # Embedding system — HTTP providers are stateless, no initialization needed
        self.embedding_dim = DEFAULT_EMBEDDING_DIM  # provider vector width
        self.enable_embeddings = enable_embeddings
        self._initialized = False

    @property
    def conn(self) -> duckdb.DuckDBPyConnection | None:
        """Get the connection for the current thread (for backward compatibility)."""
        return getattr(self.local, "conn", None)

    def __enter__(self) -> Self:
        """Synchronous context manager entry."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Synchronous context manager exit - close connection."""
        self.close()

    async def __aenter__(self) -> Self:
        """Async context manager entry - initializes the database.

        This is the preferred way to use ReflectionDatabase:
            async with ReflectionDatabase() as db:
                ...
        """
        await self.initialize()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Async context manager exit - close connection."""
        await self.aclose()

    def __del__(self) -> None:
        """Cleanup connection on deletion."""
        self.close()

    def _open_conn(self) -> duckdb.DuckDBPyConnection:
        """Open a connection, register it, and bind it as this thread's.

        Every connection this instance opens goes through here, so the
        registry stays complete no matter which thread opened it. The
        registry holds a strong reference, so the ``id()`` key cannot be
        recycled while the connection is live.

        The DuckDB open happens OUTSIDE the lock -- it is file I/O and
        can be slow. Registering and binding happen INSIDE it, which is
        what makes the pair atomic with respect to ``close()``:

        - ``close()`` drains the registry and bumps the generation
          under the same lock, so it cannot land between the register
          and the bind and leave a closed connection cached under the
          new generation.
        - If ``close()`` runs first, the connection opened here is
          registered and bound under the ALREADY-BUMPED generation, so
          it is live and correctly tracked.

        The lock is an RLock because the temp-DB path holds it while
        calling this.
        """
        conn = open_healthy_duckdb(
            self.db_path, config={"allow_unsigned_extensions": True}
        )
        with self._live_conns_lock:
            self._live_conns[id(conn)] = conn
            self.local.conn = conn
            self.local.conn_gen = self._conn_generation
        return conn

    def _bind_local(self, conn: duckdb.DuckDBPyConnection) -> None:
        """Remember ``conn`` as the calling thread's connection.

        The generation is recorded alongside it so ``close()`` can mark
        the cached connection stale for threads it cannot reach.

        Binding takes the same lock ``close()`` takes, so a connection
        cannot be bound with a generation that ``close()`` has already
        invalidated -- which would cache a closed connection as live.
        """
        with self._live_conns_lock:
            self.local.conn = conn
            self.local.conn_gen = self._conn_generation

    def _raw_connect(self) -> duckdb.DuckDBPyConnection:
        """Open a DuckDB connection, converting lock conflicts to DatabaseLockedError."""
        try:
            # Probed with a CHECKPOINT so a poisoned WAL sidecar is
            # discarded here, instead of leaving the instance invalid on
            # arrival for the rest of the process's life.
            return open_healthy_duckdb(
                self.db_path, config={"allow_unsigned_extensions": True}
            )
        except Exception as e:
            err = str(e)
            if "Conflicting lock" in err or "Could not set lock" in err:
                msg = f"Database locked by another process: {e}"
                raise DatabaseLockedError(msg) from e
            raise

    def _connect_with_wal_retry(
        self, first_exc: Exception
    ) -> duckdb.DuckDBPyConnection:
        """Handle a WAL-related connect failure by deleting the stale WAL and retrying.

        Raises RuntimeError for non-WAL failures. Re-raises DatabaseLockedError
        unchanged. Uncommitted writes in the stale WAL are intentionally discarded.
        """
        # A DuckDB *fatal* error (e.g. a failed checkpoint) invalidates the
        # entire database instance, and the invalidation is persisted in the
        # WAL. Every later open replays the poison, so the database is dead
        # on arrival and the error text names the invalidation rather than
        # the WAL directly. Recovery means discarding the stale WAL and
        # reopening at the last good checkpoint.
        if self.db_path == ":memory:" or not is_wal_poison(first_exc):
            msg = f"Database connection error (directory/permission): {first_exc}"
            raise RuntimeError(msg) from first_exc
        purge_wal(self.db_path)
        try:
            return self._raw_connect()
        except DatabaseLockedError:
            raise
        except Exception as retry_exc:
            msg = f"Database connection error (directory/permission): {retry_exc}"
            raise RuntimeError(msg) from retry_exc

    async def initialize(self) -> None:
        """Initialize database connection and create tables.

        This method must be called before using the database.

        Raises:
            RuntimeError: If database connection fails

        Example:
            >>> db = ReflectionDatabase()
            >>> await db.initialize()
            >>> # Database ready for use
        """
        if not DUCKDB_AVAILABLE:
            msg = "DuckDB is not available"
            raise RuntimeError(msg)

        # Note: Embedding system is now lazy-loaded via HTTP providers
        # to avoid triggering external service calls during initialization

        # Create data directory if needed
        if not self.is_temp_db:
            with suppress(Exception):
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        # Create tables if they don't exist
        try:
            temp_conn = self._raw_connect()
        except DatabaseLockedError:
            raise
        except Exception as e:
            logger.exception("DuckDB connect failed; attempting WAL retry")
            temp_conn = self._connect_with_wal_retry(e)

        try:
            # Initialize schema using schema module
            initialize_schema(temp_conn, self.embedding_dim)
        finally:
            temp_conn.close()

        # Mark as initialized
        self._initialized = True

        # Create the connection for the current thread
        if self.is_temp_db:
            # For temp DBs, create a shared connection. The assignment
            # to ``_shared_conn`` happens under the same lock
            # ``close()`` takes, so a close that lands during
            # initialization cannot leave this attribute pointing at a
            # connection it already closed -- ``_get_conn`` reads this
            # attribute to decide whether to reopen.
            with self.lock, self._live_conns_lock:
                shared = self._open_conn()
                initialize_schema(shared, self.embedding_dim)
                self._shared_conn = shared
        else:
            # For non-temporary DBs, create a connection in the local storage
            # ``_open_conn`` registers AND binds it, atomically with
            # respect to ``close()``.
            self._open_conn()

    async def _ensure_tables(self) -> None:
        """Ensure the reflection schema exists.

        Compatibility hook for callers that still expect the legacy private
        table-initialization method from the older reflection database class.
        """
        if self._initialized and self.conn is not None:
            return

        if self.conn is None:
            await self.initialize()
            return

        initialize_schema(self.conn, self.embedding_dim)
        self._initialized = True

    def _get_conn(self) -> duckdb.DuckDBPyConnection:
        """Get database connection for the current thread, initializing if needed.

        Raises:
            RuntimeError: If database not initialized
        """
        if not self._initialized:
            msg = "Database connection not initialized. Call initialize() first"
            raise RuntimeError(msg)

        # For test environments using in-memory DB, create a shared connection with locking
        if self.is_temp_db:
            # Both locks, in this order: ``self.lock`` serialises the
            # shared connection itself, and ``_live_conns_lock`` keeps
            # this binding atomic with respect to ``close()``.
            with self.lock, self._live_conns_lock:
                shared = self._shared_conn
                if shared is None:
                    shared = self._open_conn()
                    initialize_schema(shared, self.embedding_dim)
                    self._shared_conn = shared
                self._bind_local(shared)
            return shared

        # For normal environments, use thread-local storage
        local_conn = getattr(self.local, "conn", None)
        local_gen = getattr(self.local, "conn_gen", None)
        if local_conn is None or local_gen != self._conn_generation:
            # Either this thread has no connection yet, or a previous
            # ``close()`` closed the one it had -- the generation bump
            # marks that, so a stale connection is never handed back.
            # ``_open_conn`` registers AND binds, atomically with
            # respect to ``close()``.
            local_conn = self._open_conn()
        return local_conn

    async def get_embedding(self, text: str) -> list[float]:
        """Get embedding for text using HTTP embedding provider.

        Args:
            text: Input text to embed

        Returns:
            Float vector of the canonical dimension

        Raises:
            ValueError: If no embedding was generated or its width does not
                match the canonical dimension.

        Example:
            >>> embedding = await db.get_embedding("Hello world")
            >>> print(f"Generated {len(embedding)}-dimensional vector")
        """
        embedding = await generate_embedding(text)
        return coerce_embedding(embedding, self.embedding_dim)

    async def store_conversation(
        self,
        content: str,
        metadata: dict[str, Any],
        *,
        source_type: str | None = None,
        turn_parent_id: str | None = None,
        causal_parent_id: str | None = None,
        category: str = "context",
        conversation_id: str | None = None,
    ) -> str:
        """Store conversation with optional embedding and provenance.

        Args:
            content: Conversation text content
            metadata: Optional metadata (project, source, etc.)
            source_type: Optional provenance tag (must match the schema's
                allowed values when supplied)
            turn_parent_id: Optional parent turn ID in a transcript chain
            causal_parent_id: Optional causal parent memory ID
            category: Conversation category (defaults to ``context``)

        Returns:
            Conversation ID

        Raises:
            ValueError: Embedding generation failed or returned a vector of
                the wrong width. No row is stored in that case. With
                ``enable_embeddings=False`` an explicit NULL embedding is
                stored instead of calling the provider.

        Example:
            >>> conv_id = await db.store_conversation(
            ...     "Discussed database architecture",
            ...     {"project": "session-buddy", "topic": "architecture"}
            ... )
        """
        # Generate embedding if enabled; a failure propagates and no row is
        # stored rather than inserting a degraded NULL-embedding row.
        embedding: list[float] | None = None
        if self.enable_embeddings:
            embedding = await self.get_embedding(content)

        # Store using storage module
        return await store_conversation(
            self,
            content,
            metadata,
            embedding,
            self.is_temp_db,
            self.lock if self.is_temp_db else None,
            source_type=source_type,
            turn_parent_id=turn_parent_id,
            causal_parent_id=causal_parent_id,
            category=category,
            conversation_id=conversation_id,
        )

    async def store_reflection(
        self,
        content: str,
        tags: list[str] | None = None,
        project: str | None = None,
    ) -> str:
        """Store reflection/insight with optional embedding.

        Args:
            content: Reflection text content
            tags: Optional tags for categorization
            project: Optional project identifier

        Returns:
            Reflection ID

        Raises:
            TypeError: If content is None
            ValueError: Embedding generation failed or returned a vector of
                the wrong width. No row is stored in that case. With
                ``enable_embeddings=False`` an explicit NULL embedding is
                stored instead of calling the provider.

        Example:
            >>> refl_id = await db.store_reflection(
            ...     "Important: Use dependency injection for testability",
            ...     tags=["architecture", "testing"],
            ...     project="session-buddy"
            ... )
        """
        if content is None:
            msg = "content cannot be None"
            raise TypeError(msg)

        # Generate embedding if enabled; a failure propagates and no row is
        # stored rather than inserting a degraded NULL-embedding row.
        embedding: list[float] | None = None
        if self.enable_embeddings:
            embedding = await self.get_embedding(content)

        # Build metadata
        metadata: dict[str, Any] = {}
        if project is not None:
            metadata["project"] = project

        # Store using storage module
        return await store_reflection(
            self,
            content,
            tags,
            metadata,
            embedding,
            self.is_temp_db,
            self.lock if self.is_temp_db else None,
        )

    async def search_conversations(
        self,
        query: str,
        limit: int = 5,
        min_score: float = 0.7,
        project: str | None = None,
    ) -> list[dict[str, Any]]:
        """Search conversations by text similarity (fallback to text search if no embeddings).

        Args:
            query: Search query text
            limit: Maximum number of results
            min_score: Minimum similarity score (0-1)
            project: Optional project filter

        Returns:
            List of search results with content, score, timestamp, etc.

        Example:
            >>> results = await db.search_conversations("database design")
            >>> for r in results:
            ...     print(f"{r['score']:.2f}: {r['content'][:50]}...")
        """
        # Generate query embedding if available
        query_embedding = None
        if self.enable_embeddings:
            try:
                query_embedding = await self.get_embedding(query)
            except Exception:
                logger.exception(
                    "Embedding generation failed for conversation search; falling back to text search"
                )
                query_embedding = None

        # Search using search module
        return await search_conversations(
            self,
            query,
            query_embedding,
            limit,
            min_score,
            project,
            self.is_temp_db,
            self.lock if self.is_temp_db else None,
        )

    async def search_reflections(
        self,
        query: str,
        limit: int = 10,
        project: str | None = None,
        min_score: float = 0.7,
        tags: list[str] | None = None,
        exclude_tags: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Search reflections by text similarity.

        Args:
            query: Search query text
            limit: Maximum number of results
            project: Optional project filter
            min_score: Minimum similarity score (0-1)
            tags: Optional tag filter (only return reflections with any of these tags)
            exclude_tags: Optional exclusion filter — reflections with ANY of these
                tags are removed from results. Use ``exclude_tags=["quarantine"]`` to
                hide quarantined reflections from general searches (M-NEW-31).

        Returns:
            List of search results with content, score, tags, etc.

        Example:
            >>> results = await db.search_reflections("architecture")
            >>> for r in results:
            ...     print(f"{r['score']:.2f}: {r['content'][:50]}...")
        """
        if query is None:
            msg = "query cannot be None"
            raise TypeError(msg)

        # Generate query embedding if available
        query_embedding = None
        if self.enable_embeddings:
            try:
                query_embedding = await self.get_embedding(query)
            except Exception:
                logger.exception(
                    "Embedding generation failed for reflection search; falling back to text search"
                )
                query_embedding = None

        # Search using search module
        results = await search_reflections(
            self,
            query,
            query_embedding,
            limit,
            min_score,
            project,
            self.is_temp_db,
            self.lock if self.is_temp_db else None,
        )

        # Apply inclusion tag filter
        if tags:
            results = [
                r for r in results if any(tag in r.get("tags", []) for tag in tags)
            ]

        # Apply exclusion tag filter (M-NEW-31 — quarantine isolation)
        if exclude_tags:
            exclude_set = set(exclude_tags)
            results = [
                r for r in results if not exclude_set.intersection(r.get("tags", []))
            ]

        return results

    async def get_reflection(self, reflection_id: str | None) -> dict[str, Any] | None:
        """Get a reflection by ID.

        Args:
            reflection_id: The reflection ID to look up

        Returns:
            Reflection dict or None if not found (or if ID is invalid/None)

        Example:
            >>> refl = await db.get_reflection("abc123")
            >>> if refl:
            ...     print(refl["content"])
        """
        if reflection_id is None:
            return None

        return await _get_reflection_storage(
            self,
            reflection_id,
            self.is_temp_db,
            self.lock if self.is_temp_db else None,
        )

    async def update_reflection(
        self,
        reflection_id: str,
        content: str | None = None,
        tags: list[str] | None = None,
    ) -> bool:
        """Update a reflection's content and/or tags.

        Args:
            reflection_id: The reflection ID to update
            content: New content (raises TypeError if None)
            tags: New tags list

        Returns:
            True if updated, False if not found

        Raises:
            TypeError: If content is explicitly None
        """
        if content is None:
            msg = "content cannot be None"
            raise TypeError(msg)

        if not self._initialized:
            msg = "Database not initialized"
            raise RuntimeError(msg)

        def _update() -> bool:
            # Resolve the connection INSIDE the worker thread: a DuckDB
            # connection is not thread-safe, and this object hands out one
            # connection per thread (``_get_conn``). Resolving it on the
            # calling thread and using it from the executor made
            # concurrent updates share one connection, which the DuckDB
            # client refuses ("connection is busy with another call").
            conn = self._get_conn()
            # Check if reflection exists
            # DuckDB connection, not SQLAlchemy; the only interpolated
            # value is a module-level table-name constant.
            # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
            result = conn.execute(
                f"SELECT id FROM {REFLECTIONS_TABLE} WHERE id = ?",
                [reflection_id],
            ).fetchone()
            if not result:
                return False

            # Encode content for database
            from session_buddy.reflection.storage import _encode_text_for_db

            db_content = _encode_text_for_db(content)

            if tags is not None:
                # DuckDB connection, not SQLAlchemy; the only interpolated
                # value is a module-level table-name constant.
                # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                conn.execute(
                    f"UPDATE {REFLECTIONS_TABLE} SET content = ?, tags = ?, timestamp = NOW() WHERE id = ?",
                    [db_content, tags, reflection_id],
                )
            else:
                # tags=None means clear tags to empty list
                # DuckDB connection, not SQLAlchemy; the only interpolated
                # value is a module-level table-name constant.
                # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                conn.execute(
                    f"UPDATE {REFLECTIONS_TABLE} SET content = ?, tags = ?, timestamp = NOW() WHERE id = ?",
                    [db_content, [], reflection_id],
                )
            return True

        if self.is_temp_db:
            with self.lock:
                return _update()
        else:
            return await asyncio.get_event_loop().run_in_executor(None, _update)

    async def delete_reflection(self, reflection_id: str | None) -> bool:
        """Delete a reflection by ID.

        Args:
            reflection_id: The reflection ID to delete (raises TypeError if None)

        Returns:
            True if deleted, False if not found

        Raises:
            TypeError: If reflection_id is None
        """
        if reflection_id is None:
            msg = "reflection_id cannot be None"
            raise TypeError(msg)

        if not self._initialized:
            msg = "Database not initialized"
            raise RuntimeError(msg)

        def _delete() -> bool:
            # Resolve the connection INSIDE the worker thread: a DuckDB
            # connection is not thread-safe, and this object hands out one
            # connection per thread (``_get_conn``). Resolving it on the
            # calling thread and using it from the executor made
            # concurrent deletes share one connection, which the DuckDB
            # client refuses ("connection is busy with another call").
            conn = self._get_conn()
            # Check if reflection exists
            # DuckDB connection, not SQLAlchemy; the only interpolated
            # value is a module-level table-name constant.
            # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
            result = conn.execute(
                f"SELECT id FROM {REFLECTIONS_TABLE} WHERE id = ?",
                [reflection_id],
            ).fetchone()
            if not result:
                return False

            # DuckDB connection, not SQLAlchemy; the only interpolated
            # value is a module-level table-name constant.
            # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
            conn.execute(
                f"DELETE FROM {REFLECTIONS_TABLE} WHERE id = ?", [reflection_id]
            )

            # Also clean up reflection_tags
            with suppress(Exception):
                conn.execute(
                    "DELETE FROM reflection_tags WHERE reflection_id = ?",
                    [reflection_id],
                )

            return True

        if self.is_temp_db:
            with self.lock:
                return _delete()
        else:
            return await asyncio.get_event_loop().run_in_executor(None, _delete)

    async def search_by_file(
        self,
        file_path: str,
        limit: int = 5,
        project: str | None = None,
    ) -> list[dict[str, Any]]:
        """Search conversations that mention a specific file path.

        Also logs memory access for each result via the persistence module.

        Args:
            file_path: File path to search for
            limit: Maximum number of results
            project: Optional project filter

        Returns:
            List of conversations mentioning the file path
        """
        # Use search_conversations with the file path as query
        results = await self.search_conversations(
            query=file_path,
            limit=limit,
            project=project,
        )

        # Log memory access for each result
        with suppress(Exception):
            from session_buddy.memory.persistence import log_memory_access

            for result in results:
                memory_id = result.get("id", "")
                if memory_id:
                    log_memory_access(memory_id, access_type="search")

        return results

    def close(self) -> None:
        """Close database connection (synchronous).

        Safe to call on a partially-initialized instance (e.g. when
        ``__init__`` raised before ``self.local`` was set, or before
        ``__aenter__``/``initialize`` opened a connection). Called by
        ``__del__`` during garbage collection, so it must not assume
        any specific state.

        EVERY connection this instance opened is closed, whichever thread
        opened it. ``self.local`` is a ``threading.local``, so a
        connection opened on an executor thread is invisible from the
        calling thread -- the thread-agnostic registry (``_live_conns``)
        is what makes those reachable. The generation counter is bumped
        afterwards so a thread-local connection cached on a thread this
        call cannot reach is recognised as stale and reopened on next
        use rather than handed back closed.

        Example:
            >>> db.close()
        """
        local = getattr(self, "local", None)
        if local is not None:
            with suppress(Exception):
                local.conn = None

        for conn in self._take_live_conns():
            with suppress(Exception):
                conn.close()

    def _take_live_conns(self) -> list[Any]:
        """Drain the connection registry, invalidate the generation.

        Both happen under ``_live_conns_lock``, the same lock that
        registers and binds a connection, so the drain cannot land
        between a connection being registered and being bound -- which
        would leave a closed connection cached under the new generation.

        The registry is thread-agnostic, so this reaches connections
        opened on executor threads as well as the calling thread's.
        """
        live = getattr(self, "_live_conns", None)
        lock = getattr(self, "_live_conns_lock", None)
        if live is None or lock is None:
            return []
        with lock:
            conns = list(live.values())
            live.clear()
            # Mark every thread-local connection stale, including the
            # ones cached on threads this call cannot reach.
            self._conn_generation = getattr(self, "_conn_generation", 0) + 1
            self._shared_conn = None
        return conns

    async def aclose(self) -> None:
        """Async close database connection.

        The connections are closed in an executor so the event loop is not
        blocked. They are taken from the thread-agnostic registry, so a
        connection opened on an executor thread is closed too -- the
        snapshot does not depend on which thread calls this.

        Example:
            >>> await db.aclose()
        """
        local = getattr(self, "local", None)
        if local is not None:
            with suppress(Exception):
                local.conn = None

        conns = self._take_live_conns()

        def _close_all() -> None:
            for conn in conns:
                with suppress(Exception):
                    conn.close()

        await asyncio.get_event_loop().run_in_executor(None, _close_all)

    async def get_stats(self) -> dict[str, Any]:
        """Get database statistics.

        Returns:
            Dict with database statistics including counts, projects, provider info

        Example:
            >>> stats = await db.get_stats()
            >>> print(f"Conversations: {stats['conversations_count']}")
        """
        try:
            conv_count = await self._get_conversation_count()
            refl_count = await self._get_reflection_count()

            projects_rows = await self._execute_query(
                f"SELECT DISTINCT project FROM {REFLECTIONS_TABLE} WHERE project IS NOT NULL",
            )
            projects = [row[0] for row in projects_rows if row and row[0] is not None]

            provider = (
                "http-embedding-providers"
                if self.enable_embeddings
                else "text-search-only"
            )
            return {
                "conversations_count": conv_count,
                "reflections_count": refl_count,
                "total_conversations": conv_count,
                "total_reflections": refl_count,
                "projects": projects,
                "total_projects": len(projects),
                "embedding_provider": provider,
                "embedding_dimension": self.embedding_dim,
                "database_path": self.db_path,
            }
        except Exception as e:
            logger.exception("get_stats failed")
            return {"error": f"Failed to get stats: {e}"}

    async def _get_conversation_count(self) -> int:
        """Get the count of conversations from the database.

        Returns:
            Number of conversations stored
        """
        if self.is_temp_db:
            with self.lock:
                result = (
                    # DuckDB connection, not SQLAlchemy; the only interpolated
                    # value is a module-level table-name constant.
                    # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                    self._get_conn()
                    .execute(
                        f"SELECT COUNT(*) FROM {CONVERSATIONS_TABLE}",
                    )
                    .fetchone()
                )
                return result[0] if result and result[0] else 0
        else:
            result = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: (
                    # DuckDB connection, not SQLAlchemy; the only interpolated
                    # value is a module-level table-name constant.
                    # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                    self._get_conn()
                    .execute(f"SELECT COUNT(*) FROM {CONVERSATIONS_TABLE}")
                    .fetchone()
                ),
            )
            return result[0] if result and result[0] else 0

    async def _get_reflection_count(self) -> int:
        """Get the count of reflections from the database.

        Returns:
            Number of reflections stored
        """
        if self.is_temp_db:
            with self.lock:
                result = (
                    # DuckDB connection, not SQLAlchemy; the only interpolated
                    # value is a module-level table-name constant.
                    # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                    self._get_conn()
                    .execute(
                        f"SELECT COUNT(*) FROM {REFLECTIONS_TABLE}",
                    )
                    .fetchone()
                )
                return result[0] if result and result[0] else 0
        else:
            result = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: (
                    # DuckDB connection, not SQLAlchemy; the only interpolated
                    # value is a module-level table-name constant.
                    # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                    self._get_conn()
                    .execute(f"SELECT COUNT(*) FROM {REFLECTIONS_TABLE}")
                    .fetchone()
                ),
            )
            return result[0] if result and result[0] else 0

    async def _execute_query(
        self, sql: str, params: list[Any] | None = None
    ) -> list[Any]:
        """Execute a SQL query and return results.

        Args:
            sql: SQL query string
            params: Optional query parameters

        Returns:
            List of result rows
        """
        params = params or []

        if self.is_temp_db:
            with self.lock:
                return self._get_conn().execute(sql, params).fetchall()
        else:
            return await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: self._get_conn().execute(sql, params).fetchall(),
            )


# Singleton instance for backward compatibility
_default_db: ReflectionDatabase | None = None
_db_lock = threading.Lock()


def get_reflection_database(
    db_path: str | None = None,
) -> ReflectionDatabase:
    """Get or create singleton reflection database instance.

    Args:
        db_path: Optional custom database path

    Returns:
        ReflectionDatabase singleton instance

    Example:
        >>> from session_buddy.reflection import get_reflection_database
        >>>
        >>> db = get_reflection_database()
        >>> # Use singleton instance
    """
    global _default_db

    with _db_lock:
        if _default_db is None:
            _default_db = ReflectionDatabase(db_path or _DB_PATH_UNSET)
        return _default_db
