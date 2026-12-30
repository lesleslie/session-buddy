"""Reflection database adapter using native DuckDB vector operations.

Replaces ACB vector adapter with direct DuckDB vector operations while maintaining
the same API for backward compatibility.

Phase 5: Oneiric Adapter Conversion - Native DuckDB implementation
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import typing as t
from contextlib import suppress
from datetime import UTC, datetime
from operator import itemgetter
from pathlib import Path
from uuid import uuid7

if t.TYPE_CHECKING:
    from types import TracebackType

    import duckdb
    import numpy as np

# Runtime imports (available at runtime but optional for type checking)
try:
    import numpy as np

    NUMPY_AVAILABLE = True
except ImportError:
    NUMPY_AVAILABLE = False

# HTTP-based embedding — no local ONNX model needed.
# Providers (llama-server) return pre-normalized canonical-width vectors.
ONNX_AVAILABLE = False  # Always False — using HTTP providers
ort = None
AutoTokenizer: type | None = None  # Not needed for HTTP

from session_buddy.cache.query_cache import (
    MemoryCacheSettings,
    TrackedCacheAdapter,
    compute_cache_key,
)
from session_buddy.ingesters.redaction import (
    ALLOWED_METADATA_KEYS,
    RedactionSizeError,
    redact,
    redact_metadata,
)
from session_buddy.memory.category_evolution import CategoryEvolutionEngine
from session_buddy.security.memory_guard import (
    MAX_METADATA_BYTES as _MAX_METADATA_BYTES,
)
from session_buddy.stores.settings import ReflectionAdapterSettings

_SAFE_COLLECTION_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_]+$")
_SQL_KEYWORDS = frozenset(
    {
        "DROP",
        "DELETE",
        "INSERT",
        "UPDATE",
        "SELECT",
        "UNION",
        "JOIN",
        "WHERE",
        "EXEC",
        "EXECUTE",
    }
)


def _validate_collection_name(collection_name: str) -> str:
    """Validate collection name to prevent SQL injection.

    Inlined here from the deleted ``session_buddy.insights.models`` module.
    Collection names are used directly in SQL table names, so they must
    be strictly validated.

    Args:
        collection_name: Collection name to validate

    Returns:
        Validated collection name (unchanged)

    Raises:
        ValueError: If collection name is empty, contains invalid
            characters, or contains a SQL keyword.

    """
    if not collection_name:
        msg = "Collection name cannot be empty"
        raise ValueError(msg)
    if not _SAFE_COLLECTION_NAME_PATTERN.match(collection_name):
        msg = (
            f"Collection name '{collection_name}' contains invalid characters. "
            "Only alphanumeric and underscore allowed."
        )
        raise ValueError(msg)
    upper_name = collection_name.upper()
    for keyword in _SQL_KEYWORDS:
        if keyword in upper_name:
            msg = (
                f"Collection name '{collection_name}' contains SQL keyword '{keyword}'"
            )
            raise ValueError(msg)
    return collection_name


from session_buddy.memory.causal import (
    infer_causal_links_for as _infer_causal_links_for,
)
from session_buddy.memory.causal import (
    prune_causal_links_older_than as _prune_causal_links_older_than,
)
from session_buddy.memory.causal import (
    record_observed_link as _record_observed_link,
)
from session_buddy.memory.causal import (
    walk_causal_chain as _walk_causal_chain,
)
from session_buddy.memory.duckdb_open import open_healthy_duckdb
from session_buddy.memory.embedding_dim import coerce_embedding
from session_buddy.memory.peer_modeling import (
    build_peer_context,
    get_peer_model,
    upsert_peer_model,
)
from session_buddy.memory.schema_v2 import (
    ensure_source_type_vocabulary,
    schema_v2_sql,
)
from session_buddy.skills.distiller import (
    DEFAULT_EVIDENCE_THRESHOLD as _DEFAULT_EVIDENCE_THRESHOLD,
)
from session_buddy.skills.distiller import (
    HEURISTIC_MODEL as _HEURISTIC_MODEL,
)
from session_buddy.skills.distiller import (
    distill_skills as _distill_skills,
)
from session_buddy.skills.distiller import (
    reinforce_skill as _reinforce_skill,
)
from session_buddy.skills.distiller import (
    search_distilled_skills as _search_distilled_skills,
)
from session_buddy.utils.fingerprint import MinHashSignature

logger = logging.getLogger(__name__)

#: Upper bound on the serialised ``metadata`` document. Defined by the
#: write-path policy module so the reflection store and the task
#: metadata sidecar enforce the SAME bound — they hold the same
#: document, and a bound on one but not the other means a caller can
#: write a bounded document to one store and an unbounded one to the
#: other.
MAX_METADATA_BYTES = _MAX_METADATA_BYTES

#: Fetch SQL for the rows a cached conversation search points at.
#:
#: The ids bind as a LIST parameter through ``unnest`` rather than being
#: interpolated into the SQL text: they come back from the query cache,
#: which is a store this class does not own, so they are not a trust
#: boundary we get to assume.
#:
#: The statement is a plain literal -- no interpolation, no
#: concatenation -- so the call site passes a ready-made, fully
#: parameterized query. The table name is the same one ``_table()``
#: resolves for the ``conversations`` suffix (the v2 rewire pins it to
#: the global v2 table) and the same one
#: ``session_buddy.reflection.storage.CONVERSATIONS_TABLE`` names.
_CACHED_CONVERSATIONS_SQL = """
    SELECT id, content, metadata, timestamp
    FROM conversations_v2
    WHERE id IN (SELECT unnest(?::VARCHAR[]))
    ORDER BY timestamp DESC
"""

#: Fetch SQL for the rows a cached reflection search points at. See
#: ``_CACHED_CONVERSATIONS_SQL`` for why the ids are bound rather than
#: interpolated, and why the statement is a plain literal.
_CACHED_REFLECTIONS_SQL = """
    SELECT id, content, tags, created_at, updated_at, project
    FROM reflections_v2
    WHERE id IN (SELECT unnest(?::VARCHAR[]))
    ORDER BY created_at DESC
"""


def _decode_metadata_column(value: t.Any, record_id: str) -> dict[str, t.Any]:
    """Return the ``metadata`` column as a dict.

    DuckDB returns a ``JSON`` column as its text form over the Python
    client, but a dict is accepted too (some drivers decode it). A NULL
    column means "no structured attributes" and decodes to an empty dict.

    A malformed document is a corrupt row: it is logged and decoded as
    empty rather than raising, so one bad row cannot take down a read
    path that serves many rows.
    """
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        if not value:
            return {}
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            logger.exception(
                "record %s has a malformed metadata document; decoding it as empty",
                record_id,
            )
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}


def _extract_provenance_from_tags(
    tags: list[str] | None,
    *,
    explicit_session_id: str | None,
    explicit_artifact_uri: str | None,
) -> tuple[str | None, str | None]:
    """Return the effective (source_session_id, source_artifact_uri) for a tag list.

    Track C (2026-09-25): provenance may arrive via ``provenance:<json>``
    tag entries (Track A-ext2 encoding) or via explicit kwargs. Explicit
    kwargs win; a tag value is only used when the corresponding kwarg is
    None. Malformed tags, non-string entries, and non-dict payloads are
    silently skipped — a write that carries a junk provenance tag should
    not fail the entire reflection.
    """
    session_id = explicit_session_id
    artifact_uri = explicit_artifact_uri
    if not tags:
        return session_id, artifact_uri
    for tag in tags:
        if not isinstance(tag, str) or not tag.startswith("provenance:"):
            continue
        try:
            payload = json.loads(tag[len("provenance:") :])
        except json.JSONDecodeError, ValueError:
            continue
        if not isinstance(payload, dict):
            continue
        if session_id is None and payload.get("source_session_id"):
            session_id = str(payload["source_session_id"])
        if artifact_uri is None and payload.get("source_artifact_uri"):
            artifact_uri = str(payload["source_artifact_uri"])
    return session_id, artifact_uri


class _CachedConnection:
    """Wrapper for cached connections with reference counting.

    Tracks how many adapter instances share a connection and only closes
    when the last one calls close().
    """

    def __init__(self, conn: t.Any, cache_key: str) -> None:
        self.conn = conn
        self.cache_key = cache_key
        self.ref_count = 1

    def release(self) -> None:
        """Decrement reference count; close connection if no more references."""
        self.ref_count -= 1
        if self.ref_count <= 0:
            with suppress(Exception):
                self.conn.close()
            _typed_connection_cache.pop(self.cache_key, None)


_typed_connection_cache: dict[str, _CachedConnection] = {}


# DuckDB will be imported at runtime
DUCKDB_AVAILABLE = True
try:
    import duckdb
except ImportError:
    DUCKDB_AVAILABLE = False
    if t.TYPE_CHECKING:
        # Type stub for type checking when duckdb is not installed
        import types as _duckdb_types

        _duckdb_stub: t.Any = _duckdb_types.SimpleNamespace()


class ReflectionDatabaseAdapterOneiric:
    """Manages conversation memory and reflection using native DuckDB vector operations.

    This adapter replaces ACB's Vector adapter with direct DuckDB operations while maintaining
    the original ReflectionDatabase API for backward compatibility. It handles:
    - HTTP-based embedding generation (llama-server, canonical dimensions)
    - Vector storage and retrieval via native DuckDB
    - Graceful fallback to text search when embeddings unavailable
    - Async/await patterns consistent with existing code

    The adapter uses Oneiric settings and lifecycle management, providing:
    - Native DuckDB vector operations (no ACB dependency)
    - Oneiric settings integration
    - Same API as the ACB-based adapter

    Example:
        >>> async with ReflectionDatabaseAdapterOneiric() as db:
        >>>     conv_id = await db.store_conversation("content", {"project": "foo"})
        >>>     results = await db.search_conversations("query")

    """

    def __init__(
        self,
        collection_name: str = "default",
        settings: ReflectionAdapterSettings | None = None,
        db_path: str | None = None,  # Backward compat for legacy callers
    ) -> None:
        """Initialize adapter with optional collection name.

        Args:
            collection_name: Name of the vector collection to use.
                           Default "default" collection will be created automatically.
            settings: Reflection adapter settings. If None, uses defaults.
            db_path: Override the database path. Takes precedence over
                     ``settings.database_path``. Useful for tests that
                     want to isolate each instance into a tempdir
                     (otherwise multiple processes / xdist workers
                     collide on the shared default path).

        """
        self.settings = settings or ReflectionAdapterSettings.from_settings()
        if collection_name == "default":
            # Validate collection name to prevent SQL injection
            self.collection_name = _validate_collection_name(
                self.settings.collection_name
            )
        else:
            # Validate collection name to prevent SQL injection
            self.collection_name = _validate_collection_name(collection_name)
        # Resolve the database path. ``db_path`` (when provided) takes
        # precedence so tests can isolate each adapter into a tempdir.
        # Preserve :memory: paths as-is to avoid converting to file paths.
        if db_path is not None:
            self.db_path = ":memory:" if str(db_path) == ":memory:" else str(db_path)
        else:
            settings_db_path = self.settings.database_path
            if str(settings_db_path) == ":memory:":
                self.db_path = ":memory:"
            else:
                self.db_path = str(settings_db_path)
        self.conn: t.Any = None  # DuckDB connection (sync)
        # The settings field is declared ``int`` and every construction path
        # leaves it at the module default, so it is already the provider's
        # vector width. This value is interpolated into DDL type widths
        # (DuckDB cannot parameterize an array size), so it must be numeric;
        # a non-numeric value now fails loudly in the DDL parser rather than
        # being silently coerced here.
        self.embedding_dim = self.settings.embedding_dim  # provider vector width
        self._initialized = False

        # Category evolution engine (Phase 5)
        self._category_engine: CategoryEvolutionEngine | None = None
        self._cache_hits: int = 0
        self._cache_misses: int = 0
        self._hnsw_available: bool = False

        # Query cache for performance optimization (Phase 1: Query Cache).
        # Substrate-adoption cleanup: QueryCacheManager was deleted; the
        # substrate's MemoryCacheAdapter is wrapped in TrackedCacheAdapter
        # to add the hit-rate observability surface that operators depended
        # on (invalidate alias, get_stats, cleanup_expired — the historical
        # L1/L2 wrapper API the shutdown path and MCP cache tools still call).
        self._query_cache: TrackedCacheAdapter | None = None

    def __enter__(self) -> t.Self:
        """Sync context manager entry (not recommended - use async)."""
        msg = "Use 'async with' instead of 'with' for ReflectionDatabaseAdapterOneiric"
        raise RuntimeError(msg)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Sync context manager exit."""
        self.close()

    async def __aenter__(self) -> t.Self:
        """Async context manager entry."""
        await self.initialize()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Async context manager exit with cleanup."""
        await self.aclose()

    # -------------------------------------------------------------------------
    # Identifier construction helpers — validates ONCE at construction time,
    # then all internal queries use these helpers instead of raw interpolation.
    # This eliminates the class of SQL injection that cannot be caught by
    # parameterized queries (identifier vs value injection).
    # -------------------------------------------------------------------------

    def _screen_metadata_document(
        self,
        metadata: dict[str, t.Any] | None,
        tags: list[str] | None,
    ) -> tuple[dict[str, t.Any] | None, list[str] | None]:
        """Screen and bound the metadata document before it is written.

        The screen lives HERE — in the canonical store's write path —
        so every writer of the ``metadata`` column is covered: the
        memory tool, the task system's update path, the backfill. A
        control that lived in one caller would leave its sibling paths
        open.

        Args:
            metadata: The document about to be written (``None`` leaves
                the column NULL).
            tags: The tags about to be written, or ``None`` when the
                caller is not changing the tags. A quarantined document
                marks the row when the caller is writing tags anyway.

        Returns:
            ``(screened_metadata, tags_to_write)``. ``tags_to_write`` is
            ``None`` when the caller is not changing the tags.

        Raises:
            ValueError: The document is larger than
                ``MAX_METADATA_BYTES`` once serialised.
        """
        if metadata is None:
            return None, tags

        from session_buddy.security.memory_guard import (
            GuardAction,
            MemoryGuardAdapter,
        )

        decision = MemoryGuardAdapter().screen_metadata(metadata)
        screened = decision.metadata
        effective_tags = list(tags) if tags is not None else None
        if decision.action == GuardAction.QUARANTINE and effective_tags is not None:
            effective_tags = [
                "quarantine",
                f"hash:{decision.content_hash}",
                *effective_tags,
            ]

        serialized = json.dumps(screened)
        size = len(serialized.encode("utf-8", errors="replace"))
        if size > MAX_METADATA_BYTES:
            raise ValueError(
                f"metadata document is {size} bytes; the limit is "
                f"{MAX_METADATA_BYTES} bytes",
            )
        return screened, effective_tags

    def _table(self, suffix: str) -> str:
        """Return a validated table name for this collection.

        All internal table references MUST use this helper to guarantee
        that the collection name was validated at __init__ time.

        v2 rewire (Phase 0): the conversations and reflections suffixes now
        resolve to the global ``conversations_v2`` / ``reflections_v2``
        tables instead of the legacy ``{collection}_conversations`` /
        ``{collection}_reflections`` collection-scoped tables. This keeps
        all write/read paths pointing at the v2 schema after the rewire.
        """
        if suffix == "conversations":
            return "conversations_v2"
        if suffix == "reflections":
            return "reflections_v2"
        return f"{self.collection_name}_{suffix}"

    def _index(self, suffix: str) -> str:
        """Return a validated index name for this collection."""
        return f"idx_{self.collection_name}_{suffix}"

    def _validate_hnsw_ef(self, value: int) -> int:
        """Validate HNSW ef_search/ef_construction parameter (must be >= 1)."""
        if not isinstance(value, int) or value < 1:
            return 100  # Safe default
        return value

    def _get_conn(self) -> t.Any:
        """Return the active DuckDB connection.

        Backward-compat shim: the legacy ReflectionDatabase had this method,
        and ``code_graph_subscriber`` / ``reflection/storage`` call it
        defensively via :func:`hasattr` before falling back to ``self.conn``.
        The Oneiric adapter migration preserved the legacy API on most
        methods but accidentally dropped this one. Keep the API alive so
        the 12 call sites that depend on it (verified via exploration) keep
        working without modification.
        """
        if not self._initialized:
            msg = (
                "ReflectionDatabaseAdapterOneiric._get_conn() called before "
                "initialize(); the adapter is not connected."
            )
            raise RuntimeError(msg)
        return self.conn

    def _log_access(
        self,
        *,
        memory_id: str | None,
        access_type: str,
        query_text: str | None = None,
    ) -> None:
        """Unconditionally write a row to ``memory_access_log``.

        The Conscious Agent analysis loop reads from ``memory_access_log``
        to decide which memories to promote. Per the rollout plan, the
        read path MUST write to this table from day one — before the
        background analysis loop is enabled — so the log is populated
        the day the loop turns on.

        This method is deliberately permissive:

        * It never raises. An instrumentation failure must never break
          the read path that called it.
        * It does not consult any feature flag. The flag gates the
          background analysis loop, not the write path.
        * It tolerates ``memory_id=None`` (a search that hits nothing).

        Args:
            memory_id: ID of the memory being accessed, or None for
                access events not tied to a specific memory (e.g. a
                search that returned no hits).
            access_type: Category of access (``search``, ``retrieve``,
                ``promote``, ``demote``).
            query_text: Original search string, when applicable.

        """
        try:
            if not self._initialized:
                # No connection yet — we cannot log. Silently drop.
                return
            self.conn.execute(
                """
                INSERT INTO memory_access_log (
                    id, memory_id, access_type, query_text, timestamp
                )
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                [uuid7().hex, memory_id, access_type, query_text],
            )
        except Exception:
            # Instrumentation must NEVER break the read path.
            logger.debug("memory_access_log write failed", exc_info=True)

    def close(self) -> None:
        """Close adapter connections (sync version for compatibility)."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            task = loop.create_task(self.aclose())

            def _consume_result(future: asyncio.Future[t.Any]) -> None:
                try:
                    future.result()
                except asyncio.CancelledError:
                    # Task was cancelled during shutdown, which is expected
                    pass
                except Exception:
                    # Log other exceptions if needed
                    logger.debug(
                        "Exception in ReflectionDatabaseAdapterOneiric close task",
                        exc_info=True,
                    )

            task.add_done_callback(_consume_result)
        else:
            asyncio.run(self.aclose())

    async def aclose(self) -> None:
        """Close adapter connections (async)."""
        # Close query cache properly BEFORE closing connection (Phase 1: Query Cache - Phase 6 fix)
        # This prevents race conditions by clearing cache while connection is still alive
        if self._query_cache:
            with suppress(Exception):
                await self._query_cache.invalidate()  # Clear cache
                await asyncio.sleep(0.1)  # Phase 6: Wait for pending operations
            self._query_cache = None

        # Now close the connection
        self._release_connection()

        self._cache_hits = 0
        self._cache_misses = 0

        self._initialized = False

    def _release_connection(self) -> None:
        """Release this adapter's DuckDB connection.

        Synchronous, and separated from :meth:`aclose` so the finalizer
        can call it without an event loop -- ``aclose`` awaits the query
        cache's invalidation, which a destructor cannot do.

        The shared connection cache owns the underlying connection, and
        several adapters can share one. Releasing through the cache's
        reference count is what keeps a sibling adapter from being left
        holding a closed connection.
        """
        if not self.conn:
            return

        cached = None
        if self.db_path != ":memory:":
            cache_key = str(Path(self.db_path).resolve())
            cached = _typed_connection_cache.get(cache_key)
            if cached is not None and cached.conn is self.conn:
                cached.release()
        if cached is None or cached.conn is not self.conn:
            with suppress(Exception):
                self.conn.close()
        self.conn = None

    def __del__(self) -> None:
        """Release the connection when the adapter is collected.

        DuckDB creates its TaskScheduler worker threads **eagerly, at
        connect() time** -- 39 native threads per file-backed connection
        on this host -- and the shared connection cache holds the
        connection until the last adapter using it closes. An adapter
        that is dropped without being closed therefore pins its
        connection, its cache entry, and those threads for the life of
        the process.

        A test run opens one database per test, because every test gets
        its own tmp path, so a suite that never closes its adapters
        leaks a connection *per test*. That put the process past the
        2,784-thread per-user ceiling on this host, and every later test
        that started a thread then failed with ``RuntimeError: can't
        start new thread`` -- in tests that had nothing to do with
        DuckDB.

        This is the backstop for a caller who forgets to close, not a
        substitute for an explicit close. An adapter that is still
        referenced -- registered in the DI container, or held by a
        caller -- is not collected, so its connection stays open, which
        is exactly right: a shared connection must not be closed out
        from under the other adapters using it.
        """
        # A finalizer must never raise: an exception here is swallowed by the
        # interpreter and the connection is lost anyway.
        with suppress(Exception):
            self._release_connection()

    async def initialize(self) -> None:
        """Initialize DuckDB connection and create tables if needed."""
        if self._initialized:
            return

        if not DUCKDB_AVAILABLE:
            msg = "DuckDB not available. Install with: uv add duckdb"
            raise ImportError(msg)

        # :memory: databases are real DuckDB databases (each connection has its
        # own private in-memory store); we still need to call _open_duckdb_connection()
        # to get a usable self.conn. The earlier early-return was the root cause
        # of `'NoneType' object has no attribute 'execute'` in tests using temp_db.
        # For file-backed databases, ensure the parent dir exists.
        if self.db_path != ":memory:":
            db_dir = Path(self.db_path).parent
            db_dir.mkdir(parents=True, exist_ok=True)

        # Remove stale/empty database file that DuckDB cannot open.
        # NamedTemporaryFile (and similar) may create a zero-byte file at the
        # target path; DuckDB treats an existing but empty file as an invalid
        # database.  Deleting it lets DuckDB create a fresh one.
        db_file = Path(self.db_path)
        if db_file.exists() and db_file.stat().st_size == 0:
            db_file.unlink()

        # Connect to DuckDB database
        # Use consistent config to avoid "different configuration" errors when
        # other parts of the codebase (e.g., legacy ReflectionDatabase) have
        # already opened the same database file with allow_unsigned_extensions.
        # Reuse an existing connection if one is already open for this database
        # path so that session-local objects (like HNSW indexes) are visible to
        # all adapter instances sharing the file. :memory: databases are never
        # cached because each duckdb.connect() creates a unique in-memory
        # database that must not be shared.
        self.conn = self._open_duckdb_connection()

        # Enable vector extension if available
        with suppress(Exception):
            self.conn.execute("INSTALL 'httpfs';")
            self.conn.execute("LOAD 'httpfs';")

        # Enable vector extension if available
        with suppress(Exception):
            self.conn.execute("INSTALL 'httpfs';")
            self.conn.execute("LOAD 'httpfs';")

        # Take the vector width from the live schema *before* the tables
        # are created. An existing table keeps the width it was created
        # with -- DuckDB cannot widen a fixed-size ARRAY column -- so any
        # table created now has to use the same width as the ones that
        # are already there.
        self._adopt_live_embedding_width()

        # Create tables if they don't exist
        self._create_tables()

        # Initialize query cache (Phase 1: Query Cache). Substrate-adoption
        # cleanup: QueryCacheManager was deleted; the substrate's
        # MemoryCacheAdapter is wrapped in TrackedCacheAdapter to add the
        # hit-rate observability surface that operators depended on
        # (1000-entry cap, 7-day default TTL — the historical L1/L2 budget
        # consolidated onto a single in-process adapter).
        self._query_cache = TrackedCacheAdapter(
            MemoryCacheSettings(max_entries=1000, default_ttl=7 * 86400.0)
        )

        # Initialize category evolution engine (Phase 5)
        self._category_engine = CategoryEvolutionEngine(
            db_adapter=self,
            enable_fingerprint_prefilter=True,
        )
        await self._category_engine.initialize()

        self._initialized = True

    def _open_duckdb_connection(self) -> t.Any:
        """Return a live DuckDB connection, reusing a cache entry when possible.

        For file-based paths, the module-level ``_typed_connection_cache`` may
        already hold a live connection (e.g. another adapter instance opened
        the same file). Reusing it keeps session-local objects like HNSW
        indexes visible across adapters. :memory: databases are never cached
        because each ``duckdb.connect()`` produces a unique in-memory instance.

        If a fresh connect fails because of a stale ``.wal`` sidecar, the
        sidecar is purged and the connect is retried once. Any uncommitted
        writes are already lost in that case; a successful retry yields a
        consistent database.
        """
        if self.db_path != ":memory:":
            cache_key = str(Path(self.db_path).resolve())
            cached = _typed_connection_cache.get(cache_key)
            if cached is not None:
                try:
                    # Verify the connection is still alive
                    cached.conn.execute("SELECT 1")
                    cached.ref_count += 1
                    return cached.conn
                except duckdb.Error, OSError:
                    # Stale connection; remove and create a fresh one
                    cached.release()
                    _typed_connection_cache.pop(cache_key, None)

        # open_healthy_duckdb probes the instance after connecting and
        # discards a poisoned WAL sidecar, reopening at the last good
        # checkpoint. A poisoned WAL does not make the connect fail -- it
        # leaves the instance invalid on arrival -- so the recovery has to
        # happen here rather than in an except branch.
        conn = open_healthy_duckdb(
            self.db_path,
            config={"allow_unsigned_extensions": True},
        )

        # Only cache file-based connections, not :memory:
        if self.db_path != ":memory:":
            cache_key = str(Path(self.db_path).resolve())
            _typed_connection_cache[cache_key] = _CachedConnection(conn, cache_key)

        return conn

    def _create_tables(self) -> None:
        """Create database tables if they don't exist."""
        # ========================================================================
        # v2 SCHEMA (Phase 0 v2 rewire) — Memori-inspired global tables.
        # Runs the v2 schema DDL first so the conversations_v2 /
        # reflections_v2 tables exist with the v2 column set. The legacy
        # CREATE TABLE IF NOT EXISTS below is then a no-op for conversations_v2.
        # ========================================================================
        self._create_v2_schema()

        # Create conversations table
        self.conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {self._table("conversations")} (
                id VARCHAR PRIMARY KEY,
                content TEXT NOT NULL,
                metadata JSON,
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL,
                embedding FLOAT[{self.embedding_dim}]
            )
            """
        )

        # Create reflections table with insight support.
        # v2/legacy hybrid alignment (2026-06-26 plan, Task 1, direction (a)):
        # the legacy CREATE TABLE block MUST include every v2 column referenced
        # by store_reflection and search_reflections, and the
        # index build below. Earlier this block only carried the legacy column
        # subset, which left ``reflections_v2`` missing ``timestamp`` /
        # ``memory_tier`` / ``category`` whenever the malformed
        # v2 schema split skipped the v2 CREATE TABLE — every index
        # and INSERT that touched a v2 column then failed with BinderException.
        # By making the legacy block a complete superset of the v2 column
        # set, either schema-source path produces a compatible table.
        self.conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {self._table("reflections")} (
                id VARCHAR PRIMARY KEY,
                conversation_id VARCHAR,
                content TEXT NOT NULL,
                embedding FLOAT[{self.embedding_dim}],

                -- Memori-inspired v2 columns (mirrors schema_v2.reflections_v2)
                category TEXT NOT NULL DEFAULT 'context',
                subcategory TEXT,
                importance_score REAL DEFAULT 0.5,
                memory_tier TEXT DEFAULT 'long_term',
                tags TEXT[],
                related_entities TEXT[],
                namespace TEXT DEFAULT 'default',
                project TEXT,
                access_count INTEGER DEFAULT 0,
                last_accessed TIMESTAMP,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

                -- Legacy compatibility columns (used by store_reflection /
                -- search_reflections reads)
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                metadata JSON,

                fingerprint BLOB,

                -- Provenance columns (Track C of serverless-tiering plan,
                -- 2026-09-25). Populated by store_reflection when callers pass
                -- ``source_session_id`` / ``source_artifact_uri`` (or when the
                -- caller has previously encoded provenance as a
                -- ``provenance:<json>`` tag, which the impl auto-extracts).
                -- Both columns are NULLABLE: legacy reflections predate the
                -- encoding; the backfill script populates them in bulk.
                source_session_id TEXT,
                source_artifact_uri TEXT,

                FOREIGN KEY (conversation_id) REFERENCES {self._table("conversations")}(id)
            )
            """
        )

        # Create indices for faster search.
        # v2 rewire: ``conversations_v2`` uses ``timestamp`` not
        # ``created_at``, so we pick the column that actually exists.
        conv_idx_col = (
            "timestamp"
            if self._table("conversations") == "conversations_v2"
            else "created_at"
        )
        refl_idx_col = (
            "timestamp"
            if self._table("reflections") == "reflections_v2"
            else "created_at"
        )
        self.conn.execute(
            f"CREATE INDEX IF NOT EXISTS {self._index('conv_created')} ON {self._table('conversations')}({conv_idx_col})"
        )
        self.conn.execute(
            f"CREATE INDEX IF NOT EXISTS {self._index('refl_created')} ON {self._table('reflections')}({refl_idx_col})"
        )

        # Track C (2026-09-25): index for the new search_by_source_session
        # MCP tool. Wrapped in suppress so an older DB missing the column
        # does not abort the whole migration. The companion ADD COLUMN
        # statements above run first; by the time this fires the column is
        # guaranteed to exist on every fresh DB, but existing pre-Track-C
        # databases also see the column added by the ALTER above.
        with suppress(Exception):
            self.conn.execute(
                f"CREATE INDEX IF NOT EXISTS {self._index('refl_source_session')}"
                f" ON {self._table('reflections')}(source_session_id)"
            )

        # ========================================================================
        # MIGRATION: Add insight columns to existing reflections tables
        # ========================================================================
        # This migration ensures existing databases get the new insight columns
        # We use ALTER TABLE IF NOT EXISTS pattern (DuckDB-safe)
        # Each migration statement is followed by a ROLLBACK inside its own
        # suppress block: DuckDB marks the transaction aborted on any failed
        # statement, and without ROLLBACK every subsequent statement in
        # _create_tables errors with "Current transaction is aborted".

        def _safe_alter(sql: str) -> None:
            with suppress(Exception):
                self.conn.execute(sql)
            with suppress(Exception):
                self.conn.execute("ROLLBACK")

        # v2 legacy compatibility columns
        _safe_alter(
            f"ALTER TABLE {self._table('reflections')} ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
        )
        _safe_alter(
            f"ALTER TABLE {self._table('reflections')} ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP"
        )

        # Track C provenance columns (2026-09-25). Idempotent: existing
        # databases get the new NULLABLE columns without breaking legacy
        # rows. The companion backfill script
        # (scripts/backfill_reflection_provenance.py) populates them.
        _safe_alter(
            f"ALTER TABLE {self._table('reflections')} ADD COLUMN IF NOT EXISTS source_session_id TEXT"
        )
        _safe_alter(
            f"ALTER TABLE {self._table('reflections')} ADD COLUMN IF NOT EXISTS source_artifact_uri TEXT"
        )

        # REWRITTEN QUERIES TABLE (Phase 2: Query Rewriting)
        # ========================================================================
        # Tracks query rewrites for performance analysis and cache optimization

        # Create rewritten queries table
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS rewritten_queries (
                id TEXT PRIMARY KEY,
                original_query TEXT NOT NULL,
                rewritten_query TEXT NOT NULL,
                llm_provider TEXT,
                confidence_score FLOAT,
                context_snapshot TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                used_count INTEGER DEFAULT 1,
                effective BOOLEAN DEFAULT TRUE
            )
            """
        )

        # Create indexes for rewritten queries
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_rewritten_queries_created ON rewritten_queries(created_at)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_rewritten_queries_original ON rewritten_queries(original_query)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_rewritten_queries_effective ON rewritten_queries(effective)"
        )

        # ========================================================================
        # N-GRAM FINGERPRINTING (Phase 4: Duplicate Detection)
        # ========================================================================
        # Adds MinHash fingerprint columns to enable duplicate and near-duplicate detection

        # Add fingerprint column to conversations table
        with suppress(Exception):
            self.conn.execute(
                f"ALTER TABLE {self._table('conversations')} ADD COLUMN IF NOT EXISTS fingerprint BLOB"
            )

        # Add fingerprint column to reflections table
        with suppress(Exception):
            self.conn.execute(
                f"ALTER TABLE {self._table('reflections')} ADD COLUMN IF NOT EXISTS fingerprint BLOB"
            )

        # Create fingerprint index table for efficient duplicate detection
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS content_fingerprints (
                id TEXT PRIMARY KEY,
                content_type TEXT NOT NULL,
                fingerprint BLOB NOT NULL,
                content_id TEXT NOT NULL,
                collection_name TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(content_type, content_id, collection_name)
            )
            """
        )

        # Create indexes for fingerprint operations
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_fingerprints_type ON content_fingerprints(content_type)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_fingerprints_collection ON content_fingerprints(collection_name)"
        )

        # ========================================================================
        # CATEGORY EVOLUTION (Phase 5: Intelligent Subcategory Organization)
        # ========================================================================
        # Persistent storage for evolved subcategories with clustering metadata

        # Create subcategories table
        self.conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS memory_subcategories (
                id TEXT PRIMARY KEY,
                parent_category TEXT NOT NULL,
                name TEXT NOT NULL,
                keywords TEXT[],
                centroid FLOAT[{self.embedding_dim}],
                centroid_fingerprint BLOB,
                memory_count INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(parent_category, name)
            )
            """
        )

        # Add subcategory column to existing tables (if not exists)
        with suppress(Exception):
            self.conn.execute(
                f"ALTER TABLE {self._table('conversations')} ADD COLUMN IF NOT EXISTS subcategory TEXT"
            )

        with suppress(Exception):
            self.conn.execute(
                f"ALTER TABLE {self._table('reflections')} ADD COLUMN IF NOT EXISTS subcategory TEXT"
            )

        # Create indexes for category operations
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_subcategories_parent ON memory_subcategories(parent_category)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_subcategories_count ON memory_subcategories(memory_count)"
        )
        self.conn.execute(
            f"CREATE INDEX IF NOT EXISTS idx_conversations_subcategory ON {self._table('conversations')}(subcategory)"
        )
        self.conn.execute(
            f"CREATE INDEX IF NOT EXISTS idx_reflections_subcategory ON {self._table('reflections')}(subcategory)"
        )

        # Add temporal tracking fields to memory_subcategories (for decay)
        with suppress(Exception):
            self.conn.execute(
                "ALTER TABLE memory_subcategories ADD COLUMN IF NOT EXISTS last_accessed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
            )
        with suppress(Exception):
            self.conn.execute(
                "ALTER TABLE memory_subcategories ADD COLUMN IF NOT EXISTS access_count INTEGER DEFAULT 0"
            )

        # ========================================================================
        # CATEGORY EVOLUTION SNAPSHOTS (Phase 5: Temporal Decay)
        # ========================================================================
        # Tracks evolution history and quality metrics over time

        # Create evolution snapshots table
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS category_evolution_snapshots (
                id TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                before_subcategory_count INTEGER NOT NULL,
                before_silhouette REAL,
                before_total_memories INTEGER NOT NULL,
                after_subcategory_count INTEGER NOT NULL,
                after_silhouette REAL,
                after_total_memories INTEGER NOT NULL,
                decayed_count INTEGER DEFAULT 0,
                archived_count INTEGER DEFAULT 0,
                bytes_freed INTEGER DEFAULT 0,
                evolution_duration_ms REAL NOT NULL,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Create archived subcategories table (for decayed subcategories)
        self.conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS archived_subcategories (
                id TEXT PRIMARY KEY,
                parent_category TEXT NOT NULL,
                name TEXT NOT NULL,
                keywords TEXT[],
                centroid FLOAT[{self.embedding_dim}],
                centroid_fingerprint BLOB,
                memory_count INTEGER DEFAULT 0,
                created_at TIMESTAMP NOT NULL,
                updated_at TIMESTAMP NOT NULL,
                last_accessed_at TIMESTAMP NOT NULL,
                access_count INTEGER DEFAULT 0,
                archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                archive_reason TEXT NOT NULL
            )
            """
        )

        # Create indexes for evolution tracking
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_evolution_snapshots_category ON category_evolution_snapshots(category)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_evolution_snapshots_timestamp ON category_evolution_snapshots(timestamp)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_archived_subcategories_parent ON archived_subcategories(parent_category)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_archived_subcategories_archived_at ON archived_subcategories(archived_at)"
        )

        # ========================================================================
        # USAGE ANALYTICS (Phase 5: Adaptive Results)
        # ========================================================================
        # Tracks user interactions for personalized ranking and adaptive thresholds

        # Create result interactions table
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS result_interactions (
                id TEXT PRIMARY KEY,
                query TEXT NOT NULL,
                result_id TEXT NOT NULL,
                result_type TEXT NOT NULL,
                position INTEGER NOT NULL,
                similarity_score REAL NOT NULL,
                clicked BOOLEAN NOT NULL,
                dwell_time_ms INTEGER,
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                session_id TEXT
            )
            """
        )

        # Create indexes for analytics queries
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_interactions_query ON result_interactions(query)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_interactions_result_id ON result_interactions(result_id)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_interactions_timestamp ON result_interactions(timestamp)"
        )
        self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_interactions_clicked ON result_interactions(clicked)"
        )

        # Create aggregated usage metrics table (materialized view cache)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS usage_metrics_summary (
                id TEXT PRIMARY KEY,
                total_interactions INTEGER DEFAULT 0,
                click_through_rate REAL DEFAULT 0.0,
                avg_dwell_time_ms REAL DEFAULT 0.0,
                avg_position_clicked REAL DEFAULT 0.0,
                type_preference JSON,
                success_threshold REAL DEFAULT 0.7,
                last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Create HNSW indexes for fast vector similarity search (requires VSS extension)
        self._create_hnsw_indexes()

    def _create_v2_schema(self) -> None:
        """Run the v2 DDL (``schema_v2_sql()``) against the current connection.

        Executes the multi-statement v2 SQL string. DuckDB's ``execute()`` is
        statement-atomic but accepts multi-statement strings separated by
        semicolons; we iterate to keep error messages readable and to
        continue past benign ``IF NOT EXISTS``-style no-ops.

        The v2 schema is global (not collection-scoped), so it is created
        once per database file and shared by every adapter instance.
        """
        ensure_source_type_vocabulary(
            self.conn, "pax_session", embedding_dim=self.embedding_dim
        )
        statements = [
            stmt.strip()
            for stmt in schema_v2_sql(self.embedding_dim).split(";")
            if stmt.strip()
        ]
        for stmt in statements:
            try:
                self.conn.execute(stmt)
            except duckdb.Error as e:
                logger.debug("v2 schema statement skipped: %s", e)
                # DuckDB marks the transaction aborted on any failed DDL.
                # Roll back so subsequent statements can still execute.
                with suppress(duckdb.Error):
                    self.conn.execute("ROLLBACK")

    def _create_hnsw_indexes(self) -> None:
        """Create HNSW indexes for fast vector similarity search.

        HNSW (Hierarchical Navigable Small World) indexes provide O(log n) search
        performance compared to O(n) for linear scan with array_cosine_similarity.
        Requires DuckDB VSS extension to be installed and loaded.

        Falls back gracefully if VSS extension is not available.
        """
        if not self.settings.enable_hnsw_index:
            logger.debug("HNSW indexing disabled in settings")
            self._hnsw_available = False
            return

        try:
            # Try to install and load VSS extension
            self.conn.execute("INSTALL 'vss';")
            self.conn.execute("LOAD 'vss';")
            logger.info("VSS extension loaded successfully")
        except (duckdb.Error, ImportError, OSError) as e:
            logger.warning(
                f"VSS extension not available, HNSW indexing disabled: {e}. "
                "Vector search will use array_cosine_similarity (slower)."
            )
            self._hnsw_available = False
            return

        try:
            # Enable experimental persistence for HNSW indexes on disk databases
            # HNSW indexes require this flag to work with persistent (disk-based) databases
            self.conn.execute("SET hnsw_enable_experimental_persistence=true")
            logger.debug(
                "Enabled HNSW experimental persistence for disk-based database"
            )

            # Create HNSW index for conversations table
            self.conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS {self._index("conv_embeddings_hnsw")}
                ON {self._table("conversations")}
                USING HNSW (embedding)
                WITH (
                    metric = '{self.settings.distance_metric}',
                    M = {self.settings.hnsw_m},
                    ef_construction = {self.settings.hnsw_ef_construction}
                )
                """
            )
            logger.info(
                f"Created HNSW index for {self._table('conversations')} embeddings "
                f"(M={self.settings.hnsw_m}, ef_construction={self.settings.hnsw_ef_construction})"
            )

            # Create HNSW index for reflections table
            self.conn.execute(
                f"""
                CREATE INDEX IF NOT EXISTS {self._index("refl_embeddings_hnsw")}
                ON {self._table("reflections")}
                USING HNSW (embedding)
                WITH (
                    metric = '{self.settings.distance_metric}',
                    M = {self.settings.hnsw_m},
                    ef_construction = {self.settings.hnsw_ef_construction}
                )
                """
            )
            logger.info(
                f"Created HNSW index for {self._table('reflections')} embeddings "
                f"(M={self.settings.hnsw_m}, ef_construction={self.settings.hnsw_ef_construction})"
            )
            self._hnsw_available = True

            # Force checkpoint so that HNSW indexes are persisted and visible
            # to other connections sharing the same database file.
            try:
                self.conn.execute("CHECKPOINT")
                logger.debug("Database checkpointed after HNSW index creation")
            except (duckdb.Error, OSError) as ckpt_err:
                logger.debug(f"Checkpoint after HNSW creation skipped: {ckpt_err}")

        except (duckdb.Error, OSError) as e:
            self._hnsw_available = False
            logger.warning(
                f"Failed to create HNSW indexes: {e}. Falling back to array_cosine_similarity."
            )

    async def _init_embedding_model(self) -> None:
        """Initialize embedding model.

        After migration to HTTP: no local model loading needed.
        HTTP providers (llama-server) are called directly.
        Kept as no-op for backward compatibility.
        """
        # HTTP embedding is stateless — no initialization needed

    async def _generate_embedding(self, text: str) -> list[float]:
        """Generate embedding for text via the HTTP provider chain.

        Delegates to generate_embedding() from embeddings.py. HTTP providers
        return pre-normalized vectors, so no mean-pooling or normalization is
        needed.

        The returned vector width is validated against ``embedding_dim``
        before it leaves this method. A missing vector or a wrong-width one
        raises ``ValueError``: the write boundary must not store an
        embedding-less row. Cache is handled by generate_embedding()'s
        thread-safe dict cache.
        """
        # Import here to avoid circular imports
        from session_buddy.reflection.embeddings import (
            generate_embedding as http_generate_embedding,
        )

        try:
            # Ask for the width the *column* has, not the canonical one:
            # the schema is the authority on what fits, and it can differ
            # from the constant while a database is being migrated.
            embedding = await http_generate_embedding(text, self.embedding_dim)
        except Exception as exc:
            logger.exception("HTTP embedding failed")
            msg = (
                "Embedding generation failed; refusing to store an "
                f"embedding-less row (required width {self.embedding_dim})"
            )
            raise ValueError(msg) from exc

        return coerce_embedding(embedding, self.embedding_dim)

    def _adopt_live_embedding_width(self) -> None:
        """Take the vector width from the live schema when it has one.

        The DuckDB embedding columns are fixed-size ARRAY columns, and
        DuckDB cannot widen one in place. So a database written by an
        older build keeps its old width, and the canonical constant is
        only what a *new* database is created with.

        Reading the width back from the catalog makes the two agree
        whichever way they differ: the chain is asked for a vector of
        the width the column actually has, and the width gate compares
        against that. A database mid-migration therefore keeps working
        instead of failing every vector write.

        The query is scoped to ``current_database()`` because
        ``duckdb_columns()`` spans every database attached to the
        connection, and an attached database's rows come *first* in
        catalog order. Without the scope, a connection with another
        database attached would read that database's width -- and adopt
        it.
        """
        try:
            row = self.conn.execute(
                "SELECT data_type FROM duckdb_columns() "
                "WHERE database_name = current_database() "
                "AND table_name = 'reflections_v2' "
                "AND column_name = 'embedding'"
            ).fetchone()
        except Exception:
            logger.debug("Could not read the live embedding width", exc_info=True)
            return
        if not row:
            return
        match = re.fullmatch(r"FLOAT\[(\d+)\]", str(row[0]))
        if match is None:
            return
        live = int(match.group(1))
        if live == self.embedding_dim:
            return
        logger.warning(
            "The reflection database holds FLOAT[%d] embedding columns but "
            "the canonical width is %d; using the live width. Migrate the "
            "database to the canonical width with "
            "scripts/migrate_embedding_dim.py.",
            live,
            self.embedding_dim,
        )
        self.embedding_dim = live

    def _quantize_embedding(self, embedding: list[float]) -> list[int] | None:
        """Quantize embedding from float32 to uint8 for 4x memory compression.

        Uses global calibration data (min/max across all embeddings)
        to ensure consistent quantization across the dataset.

        Args:
            embedding: Float32 embedding vector (canonical dimensions)

        Returns:
            Quantized embedding as uint8 values [0-255], or None if quantization disabled
        """
        if not self.settings.enable_quantization:
            return None

        # Get global calibration data
        calibration_data = self._get_calibration_data()
        if not calibration_data:
            logger.warning("Quantization enabled but no calibration data available")
            return None

        min_vals, max_vals = calibration_data

        # Convert to numpy array for efficient computation
        arr = np.array(embedding, dtype=np.float32)

        # Avoid division by zero
        range_vals = max_vals - min_vals
        range_vals = np.where(range_vals == 0, 1.0, range_vals)  # Prevent div/0

        # Scale to [0, 255] and convert to uint8
        quantized = np.clip(((arr - min_vals) / range_vals) * 255, 0, 255).astype(
            np.uint8
        )

        result: list[int] = quantized.tolist()
        return result  # canonical-width uint8 values

    def _dequantize_embedding(self, quantized: list[int]) -> list[float] | None:
        """Dequantize embedding from uint8 back to float32.

        Args:
            quantized: Quantized uint8 embedding vector

        Returns:
            Dequantized float32 embedding vector, or None if quantization disabled
        """
        if not self.settings.enable_quantization or not quantized:
            return None

        # Get global calibration data
        calibration_data = self._get_calibration_data()
        if not calibration_data:
            return None

        min_vals, max_vals = calibration_data

        # Convert to numpy arrays
        quantized_arr = np.array(quantized, dtype=np.uint8)
        min_vals_arr = np.array(min_vals, dtype=np.float32)
        max_vals_arr = np.array(max_vals, dtype=np.float32)

        # Calculate range
        range_vals = max_vals_arr - min_vals_arr

        # Dequantize: scale back from [0, 255] to original range
        dequantized = (
            quantized_arr.astype(np.float32) / 255.0 * range_vals + min_vals_arr
        )

        result: list[float] = dequantized.tolist()
        return result

    def _get_calibration_data(
        self,
    ) -> tuple[np.ndarray, np.ndarray] | None:
        """Get global calibration data (min/max across all embeddings).

        Returns:
            Tuple of (min_values, max_values) as numpy arrays, or None if unavailable

        Note:
            This implementation uses fixed calibration data for simplicity.
            In production, you would compute this from all embeddings in the database.
        """
        if not hasattr(self, "_calibration_min"):
            # Fixed calibration data for the configured embedding model.
            #
            # These values must be re-derived whenever the embedding model
            # changes -- they are a property of the model's output
            # distribution, not a constant. The width must also match the
            # provider's vector width, or the broadcast in
            # _quantize_embedding raises on shape mismatch.
            #
            # Measured against the served Qwen3-8B embeddings (4096-dim,
            # L2-normalised): component magnitudes run to ~0.55 in the tail
            # with a median of ~0.003. Scalar quantisation maps this range
            # onto 256 levels, so a range that clips the tail loses more
            # cosine similarity than a wider range costs in step size.
            # Measured minimum cosine similarity over sampled embeddings:
            #   +/-0.15 -> 0.893 (below the 0.95 accuracy threshold)
            #   +/-0.25 -> 0.951
            #   +/-0.50 -> 0.988
            #   +/-1.00 -> 0.959
            # See _update_calibration_data for the data-derived alternative.
            self._calibration_min: np.ndarray = np.full(
                (self.embedding_dim,), -0.5, dtype=np.float32
            )
            self._calibration_max: np.ndarray = np.full(
                (self.embedding_dim,), 0.5, dtype=np.float32
            )

        return self._calibration_min, self._calibration_max

    def _update_calibration_data(self, all_embeddings: list[list[float]]) -> None:
        """Update calibration data from all embeddings in the database.

        Args:
            all_embeddings: List of all embedding vectors in the database
        """
        if not all_embeddings:
            return

        # Stack all embeddings and compute min/max per dimension
        stacked = np.array(all_embeddings, dtype=np.float32)  # Shape: [N, D]

        # Compute min/max across all embeddings for each dimension
        self._calibration_min = np.min(stacked, axis=0)  # Shape: [D]
        self._calibration_max = np.max(stacked, axis=0)  # Shape: [D]

        logger.debug(f"Updated calibration data from {len(all_embeddings)} embeddings")

    def _generate_id(self, content: str) -> str:
        """Generate deterministic ID from content."""
        content_bytes = content.encode("utf-8")
        hash_obj = hashlib.sha256(content_bytes)
        return hash_obj.hexdigest()[:16]

    def _check_for_duplicates(
        self,
        fingerprint: MinHashSignature,
        content_type: t.Literal["conversation", "reflection"],
        threshold: float = 0.85,
    ) -> list[dict[str, t.Any]]:
        """Check for duplicate or near-duplicate content using MinHash similarity.

        Args:
            fingerprint: MinHash signature to compare against
            content_type: Either "conversation" or "reflection"
            threshold: Minimum Jaccard similarity to consider a duplicate (default 0.85)

        Returns:
            List of duplicate records with similarity scores

        """
        table_name = self._table(f"{content_type}s")

        # Get all fingerprints from the table
        result = self.conn.execute(
            f"""
            SELECT id, content, fingerprint FROM {table_name}
            WHERE fingerprint IS NOT NULL
            """
        ).fetchall()

        duplicates: list[dict[str, t.Any]] = []

        for row in result:
            existing_id = row[0]
            existing_content = row[1]
            existing_fingerprint_bytes = row[2]

            if not existing_fingerprint_bytes:
                continue

            try:
                # Reconstruct MinHash signature from bytes
                existing_fingerprint = MinHashSignature.from_bytes(
                    existing_fingerprint_bytes
                )

                # Estimate Jaccard similarity
                similarity = fingerprint.estimate_jaccard_similarity(
                    existing_fingerprint
                )

                if similarity >= threshold:
                    duplicates.append(
                        {
                            "id": existing_id,
                            "content": existing_content,
                            "similarity": similarity,
                            "content_type": content_type,
                        }
                    )
            except Exception:
                logger.exception("Error comparing fingerprints")
                continue

        # Sort by similarity (highest first)
        duplicates.sort(key=itemgetter("similarity"), reverse=True)
        return duplicates

    async def store_conversation(
        self,
        content: str,
        metadata: dict[str, t.Any] | None = None,
        deduplicate: bool = False,
        dedup_threshold: float = 0.85,
        *,
        source_type: str | None = None,
        turn_parent_id: str | None = None,
        causal_parent_id: str | None = None,
        category: str | None = None,
        memory_tier: str | None = None,
        conversation_id: str | None = None,
    ) -> str:
        """Store a conversation in the database.

        v2 rewire (Phase 0): writes go to ``conversations_v2`` (the global
        Memori-style table) instead of the legacy
        ``{collection}_conversations`` collection table. Content and
        metadata are redacted via :mod:`session_buddy.ingesters.redaction`
        before insertion. Provenance/lineage kwargs (``source_type``,
        ``turn_parent_id``, ``causal_parent_id``) are persisted as their
        own columns so transcript ingesters and Conscious-Agent write
        paths can reconstruct the chain.

        Args:
            content: Conversation content
            metadata: Optional metadata (allowlist-filtered on write)
            deduplicate: If True, check for duplicates before storing (Phase 4).
                Note: the duplicate check is over the v2 table — pre-v2
                duplicates are invisible.
            dedup_threshold: Minimum Jaccard similarity (0.0 to 1.0)
            source_type: Provenance tag (``claude_code`` | ``crackerjack``
                | ``mahavishnu_workflow`` | ``manual`` | ``migration``
                | ``pax_session``).
                Subject to the ``source_type_check`` CHECK constraint.
            turn_parent_id: ID of the parent turn in a transcript chain.
            causal_parent_id: ID of the parent that caused this memory.
            category: Memori-inspired category (``facts`` | ``preferences``
                | ``skills`` | ``rules`` | ``context`` | ``claude_turn``).
                Defaults to ``context`` for backward compatibility.
            memory_tier: Storage tier (``working`` | ``short_term`` |
                ``long_term``). Defaults to ``long_term``.
            conversation_id: Explicit canonical ID to store under. Used by corpus
                feeders that must preserve the dataset's expected ids; when
                omitted the ID is derived from content as before.

        Returns:
            Conversation ID (existing ID if duplicate found and deduplicate=True)

        Raises:
            ValueError: When embeddings are enabled and no valid vector of
                the column's width can be generated. The row is not written.
                With ``enable_embeddings=False`` the row is stored with a
                NULL embedding as an explicit configuration mode.

        """
        if not self._initialized:
            await self.initialize()

        # Redact content + metadata BEFORE any duplicate check or write so
        # secrets never reach the on-disk store. The redaction module is
        # idempotent and dependency-free.
        try:
            redacted_content = redact(content)
            redacted_metadata = redact_metadata(
                dict(metadata or {}), set(ALLOWED_METADATA_KEYS)
            )
        except RedactionSizeError:
            # Re-raise with a clearer error — 64KB+ conversation content is
            # a configuration error, not a transient one.
            msg = (
                "store_conversation rejected oversized payload "
                f"(> {65536} bytes); split the content or raise MAX_REDACTION_BYTES."
            )
            raise ValueError(msg) from None

        # Generate MinHash fingerprint for duplicate detection (Phase 4)
        fingerprint = MinHashSignature.from_text(redacted_content)

        # Check for duplicates if deduplication is enabled
        if deduplicate:
            duplicates = self._check_for_duplicates(
                fingerprint, "conversation", threshold=dedup_threshold
            )
            if duplicates:
                logger.info(
                    f"Found {len(duplicates)} duplicate(s) with similarity >= {dedup_threshold:.2f}. "
                    f"Returning existing ID: {duplicates[0]['id']}"
                )
                existing_id: str = duplicates[0]["id"]
                return existing_id  # Return ID of most similar duplicate

        if conversation_id is not None:
            conv_id = conversation_id.strip()
            if not conv_id:
                raise ValueError("conversation_id must be a non-empty string")
        else:
            conv_id = self._generate_id(redacted_content)
            if not deduplicate:
                existing_row = self.conn.execute(
                    f"""
                    SELECT 1
                    FROM {self._table("conversations")}
                    WHERE id = ?
                    LIMIT 1
                    """,
                    [conv_id],
                ).fetchone()
                if existing_row:
                    conv_id = uuid7().hex
        now = datetime.now(UTC)
        metadata_json = json.dumps(redacted_metadata)
        # Extract the project from the (redacted) metadata dict; v2 has a
        # dedicated ``project`` column that callers expect to be filterable.
        project_value = (
            str(redacted_metadata["project"])
            if isinstance(redacted_metadata.get("project"), (str, int, float))
            else None
        )

        # Generate embedding if enabled. A missing or wrong-width vector
        # raises here, before any row is written: no degraded row is stored.
        embedding: list[float] | None = None
        if self.settings.enable_embeddings:
            embedding = coerce_embedding(
                await self._generate_embedding(redacted_content), self.embedding_dim
            )

        # Convert MinHash fingerprint to bytes for storage
        fingerprint_bytes = fingerprint.to_bytes()

        # v2 rewire: write to conversations_v2 with the new column set.
        # We keep ``fingerprint`` (DuckDB stores BLOB as BLOB) for backward
        # compatibility with the duplicate-detection path.
        self.conn.execute(
            f"""
            INSERT INTO {self._table("conversations")}
            (
                id, content, embedding, category, subcategory, importance_score,
                memory_tier, project, namespace, session_id, user_id,
                searchable_content, reasoning, metadata, source_type,
                turn_parent_id, causal_parent_id, timestamp, fingerprint
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                content = excluded.content,
                embedding = excluded.embedding,
                category = excluded.category,
                subcategory = excluded.subcategory,
                importance_score = excluded.importance_score,
                memory_tier = excluded.memory_tier,
                project = excluded.project,
                namespace = excluded.namespace,
                session_id = excluded.session_id,
                user_id = excluded.user_id,
                searchable_content = excluded.searchable_content,
                reasoning = excluded.reasoning,
                metadata = excluded.metadata,
                source_type = excluded.source_type,
                turn_parent_id = excluded.turn_parent_id,
                causal_parent_id = excluded.causal_parent_id,
                timestamp = excluded.timestamp,
                fingerprint = excluded.fingerprint
            """,
            [
                conv_id,
                redacted_content,
                embedding,
                category or "context",  # default category for the rewire path
                None,  # subcategory (None preserves current behavior)
                0.5,  # importance_score default
                memory_tier or "long_term",  # memory_tier default
                project_value,
                "default",  # namespace
                None,  # session_id (not threaded through in this rewire)
                "default",  # user_id
                redacted_content,  # searchable_content: keep parity with v1
                None,  # reasoning
                metadata_json,
                source_type,
                turn_parent_id,
                causal_parent_id,
                now,
                fingerprint_bytes,
            ],
        )

        # Phase 1 Feature #4: lineage / provenance. Only track writes
        # that declare a source_type — sourceless writes (tests,
        # legacy code, manual) intentionally have no provenance row.
        self._write_provenance(
            memory_id=conv_id,
            source_type=source_type,
            metadata=redacted_metadata,
        )

        return conv_id

    def _write_provenance(
        self,
        *,
        memory_id: str,
        source_type: str | None,
        metadata: dict[str, t.Any] | None,
    ) -> None:
        """Insert a ``memory_provenance`` row for a freshly written memory.

        Phase 1 Feature #4. Silently no-ops when ``source_type`` is None:
        sourceless writes (legacy callers, tests) intentionally leave
        the provenance table untouched. ``source_ref`` is taken from
        ``metadata['source_session']`` (the transcript-ingester field);
        ``model`` is taken from ``metadata['model']``. Both are
        nullable; missing keys become NULL rows.
        """
        if source_type is None:
            return
        meta = metadata or {}
        source_ref = meta.get("source_session")
        model = meta.get("model")
        self.conn.execute(
            """
            INSERT INTO memory_provenance
                (id, memory_id, source_type, source_ref, model)
            VALUES (?, ?, ?, ?, ?)
            """,
            [uuid7().hex, memory_id, source_type, source_ref, model],
        )

    async def memory_lineage(self, memory_id: str) -> list[dict[str, t.Any]]:
        """Return the provenance chain for a memory, oldest-first.

        Phase 1 Feature #4. Each row in ``memory_provenance`` describes
        one extraction event (source_type + source_ref + model +
        extracted_at) for the given memory id. Most memories have a
        single row; transcripts and Conscious-Agent writes can produce
        more.
        """
        result = self.conn.execute(
            """
            SELECT id, source_type, source_ref, extracted_at, model
            FROM memory_provenance
            WHERE memory_id = ?
            ORDER BY extracted_at ASC
            """,
            [memory_id],
        )
        columns = [c[0] for c in (result.description or [])]
        return [dict(zip(columns, row, strict=False)) for row in result.fetchall()]

    async def prune_provenance_older_than(self, *, days: int = 90) -> int:
        """Delete provenance rows older than ``days``. Returns count.

        Phase 1 Feature #4. Default 90-day retention window keeps the
        table small while preserving long-enough history to answer
        lineage questions. Pruned rows are unrecoverable; the FK
        CASCADE trigger keeps the parent table unaffected.
        """
        before_row = self.conn.execute(
            "SELECT COUNT(*) FROM memory_provenance"
        ).fetchone()
        before = int(before_row[0]) if before_row else 0
        self.conn.execute(
            """
            DELETE FROM memory_provenance
            WHERE extracted_at < CURRENT_TIMESTAMP - INTERVAL (? || ' days')
            """,
            [days],
        )
        after_row = self.conn.execute(
            "SELECT COUNT(*) FROM memory_provenance"
        ).fetchone()
        after = int(after_row[0]) if after_row else 0
        return max(0, before - after)

    async def search_conversations(
        self,
        query: str,
        limit: int = 10,
        threshold: float = 0.7,
        project: str | None = None,
        min_score: float | None = None,
        use_cache: bool = True,
    ) -> list[dict[str, t.Any]]:
        """Search conversations using vector similarity.

        Args:
            query: Search query
            limit: Maximum number of results
            threshold: Minimum similarity score (0.0 to 1.0)
            project: Optional project filter; only rows with matching
                project are returned when set.
            min_score: Alias for threshold (for backward compatibility)
            use_cache: Whether to use query cache (Phase 1: Query Cache)

        Returns:
            List of matching conversations with scores

        """
        # Use min_score as threshold if provided (backward compatibility)
        if min_score is not None:
            threshold = min_score

        if not self._initialized:
            await self.initialize()

        # Phase 0c: Unconditional instrumentation. The Conscious Agent
        # analysis loop reads from ``memory_access_log`` to decide which
        # memories to promote; the write path must be active from day
        # one of the rollout so the log is populated the day the loop
        # turns on. The ``_log_access`` helper is fail-safe (never
        # raises) and does not consult any feature flag.
        self._log_access(
            memory_id=None,
            access_type="search",
            query_text=query,
        )

        # Check cache first (Phase 1: Query Cache)
        cached_results = await self._get_cached_conversations(
            query=query,
            project=project,
            limit=limit,
            use_cache=use_cache,
            threshold=threshold,
        )
        if cached_results is not None:
            return cached_results

        # Perform search (vector or text fallback)
        results = await self._search_conversations_db(
            query=query,
            limit=limit,
            threshold=threshold,
            project=project,
        )

        # Populate cache for future searches (Phase 1: Query Cache)
        await self._cache_conversation_results(
            query=query,
            project=project,
            limit=limit,
            results=results,
            use_cache=use_cache,
            threshold=threshold,
        )

        return results

    # Allowed values for ``source_type`` on ``conversations_v2``. Mirrors
    # the CHECK constraint in ``schema_v2.py``. Used by ``search_by_source``
    # to validate user input before it reaches DuckDB.
    _VALID_SOURCE_TYPES: t.Final[frozenset[str]] = frozenset(
        {
            "claude_code",
            "crackerjack",
            "mahavishnu_workflow",
            "manual",
            "migration",
            "pax_session",
        },
    )

    async def search_by_source(
        self,
        query: str,
        source_type: str | None = None,
        project: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, t.Any]]:
        """Cross-tool query: filter ``conversations_v2`` by source_type and/or project.

        Phase 1 Feature #5. The ``idx_v2_source_type_project`` covering index
        on ``(source_type, project, timestamp DESC)`` makes this an O(log n)
        range scan rather than a full table scan.

        Args:
            query: Text fragment to match in ``content`` (LIKE %query%).
            source_type: Optional provenance tag. Must be one of
                ``claude_code``, ``crackerjack``, ``mahavishnu_workflow``,
                ``manual``, ``migration``, ``pax_session`` — matching the v2
                CHECK constraint.
            project: Optional project name filter.
            limit: Maximum number of rows to return.

        Returns:
            List of matching rows, most recent first. Each row contains
            ``id``, ``content``, ``metadata``, ``source_type``, ``project``,
            ``category``, ``timestamp``.

        Raises:
            ValueError: If ``source_type`` is not in the allowed set.

        """
        if source_type is not None and source_type not in self._VALID_SOURCE_TYPES:
            valid = ", ".join(sorted(self._VALID_SOURCE_TYPES))
            msg = f"Invalid source_type {source_type!r}; must be one of: {valid}"
            raise ValueError(msg)

        if not self._initialized:
            await self.initialize()

        sql = """
            SELECT id, content, metadata, source_type, project, category, timestamp
            FROM conversations_v2
            WHERE content LIKE ?
        """
        params: list[t.Any] = [f"%{query}%"]
        if source_type is not None:
            sql += " AND source_type = ?"
            params.append(source_type)
        if project is not None:
            sql += " AND project = ?"
            params.append(project)
        sql += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)

        rows = self.conn.execute(sql, params).fetchall()
        return [
            {
                "id": row[0],
                "content": row[1],
                "metadata": json.loads(row[2]) if row[2] else {},
                "source_type": row[3],
                "project": row[4],
                "category": row[5],
                "timestamp": row[6],
            }
            for row in rows
        ]

    async def search_by_source_session(
        self,
        session_id: str,
        *,
        limit: int = 20,
    ) -> list[dict[str, t.Any]]:
        """Return reflections written by ``session_id``, most recent first.

        Track C (2026-09-25): cheap lookup against the new
        ``reflections_v2.source_session_id`` index. ``session_id`` is
        the value the caller wrote via ``store_reflection(
        source_session_id=...)`` or that the pool path encoded as a
        ``provenance:<json>`` tag and the backfill migrated.

        Args:
            session_id: The session (or pool) id to filter on. Exact match.
            limit: Maximum number of rows to return. Default 20.

        Returns:
            List of dicts with ``id``, ``content``, ``tags``,
            ``project``, ``source_session_id``, ``source_artifact_uri``,
            ``created_at``. The list is empty when nothing matches;
            an unknown ``session_id`` is not an error.

        """
        if not self._initialized:
            await self.initialize()

        rows = self.conn.execute(
            f"""
            SELECT id, content, tags, project, source_session_id,
                   source_artifact_uri, created_at
            FROM {self._table("reflections")}
            WHERE source_session_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            [session_id, limit],
        ).fetchall()

        return [
            {
                "id": row[0],
                "content": row[1],
                "tags": list(row[2]) if row[2] else [],
                "project": row[3],
                "source_session_id": row[4],
                "source_artifact_uri": row[5],
                "created_at": row[6].isoformat() if row[6] else None,
            }
            for row in rows
        ]

    async def query_conversations_by_classification(
        self,
        *,
        classification: str,
        project: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 100,
    ) -> list[dict[str, t.Any]]:
        """Query conversations by their stored classification and provenance.

        Unlike :meth:`search_conversations`, this runs no similarity search
        and no text search. It reads the store directly, so it can answer
        "every record classified X, from component Y, inside this window".
        It also does not depend on the embedding chain being up: the text
        path treats an empty query as "matches nothing", so a search-backed
        implementation of an all-projects query returns an empty list
        unless the vector index happens to be warm.

        The filter columns are the ones the store actually populates:

        * ``classification`` matches ``category`` or ``subcategory``
        * ``project`` matches the ``project`` column (the component or repo
          the record came from)
        * the window matches ``timestamp``

        Args:
            classification: Classification to match, case-insensitively.
                An empty value matches nothing -- it never widens to the
                whole table.
            project: Optional component filter. ``None``, ``""`` and ``"*"``
                all mean "every project". A record with no project is
                excluded by a project filter; only the unfiltered query
                returns it.
            start_time: Optional inclusive lower bound on ``timestamp``.
                Naive values are read as UTC.
            end_time: Optional inclusive upper bound on ``timestamp``.
                Naive values are read as UTC.
            limit: Maximum number of records to return, clamped to 1..1000.

        Returns:
            Matching records, newest first, each with ``id``, ``content``,
            ``metadata``, ``timestamp`` (timezone-aware), ``project`` and
            ``classification``.
        """
        if not self._initialized:
            await self.initialize()

        # An empty classification matches nothing. Returning the whole table
        # here would be the one way this query could return something the
        # caller did not ask for.
        if not classification:
            return []

        # DuckDB reads ``LIMIT -1`` as "no limit", so a caller-supplied
        # negative limit would pull the whole table. Clamp instead of
        # trusting the value. A zero limit stays zero, so it returns no
        # rows the way the other servers' stores do.
        limit = max(0, min(limit, 1000))

        clauses: list[str] = [
            "(LOWER(category) = ? OR LOWER(subcategory) = ?)",
        ]
        params: list[t.Any] = [classification.lower(), classification.lower()]

        # ``""`` and ``"*"`` mean "every project" -- the same sentinel the
        # fleet's trace tools accept on the wire. Normalising here keeps
        # the promise in this method's own contract rather than leaving it
        # to whichever caller happens to remember.
        if project and project != "*":
            clauses.append("LOWER(project) = ?")
            params.append(project.lower())

        if start_time is not None:
            clauses.append("timestamp >= ?")
            params.append(start_time)

        if end_time is not None:
            clauses.append("timestamp <= ?")
            params.append(end_time)

        # DuckDB connection, not SQLAlchemy; the only interpolated value is
        # a module-level table-name constant.
        # nosemgrep: sqlalchemy-execute-raw-query, python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        rows = self.conn.execute(
            f"""
            SELECT id, content, metadata, timestamp::TIMESTAMPTZ, project,
                   category, subcategory
            FROM {self._table("conversations")}
            WHERE {" AND ".join(clauses)}
            ORDER BY timestamp DESC
            LIMIT ?
            """,
            params + [limit],
        ).fetchall()

        records: list[dict[str, t.Any]] = []
        for row in rows:
            category = row[5]
            subcategory = row[6]
            # Report the value that actually matched, so a caller that
            # matched on ``subcategory`` is not told it matched on
            # ``category``.
            if category and category.lower() == classification.lower():
                matched = category
            else:
                matched = subcategory
            metadata = _decode_metadata_column(row[2], str(row[0]))
            # ``redact_metadata`` moves every non-allowlisted key into a
            # ``_redacted`` bucket with its value intact. Returning that
            # bucket would hand the caller exactly the metadata the
            # redaction policy kept out of the allowlist, so it is
            # dropped here rather than exposed.
            metadata.pop("_redacted", None)
            records.append(
                {
                    "id": row[0],
                    "content": row[1],
                    "metadata": metadata,
                    # The column holds host-local wall-clock. Casting it
                    # through TIMESTAMPTZ re-attaches the session time
                    # zone, so the value is a real instant rather than a
                    # local reading of one -- as long as the reader's time
                    # zone is the writer's.
                    "timestamp": row[3],
                    "project": row[4],
                    "classification": matched,
                }
            )
        return records

    async def _get_cached_conversations(
        self,
        query: str,
        project: str | None,
        limit: int,
        use_cache: bool,
        threshold: float = 0.7,
    ) -> list[dict[str, t.Any]] | None:
        """Retrieve cached conversation search results if available.

        Args:
            query: Search query
            project: Optional project filter
            limit: Maximum number of results
            use_cache: Whether to check cache

        Returns:
            Cached results or None if cache miss

        """
        if not (use_cache and self._query_cache):
            return None

        cache_key = compute_cache_key(
            query=query,
            project=project,
            limit=limit,
            kind="conversations",
            threshold=threshold,
        )
        cached_result_ids = await self._query_cache.get(cache_key)

        if cached_result_ids is None:
            return None

        # Cache hit - fetch full results by IDs
        if not cached_result_ids:
            return []

        # Fetch cached results by IDs. The conversations_v2 schema uses
        # ``timestamp`` rather than ``created_at``/``updated_at``.
        #
        # DuckDB connection, not SQLAlchemy. The ids bind as a list
        # parameter rather than being interpolated into the SQL text.
        # nosemgrep: sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        result = self.conn.execute(
            _CACHED_CONVERSATIONS_SQL,
            [list(cached_result_ids)],
        ).fetchall()
        return [
            {
                "id": row[0],
                "content": row[1],
                "metadata": json.loads(row[2]) if row[2] else {},
                "created_at": row[3],
                "updated_at": row[3],
                "score": 1.0,  # Cached results don't have original scores
                "_cached": True,  # Mark as cached result
            }
            for row in result
        ]

    async def _search_conversations_db(
        self,
        query: str,
        limit: int,
        threshold: float,
        project: str | None = None,
    ) -> list[dict[str, t.Any]]:
        """Search conversations using vector similarity or text fallback.

        Args:
            query: Search query
            limit: Maximum number of results
            threshold: Minimum similarity score for vector search
            project: Optional project filter; only rows with matching
                project are returned when set.

        Returns:
            List of matching conversations with scores

        """
        # Generate query embedding; fall back to text search if unavailable.
        query_embedding: list[float] | None = None
        if self.settings.enable_embeddings:
            try:
                query_embedding = await self._generate_embedding(query)
            except ValueError:
                logger.warning(
                    "Query embedding unavailable; falling back to text search",
                    exc_info=True,
                )

        if query_embedding and self.settings.enable_vss:
            results = self._vector_search_conversations(
                query_embedding=query_embedding,
                limit=limit,
                threshold=threshold,
                project=project,
            )
            if results:
                return results
            # Nothing cleared the threshold. The legacy search path falls
            # back to the text match here, and the adapter lost that
            # fallback in the v2 rewire: ``threshold`` became a hard
            # filter, so a keyword query whose best semantic match scored
            # below it returned nothing at all.
            #
            # The stored conversations are short context snapshots, so the
            # best match for a keyword query scores far below 0.7 while a
            # query that reproduces a conversation's full text scores 1.0.
            # A threshold of 0.7 therefore admitted only near-verbatim
            # queries and rejected everything else -- which is why
            # ``quick_search`` reported "no results" for ordinary words.
            return self._text_search_conversations(
                query=query,
                limit=limit,
                project=project,
            )
        return self._text_search_conversations(
            query=query,
            limit=limit,
            project=project,
        )

    def _vector_search_conversations(
        self,
        query_embedding: list[float],
        limit: int,
        threshold: float,
        project: str | None = None,
    ) -> list[dict[str, t.Any]]:
        """Perform vector similarity search on conversations.

        Args:
            query_embedding: Query vector embedding
            limit: Maximum number of results
            threshold: Minimum similarity score
            project: Optional project filter; only rows with matching
                project are returned when set.

        Returns:
            List of matching conversations with scores

        """
        # Set HNSW ef_search parameter if indexes exist
        if self._hnsw_available:
            self.conn.execute(f"SET hnsw_ef_search = {self.settings.hnsw_ef_search}")

        vector_query = f"[{', '.join(map(str, query_embedding))}]"
        # The conversations_v2 schema uses ``timestamp`` rather than
        # ``created_at``/``updated_at``.
        sql = f"""
            SELECT
                id, content, metadata, timestamp, project,
                array_cosine_similarity(embedding, '{vector_query}'::FLOAT[{self.embedding_dim}]) as score
            FROM conversations_v2
            WHERE embedding IS NOT NULL
        """
        params: list[t.Any] = []
        if project is not None:
            sql += " AND project = ?"
            params.append(project)
        sql += " ORDER BY score DESC LIMIT ?"
        params.append(limit)
        result = self.conn.execute(sql, params).fetchall()

        # Filter by threshold and build results
        return [
            {
                "id": row[0],
                "content": row[1],
                "metadata": json.loads(row[2]) if row[2] else {},
                "created_at": row[3],
                "updated_at": row[3],
                "project": row[4],
                "score": float(row[5]),
            }
            for row in result
            if row[5] >= threshold
        ]

    def _text_search_conversations(
        self,
        query: str,
        limit: int,
        project: str | None = None,
    ) -> list[dict[str, t.Any]]:
        """Perform text-based search on conversations.

        Args:
            query: Search query string
            limit: Maximum number of results
            project: Optional project filter; only rows with matching
                project are returned when set.

        Returns:
            List of matching conversations with scores

        """
        # The conversations_v2 schema uses ``timestamp`` rather than
        # ``created_at``/``updated_at``.
        # Token-aware match, mirroring the reflections text path: the full
        # phrase is the most specific predicate and is ranked first, and
        # each token is OR'd in so a multi-word query still finds the row
        # that names one of its words.
        tokens = [t for t in query.split() if t]
        if not tokens:
            # An empty query matches nothing, rather than everything.
            return []

        clauses: list[str] = ["content LIKE ?"]
        params: list[t.Any] = [f"%{query}%"]
        for tok in tokens:
            clauses.append("content LIKE ?")
            params.append(f"%{tok}%")

        sql = f"""
            SELECT id, content, metadata, timestamp, project,
                   CASE WHEN content LIKE ? THEN 0 ELSE 1 END AS match_rank
            FROM conversations_v2
            WHERE ({" OR ".join(clauses)})
        """
        rank_params: list[t.Any] = [f"%{query}%"]
        if project is not None:
            sql += " AND project = ?"
            params.append(project)
        sql += " ORDER BY match_rank ASC, timestamp DESC LIMIT ?"
        params.append(limit)
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: sqlalchemy-execute-raw-query, python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        result = self.conn.execute(sql, rank_params + params).fetchall()

        return [
            {
                "id": row[0],
                "content": row[1],
                "metadata": json.loads(row[2]) if row[2] else {},
                "created_at": row[3],
                "updated_at": row[3],
                "project": row[4],
                "score": 1.0,  # Text search gets maximum score
            }
            for row in result
        ]

    async def _cache_conversation_results(
        self,
        query: str,
        project: str | None,
        limit: int,
        results: list[dict[str, t.Any]],
        use_cache: bool,
        threshold: float = 0.7,
    ) -> None:
        """Cache conversation search results for future queries.

        Args:
            query: Search query
            project: Optional project filter
            limit: Maximum number of results
            results: Search results to cache
            use_cache: Whether to populate cache

        """
        if not (use_cache and self._query_cache and results):
            return

        cache_key = compute_cache_key(
            query=query,
            project=project,
            limit=limit,
            kind="conversations",
            threshold=threshold,
        )
        result_ids = [r["id"] for r in results]

        await self._query_cache.set(cache_key, result_ids.copy())

    async def get_stats(self) -> dict[str, t.Any]:
        """Get database statistics.

        Returns:
            Dictionary with statistics

        """
        if not self._initialized:
            await self.initialize()

        # Get conversation count
        conv_count = self.conn.execute(
            f"SELECT COUNT(*) FROM {self._table('conversations')}"
        ).fetchone()[0]

        # Get reflection count
        refl_count = self.conn.execute(
            f"SELECT COUNT(*) FROM {self._table('reflections')}"
        ).fetchone()[0]

        # Get embedding stats
        embedding_count = self.conn.execute(
            f"SELECT COUNT(*) FROM {self._table('conversations')} WHERE embedding IS NOT NULL"
        ).fetchone()[0]

        # Bug 1 fix: aggregate distinct non-null project values so the
        # ``reflection_stats`` MCP wrapper can render ``📁 Projects: N``.
        # The ``WHERE project IS NOT NULL`` guard avoids counting NULL as
        # a distinct project.
        project_count = self.conn.execute(
            f"SELECT COUNT(DISTINCT project) FROM {self._table('reflections')} "
            "WHERE project IS NOT NULL"
        ).fetchone()[0]

        return {
            "total_conversations": conv_count,
            "total_reflections": refl_count,
            "conversations_with_embeddings": embedding_count,
            "total_projects": project_count,
            "database_path": self.db_path,
            "collection_name": self.collection_name,
        }

    async def store_reflection(
        self,
        content: str,
        tags: list[str] | None = None,
        deduplicate: bool = False,
        dedup_threshold: float = 0.85,
        project: str | None = None,
        *,
        metadata: dict[str, t.Any] | None = None,
        source_session_id: str | None = None,
        source_artifact_uri: str | None = None,
    ) -> str:
        """Store a reflection with optional tags.

        Args:
            content: Reflection text content
            tags: Optional list of tags for categorization
            deduplicate: If True, check for duplicates before storing (Phase 4)
            dedup_threshold: Minimum Jaccard similarity to consider a duplicate (0.0 to 1.0)
            project: Optional project identifier to scope the reflection to.
            metadata: Optional JSON-serialisable document persisted in the
                reflection row's ``metadata`` column. The task system uses
                it to carry per-row structured attributes (owner, status,
                workflow link) that a tag list cannot express. ``None``
                leaves the column NULL, which is what every reflection
                without structured attributes gets.
            source_session_id: Optional provenance pointer to the session
                (or pool id) that produced this reflection. Persisted in
                ``reflections.source_session_id`` so ``search_by_source_session``
                can find it without scanning tags.
            source_artifact_uri: Optional provenance pointer to the
                specific artifact (task, log line, etc.) that produced
                this reflection. Persisted alongside ``source_session_id``.

        Bug 3 fix: ``project`` is now accepted and threaded into the INSERT.
        The previous signature dropped the project field silently, which
        meant project-scoped recall (and the ``reflection_stats`` project
        aggregation) saw every reflection as belonging to no project.

        Track C (2026-09-25): ``source_session_id`` and ``source_artifact_uri``
        are extracted from any ``provenance:<json>`` tag entry written by
        Track A-ext2 (``WorkerPool._store_task_reflection``). Explicit
        kwargs take precedence over tag values. Malformed or non-string
        tag entries are silently ignored.

        Returns:
            Unique reflection ID (existing ID if duplicate found and deduplicate=True)

        Raises:
            ValueError: When embeddings are enabled and no valid vector of
                the column's width can be generated. The row is not written.
                With ``enable_embeddings=False`` the row is stored with a
                NULL embedding as an explicit configuration mode.

        """
        if not self._initialized:
            await self.initialize()

        if content is None:
            msg = "content cannot be None"
            raise TypeError(msg)

        if not content.strip():
            raise ValueError("content cannot be empty")

        # Generate MinHash fingerprint for duplicate detection (Phase 4)
        fingerprint = MinHashSignature.from_text(content)

        # Check for duplicates if deduplication is enabled
        if deduplicate:
            duplicates = self._check_for_duplicates(
                fingerprint, "reflection", threshold=dedup_threshold
            )
            if duplicates:
                logger.info(
                    f"Found {len(duplicates)} duplicate(s) with similarity >= {dedup_threshold:.2f}. "
                    f"Returning existing ID: {duplicates[0]['id']}"
                )
                existing_id: str = duplicates[0]["id"]
                return existing_id  # Return ID of most similar duplicate

        reflection_id = uuid7().hex
        now = datetime.now(tz=UTC)

        # Track C (2026-09-25): extract source_session_id / source_artifact_uri
        # from any ``provenance:<json>`` tag entry. Explicit kwargs win over
        # tag-encoded values so callers can override stale tags.
        extracted_sid, extracted_uri = _extract_provenance_from_tags(
            tags,
            explicit_session_id=source_session_id,
            explicit_artifact_uri=source_artifact_uri,
        )
        source_session_id = extracted_sid
        source_artifact_uri = extracted_uri

        # Generate embedding if enabled. A missing or wrong-width vector
        # raises before the INSERT: no degraded row is stored.
        embedding: list[float] | None = None
        if self.settings.enable_embeddings:
            embedding = coerce_embedding(
                await self._generate_embedding(content), self.embedding_dim
            )

        # Convert MinHash fingerprint to bytes for storage
        fingerprint_bytes = fingerprint.to_bytes()

        # Serialise the metadata document BEFORE touching the database, so
        # an unserialisable value raises without leaving a partial write.
        # ``None`` means "no metadata" and leaves the column NULL.
        # The tags are always written on this path (``tags or []``), so
        # ``None`` here means "an empty tag list", not "do not touch the
        # tags" — which means a quarantined document can always mark
        # the row.
        metadata, tags = self._screen_metadata_document(metadata, list(tags or []))
        metadata_json = json.dumps(metadata) if metadata is not None else None

        # Store reflection. v2 rewire (Phase 0): write to ``reflections_v2``
        # (the global Memori-style table). The INSERT now lists the v2 column
        # set so the table stores both v2 fields (category, importance_score,
        # memory_tier, tags, related_entities, project, namespace, timestamp)
        # and the legacy compatibility columns (created_at, updated_at,
        # fingerprint). Track C adds source_session_id and source_artifact_uri.
        if embedding:
            self.conn.execute(
                f"""
                INSERT INTO {self._table("reflections")}
                (
                    id, content, embedding, category, importance_score,
                    memory_tier, tags, related_entities, project, namespace,
                    timestamp, created_at, updated_at, fingerprint,
                    source_session_id, source_artifact_uri, metadata
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS JSON))
                """,
                (
                    reflection_id,
                    content,
                    embedding,
                    "context",  # category default
                    0.5,  # importance_score default
                    "long_term",  # memory_tier default
                    tags or [],
                    None,  # related_entities (not threaded through here)
                    project,  # Bug 3 fix: thread caller-provided project
                    "default",  # namespace
                    now,  # timestamp (v2)
                    now,  # created_at (legacy)
                    now,  # updated_at (legacy)
                    fingerprint_bytes,
                    source_session_id,
                    source_artifact_uri,
                    metadata_json,
                ),
            )
        else:
            self.conn.execute(
                f"""
                INSERT INTO {self._table("reflections")}
                (
                    id, content, embedding, category, importance_score,
                    memory_tier, tags, related_entities, project, namespace,
                    timestamp, created_at, updated_at, fingerprint,
                    source_session_id, source_artifact_uri, metadata
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS JSON))
                """,
                (
                    reflection_id,
                    content,
                    None,  # embedding
                    "context",  # category default
                    0.5,  # importance_score default
                    "long_term",  # memory_tier default
                    tags or [],
                    None,  # related_entities
                    project,  # Bug 3 fix: thread caller-provided project
                    "default",  # namespace
                    now,  # timestamp
                    now,  # created_at
                    now,  # updated_at
                    fingerprint_bytes,
                    source_session_id,
                    source_artifact_uri,
                    metadata_json,
                ),
            )

        # Auto-assign subcategory if category evolution engine is available (Phase 5)
        subcategory: str | None = None
        if self._category_engine and embedding:
            memory_dict = {
                "id": reflection_id,
                "content": content,
                "embedding": embedding,
                "fingerprint": fingerprint_bytes,
            }
            assignment = await self._category_engine.assign_subcategory(memory_dict)
            if assignment.subcategory:
                subcategory = assignment.subcategory
                # Store subcategory with reflection
                self.conn.execute(
                    f"""
                    UPDATE {self._table("reflections")}
                    SET subcategory = ?
                    WHERE id = ?
                    """,
                    [subcategory, reflection_id],
                )
                logger.info(
                    f"Assigned subcategory: {subcategory} (confidence: {assignment.confidence:.2f})"
                )

        return reflection_id

    async def search_reflections(
        self,
        query: str,
        limit: int = 10,
        use_embeddings: bool = True,
        use_cache: bool = True,
        project: str | None = None,
        min_score: float | None = None,
    ) -> list[dict[str, t.Any]]:
        """Search reflections by content or tags.

        Args:
            query: Search query
            limit: Maximum number of results
            use_embeddings: Whether to use semantic search if embeddings available
            use_cache: Whether to use query cache (Phase 1: Query Cache)
            project: Optional project filter; when set, only reflections in
                this project are returned. Bug 3 fix: project was previously
                accepted as a kwarg but silently ignored because the search
                path never threaded it into the SQL ``WHERE`` clause.
            min_score: Minimum similarity threshold for semantic search
                results. Phase 3 fix (bodai-search-infrastructure-fix
                plan §5.3.1-3.2): previously this parameter was dropped
                by the MCP handler, making ``min_score`` purely cosmetic.
                Now applied as an SQL ``WHERE`` filter in the semantic
                path; the text path ignores it (text scores are always
                0.0, so applying it would suppress every row).


        Returns:
            List of matching reflections

        """
        if not self._initialized:
            await self.initialize()

        # Check cache first (Phase 1: Query Cache)
        cached_results = await self._get_cached_reflections(
            query=query,
            limit=limit,
            use_cache=use_cache,
            project=project,
            min_score=min_score,
            use_embeddings=use_embeddings,
        )
        if cached_results is not None:
            return cached_results

        # Perform search (cache miss or cache disabled)
        results = await self._search_reflections_db(
            query=query,
            limit=limit,
            use_embeddings=use_embeddings,
            project=project,
            min_score=min_score,
        )

        # Populate cache for future searches (Phase 1: Query Cache)
        await self._cache_reflection_results(
            query=query,
            limit=limit,
            results=results,
            use_cache=use_cache,
            project=project,
            min_score=min_score,
            use_embeddings=use_embeddings,
        )

        return results

    async def _get_cached_reflections(
        self,
        query: str,
        limit: int,
        use_cache: bool,
        project: str | None = None,
        min_score: float | None = None,
        use_embeddings: bool = True,
    ) -> list[dict[str, t.Any]] | None:
        """Retrieve cached reflection search results if available.

        Args:
            query: Search query
            limit: Maximum number of results
            use_cache: Whether to check cache

        Returns:
            Cached results or None if cache miss

        """
        if not (use_cache and self._query_cache):
            return None

        cache_key = compute_cache_key(
            query=query,
            project=project,
            limit=limit,
            kind="reflections",
            min_score=min_score,
            use_embeddings=use_embeddings,
        )
        cached_result_ids = await self._query_cache.get(cache_key)

        if cached_result_ids is None:
            return None

        # Cache hit - fetch full results by IDs
        if not cached_result_ids:
            return []

        # Fetch cached results by IDs.
        #
        # DuckDB connection, not SQLAlchemy. The ids bind as a list
        # parameter rather than being interpolated into the SQL text.
        # nosemgrep: sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        result = self.conn.execute(
            _CACHED_REFLECTIONS_SQL,
            [list(cached_result_ids)],
        ).fetchall()

        # Reconstruct cached results
        return [
            {
                "id": row[0],
                "content": row[1],
                "tags": list(row[2]) if row[2] else [],
                "created_at": row[3].isoformat() if row[3] else None,
                "updated_at": row[4].isoformat() if row[4] else None,
                "project": row[5],
                "similarity": 1.0,  # Cached results don't have original scores
                "_cached": True,  # Mark as cached result
            }
            for row in result
        ]

    async def _search_reflections_db(
        self,
        query: str,
        limit: int,
        use_embeddings: bool,
        project: str | None = None,
        min_score: float | None = None,
    ) -> list[dict[str, t.Any]]:
        """Search reflections using semantic or text search.

        Args:
            query: Search query
            limit: Maximum number of results
            use_embeddings: Whether to use semantic search if available
            project: Optional project filter (Bug 3 fix)
            min_score: Optional minimum similarity threshold; applied
                as an SQL ``WHERE`` filter in the semantic path only
                (text path always scores 0.0, so the filter would
                suppress every row).

        Returns:
            List of matching reflections

        """
        if use_embeddings and self.settings.enable_embeddings:
            return await self._semantic_search_reflections(
                query, limit, project, min_score=min_score
            )
        return await self._text_search_reflections(query, limit, project)

    async def _cache_reflection_results(
        self,
        query: str,
        limit: int,
        results: list[dict[str, t.Any]],
        use_cache: bool,
        project: str | None = None,
        min_score: float | None = None,
        use_embeddings: bool = True,
    ) -> None:
        """Cache reflection search results for future queries.

        Args:
            query: Search query
            limit: Maximum number of results
            results: Search results to cache
            use_cache: Whether to populate cache

        """
        if not (use_cache and self._query_cache and results):
            return

        cache_key = compute_cache_key(
            query=query,
            project=project,
            limit=limit,
            kind="reflections",
            min_score=min_score,
            use_embeddings=use_embeddings,
        )
        result_ids = [r["id"] for r in results]

        await self._query_cache.set(cache_key, result_ids.copy())

    async def _semantic_search_reflections(
        self,
        query: str,
        limit: int = 10,
        project: str | None = None,
        min_score: float | None = None,
    ) -> list[dict[str, t.Any]]:
        """Perform semantic search on reflections using embeddings.

        Bug 3 fix: accepts ``project`` and adds it to the ``WHERE`` clause.

        Phase 3 fix (bodai-search-infrastructure-fix plan §5.3.1-3.2):
        accepts ``min_score`` and adds ``AND similarity >= ?`` to the
        ``WHERE`` clause when provided. Previously this parameter was
        dropped by the MCP handler, making ``min_score`` purely
        cosmetic.
        """
        if not self._initialized:
            await self.initialize()

        # Generate query embedding; fall back to text search if unavailable.
        try:
            query_embedding = await self._generate_embedding(query)
        except ValueError:
            logger.warning(
                "Query embedding unavailable; falling back to text search",
                exc_info=True,
            )
            return await self._text_search_reflections(query, limit, project)
        if not query_embedding:
            return await self._text_search_reflections(query, limit, project)

        project_clause = "AND project = ?" if project is not None else ""
        min_score_clause = (
            f"AND array_cosine_similarity(embedding::FLOAT[{self.embedding_dim}], "
            f"?::FLOAT[{self.embedding_dim}]) >= ?"
            if min_score is not None
            else ""
        )
        params: list[t.Any] = [query_embedding]
        if project is not None:
            params.append(project)
        if min_score is not None:
            # The similarity placeholder comes BEFORE the threshold in
            # the WHERE clause (one extra ? for the similarity check).
            params.extend((query_embedding, min_score))
        params.append(limit)

        results = self.conn.execute(
            f"""
            SELECT id, content, tags, created_at, updated_at, project,
                   array_cosine_similarity(embedding::FLOAT[{self.embedding_dim}], ?::FLOAT[{self.embedding_dim}]) as similarity
            FROM {self._table("reflections")}
            WHERE embedding IS NOT NULL
                {project_clause}
                {min_score_clause}
            ORDER BY similarity DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

        if not results:
            # Nothing cleared the threshold. The legacy search path
            # (``session_buddy/reflection/search.py``) falls back to the
            # token-aware text match here, and the adapter lost that
            # fallback in the v2 rewire: ``min_score`` became an SQL
            # ``WHERE`` filter, so a keyword query whose best semantic
            # match scored below the threshold returned nothing at all --
            # even when the reflection it named was an obvious hit.
            #
            # On this corpus that is not an edge case. The stored
            # reflections are short technical notes, so the best match for
            # a keyword query scores around 0.35-0.62, while a query that
            # reproduces a reflection's full text scores 1.0. A threshold
            # of 0.7 therefore admitted only verbatim queries and rejected
            # everything else. The text path cannot rank by similarity, so
            # it ignores ``min_score`` -- which is why it is only reached
            # when the semantic path is empty: a caller that asked for a
            # threshold and cleared it keeps the semantic ranking.
            #
            # The text path also matches on tags, which the semantic path
            # never could, so this restores tag search as well.
            return await self._text_search_reflections(query, limit, project)

        return [
            {
                "id": row[0],
                "content": row[1],
                "tags": list(row[2]) if row[2] else [],
                "created_at": row[3].isoformat() if row[3] else None,
                "updated_at": row[4].isoformat() if row[4] else None,
                # Bug 2 fix: surface ``project`` so quick_search can render
                # the ``📁 Project: <name>`` line. The text-search path
                # already had this; the semantic path was missed.
                "project": row[5],
                "similarity": row[6] or 0.0,
            }
            for row in results
        ]

    async def _text_search_reflections(
        self, query: str, limit: int = 10, project: str | None = None
    ) -> list[dict[str, t.Any]]:
        """Perform text search on reflections.

        Bug 3 fix: accepts ``project`` and adds it to the ``WHERE`` clause.

        Phase 3 fix (bodai-search-infrastructure-fix plan §5.3.1-3.2):
        token-aware fallback. Multi-word queries like ``"test pytest
        marker"`` are split on whitespace and OR-combined in the
        ``WHERE`` clause so a reflection containing *any* of the
        tokens matches. Previously the entire query was wrapped in a
        single ``LIKE '%query%'`` literal, which only matched when the
        full phrase appeared as a contiguous substring of a
        reflection's content. The legacy literal-phrase path is
        retained as the first OR'd clause so single-word queries
        still match exactly; a row that contains the full phrase is
        preferred because the ORDER BY clause ranks full-phrase hits
        first (via a synthetic ``match_rank`` expression). The
        ``list_contains(tags, ?)`` clause is unchanged.
        """
        if not self._initialized:
            await self.initialize()

        # Split the query into tokens, keeping the full phrase as the
        # first (most-specific) match predicate. Strip empties so a
        # query of pure whitespace doesn't generate `%%` LIKE patterns
        # that match every row.
        tokens = [t for t in query.split() if t]
        match_clauses: list[str] = []
        params: list[t.Any] = []
        if tokens:
            # Full-phrase match (most specific).
            match_clauses.append("content LIKE ?")
            params.append(f"%{query}%")
            # Per-token matches (broader).
            for tok in tokens:
                match_clauses.append("content LIKE ?")
                params.append(f"%{tok}%")
            # Tag match for the full query (unchanged behavior).
            match_clauses.append("list_contains(tags, ?)")
            params.append(query)
        else:
            # No tokens — empty query should not match anything.
            return []

        where_expr = " OR ".join(match_clauses)
        project_clause = "AND project = ?" if project is not None else ""
        if project is not None:
            params.append(project)
        params.append(limit)

        # Rank: full-phrase match first, then per-token matches. Use
        # ``CASE`` so the ORDER BY stays deterministic.
        rank_expr = "CASE WHEN content LIKE ? THEN 0 ELSE 1 END"
        # The full-phrase LIKE pattern reuses the first ``content LIKE ?``
        # parameter from ``params``; reference it positionally so the
        # binding order matches.
        rank_params: list[t.Any] = [f"%{query}%"] if tokens else []

        results = self.conn.execute(
            f"""
            SELECT id, content, tags, created_at, updated_at, project,
                   {rank_expr} AS match_rank
            FROM {self._table("reflections")}
            WHERE ({where_expr})
                {project_clause}
            ORDER BY match_rank ASC, created_at DESC
            LIMIT ?
            """,
            rank_params + params,
        ).fetchall()

        return [
            {
                "id": row[0],
                "content": row[1],
                "tags": list(row[2]) if row[2] else [],
                "created_at": row[3].isoformat() if row[3] else None,
                "updated_at": row[4].isoformat() if row[4] else None,
                # Bug 2 fix: surface ``project`` so quick_search can render
                # the ``📁 Project: <name>`` line. The legacy
                # ``search_conversations`` path already does this for v1.
                "project": row[5],
            }
            for row in results
        ]

    async def get_reflection_by_id(self, reflection_id: str) -> dict[str, t.Any] | None:
        """Get a reflection by its ID.

        Args:
            reflection_id: Reflection ID

        Returns:
            Reflection dictionary or None if not found

        """
        if not self._initialized:
            await self.initialize()

        result = self.conn.execute(
            f"""
            SELECT id, content, tags, created_at, updated_at, metadata
            FROM {self._table("reflections")}
            WHERE id = ?
            """,
            (reflection_id,),
        ).fetchone()

        if not result:
            return None

        return {
            "id": result[0],
            "content": result[1],
            "tags": list(result[2]) if result[2] else [],
            "created_at": result[3].isoformat() if result[3] else None,
            "updated_at": result[4].isoformat() if result[4] else None,
            "metadata": _decode_metadata_column(result[5], str(result[0])),
        }

    async def get_reflections_by_ids(
        self,
        reflection_ids: list[str],
    ) -> list[dict[str, t.Any]]:
        """Batch-fetch reflection rows by id in ONE query.

        Used by the ``tasks_next`` scan so a cold scan does not issue one
        DuckDB read per task row.
        """
        ids = list(dict.fromkeys(reflection_ids))
        if not ids:
            return []
        if not self._initialized:
            await self.initialize()

        rows = self.conn.execute(
            f"""
            SELECT id, content, tags, created_at, updated_at, metadata
            FROM {self._table("reflections")}
            WHERE id IN (SELECT unnest(?::VARCHAR[]))
            """,
            [ids],
        ).fetchall()
        return [
            {
                "id": row[0],
                "content": row[1],
                "tags": list(row[2]) if row[2] else [],
                "created_at": row[3].isoformat() if row[3] else None,
                "updated_at": row[4].isoformat() if row[4] else None,
                "metadata": _decode_metadata_column(row[5], str(row[0])),
            }
            for row in rows
        ]

    async def list_reflections_by_tag(
        self,
        tag: str,
        limit: int = 1000,
    ) -> list[dict[str, t.Any]]:
        """Return full reflection rows carrying ``tag`` (one query).

        The task system uses this to find task rows in the canonical store
        whose SQLite sidecar metadata was lost across a restart. Rows come
        back NEWEST FIRST so the limit window keeps the most recently
        created tasks (oldest-first filled the window with old rows and
        dropped every newer DuckDB-only task). Rows whose status is
        terminal (``done`` / ``cancelled``) are excluded — the scan never
        builds them, so they must not crowd live tasks out of the window.
        """
        if not self._initialized:
            await self.initialize()

        rows = self.conn.execute(
            f"""
            SELECT id, content, tags, created_at, updated_at, metadata
            FROM {self._table("reflections")}
            WHERE list_contains(tags, ?)
              AND NOT list_contains(tags, 'status:done')
              AND NOT list_contains(tags, 'status:cancelled')
              AND COALESCE(json_extract_string(metadata, '$.status'), '')
                  NOT IN ('done', 'cancelled')
            ORDER BY created_at DESC
            LIMIT ?
            """,
            [tag, limit],
        ).fetchall()
        return [
            {
                "id": row[0],
                "content": row[1],
                "tags": list(row[2]) if row[2] else [],
                "created_at": row[3].isoformat() if row[3] else None,
                "updated_at": row[4].isoformat() if row[4] else None,
                "metadata": _decode_metadata_column(row[5], str(row[0])),
            }
            for row in rows
        ]

    async def find_reflection_id_by_metadata(
        self,
        key: str,
        value: str,
    ) -> str | None:
        """Return the id of a reflection whose ``metadata[key] == value``.

        Used as the fallback lookup for task rows whose sidecar metadata is
        missing.
        """
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError(f"invalid metadata key {key!r}")
        if not self._initialized:
            await self.initialize()

        result = self.conn.execute(
            f"""
            SELECT id FROM {self._table("reflections")}
            WHERE json_extract_string(metadata, '$.{key}') = ?
            LIMIT 1
            """,
            [value],
        ).fetchone()
        if not result:
            return None
        return str(result[0])

    async def update_reflection(
        self,
        reflection_id: str,
        *,
        content: str | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, t.Any] | None = None,
        expected_revision: int | None = None,
        metadata_prescreened: bool = False,
    ) -> bool:
        """Update an existing reflection's content and/or tags.

        Returns True if a row was updated, False if the reflection_id
        doesn't exist. Both ``content`` and ``tags`` are optional; pass
        only the fields you want to mutate. Tags are stored as a
        JSON-encoded list (matching ``store_reflection``'s convention).

        Used by ``session_buddy.mcp.tools.tasks_tools.tasks_update`` to
        persist the row-level state when the task's content or tag list
        changes; the sidecar metadata is updated separately by
        ``tasks_storage.persist_task_metadata``.
        """
        if not self._initialized:
            await self.initialize()

        if content is tags is metadata is None:
            return False  # nothing to do

        sets: list[str] = []
        params: list[t.Any] = []
        if content is not None:
            sets.append("content = ?")
            params.append(content)
        if not metadata_prescreened:
            # ``metadata_prescreened=True`` is an internal fast path: the
            # task mutation path already ran the screen (and added the
            # quarantine tags when it quarantined) over this exact
            # document, so one write does not re-screen it at every layer.
            metadata, tags = self._screen_metadata_document(metadata, tags)
        if tags is not None:
            sets.append("tags = ?")
            params.append(json.dumps(tags))
        if metadata is not None:
            sets.append("metadata = CAST(? AS JSON)")
            params.append(json.dumps(metadata))
        params.append(reflection_id)

        sql = f"""
            UPDATE {self._table("reflections")}
            SET {", ".join(sets)}
            WHERE id = ?
        """
        if expected_revision is not None:
            # Conditional task-metadata revision CAS: refuse the write when
            # the stored revision is AHEAD of the one this write is based on
            # (stored <= expected lets a lagging mirror heal). Task metadata
            # documents carry ``revision``; other reflections (NULL metadata)
            # coalesce to 0.
            sql += (
                " AND COALESCE(TRY_CAST(json_extract_string(metadata, "
                "'$.revision') AS BIGINT), 0) <= ?"
            )
            params.append(expected_revision)
        cur = self.conn.execute(sql, params)
        return cur.rowcount > 0

    async def delete_reflection(self, reflection_id: str) -> bool:
        """Delete a reflection by ID.

        The v2 schema keeps content, embedding, fingerprint and tags on a
        single ``reflections_v2`` row, so removing that row removes every
        derived artifact with it: the semantic-search embedding, the MinHash
        fingerprint used for duplicate detection, and the tag JSON.

        There is no child table keyed on ``reflections_v2.id`` to cascade
        into — the ``memory_*`` tables that carry FOREIGN KEYs all reference
        ``conversations_v2(id)``. ``memory_provenance.memory_id`` is
        unconstrained, so it is cleaned defensively here rather than relying
        on a constraint that does not exist.

        The query cache stores result *IDs* and re-reads the rows on a hit
        (``_get_cached_reflections``), so a deleted reflection drops out of
        cached searches on the next query without a cache purge.

        Args:
            reflection_id: ID of the reflection to delete.

        Returns:
            True if a row was removed, False if no reflection with that ID
            exists. Idempotent: deleting an unknown ID is not an error.
        """
        if not self._initialized:
            await self.initialize()

        if not reflection_id:
            return False

        table = self._table("reflections")
        cur = self.conn.execute(
            f"DELETE FROM {table} WHERE id = ?",
            [reflection_id],
        )
        deleted = cur.rowcount > 0

        # Only clean provenance for a reflection that actually existed.
        # memory_provenance.memory_id shares its id space with conversations
        # (store_conversation writes it, store_reflection does not), so an
        # unconditional delete would destroy a conversation's lineage rows
        # when the caller passes a conversation id -- and report "no
        # reflection with that ID exists" while doing it.
        if deleted:
            with suppress(Exception):
                self.conn.execute(
                    "DELETE FROM memory_provenance WHERE memory_id = ?",
                    [reflection_id],
                )

        return deleted

    async def similarity_search(
        self, query: str, limit: int = 10
    ) -> list[dict[str, t.Any]]:
        """Perform similarity search across both conversations and reflections.

        Args:
            query: Search query
            limit: Maximum number of results

        Returns:
            List of matching items with type information

        """
        if not self._initialized:
            await self.initialize()

        # Search conversations
        conv_results = await self.search_conversations(query, limit)

        # Search reflections
        refl_results = await self.search_reflections(query, limit)

        # Combine and limit results
        combined = [{"type": "conversation"} | result for result in conv_results] + [
            {"type": "reflection"} | result for result in refl_results
        ]

        return combined[:limit]

    async def delete_conversation(self, memory_id: str) -> int:
        """Delete a conversation and all its child rows (app-level cascade).

        DuckDB does NOT support ``ON DELETE CASCADE`` on FOREIGN KEY
        constraints (Parser Error: FOREIGN KEY constraints cannot use
        CASCADE, SET NULL or SET DEFAULT). The v2 schema has five child
        tables that reference ``conversations_v2.id`` (directly or
        transitively); this method removes them in the right order:

        1. ``memory_access_log`` — write-heavy, free first.
        2. ``memory_provenance`` — direct FK, one row per source write.
        3. ``memory_relationships`` — 2nd-level FK to
           ``memory_entities``; must be removed BEFORE the entity rows
           it points at.
        4. ``memory_entities`` — direct FK, holds the ids that
           relationships reference.
        5. ``memory_promotions`` — direct FK.
        6. ``conversations_v2`` — the parent row.

        The cascade is conservative: instrumentation rows in
        ``memory_access_log`` are removed too. An access-log row whose
        parent memory has been deleted is a dead pointer that would
        otherwise confuse the Conscious Agent analysis loop.

        Args:
            memory_id: ULID of the conversation to delete.

        Returns:
            Number of ``conversations_v2`` rows removed (0 or 1).
            The method is idempotent: deleting a non-existent id
            returns 0 and does not raise.

        """
        if not self._initialized:
            await self.initialize()

        # DuckDB auto-commits each statement unless explicitly bracketed
        # with ``BEGIN``/``COMMIT``. We rely on per-statement commit so
        # the cascade is incremental — if any single DELETE fails the
        # earlier ones stay applied. That is acceptable for a cascade
        # because the next call to ``delete_conversation`` for the same
        # id is idempotent and re-runs the rest of the cascade.
        # 1. Free write-heavy instrumentation rows first.
        self.conn.execute(
            "DELETE FROM memory_access_log WHERE memory_id = ?",
            [memory_id],
        )

        # 2. Direct child: provenance (Phase 1 Feature #4).
        self.conn.execute(
            "DELETE FROM memory_provenance WHERE memory_id = ?",
            [memory_id],
        )

        # 3. 2nd-level: relationships reference entities. Look up
        #    the entity ids first, then remove any relationship
        #    that points at them. This must happen BEFORE the
        #    entities are deleted, otherwise we'd orphan rows.
        entity_rows = self.conn.execute(
            "SELECT id FROM memory_entities WHERE memory_id = ?",
            [memory_id],
        ).fetchall()
        entity_ids = [row[0] for row in entity_rows]
        if entity_ids:
            placeholders = ",".join("?" * len(entity_ids))
            params = entity_ids + entity_ids
            self.conn.execute(
                f"DELETE FROM memory_relationships "
                f"WHERE from_entity_id IN ({placeholders}) "
                f"OR to_entity_id IN ({placeholders})",
                params,
            )

        # 4. Direct child: entities.
        self.conn.execute(
            "DELETE FROM memory_entities WHERE memory_id = ?",
            [memory_id],
        )

        # 5. Direct child: promotions.
        self.conn.execute(
            "DELETE FROM memory_promotions WHERE memory_id = ?",
            [memory_id],
        )

        # 6. Parent row. Use before/after COUNT to compute the
        #    return value — DuckDB's Python ``execute()`` does
        #    not expose a stable ``rowcount`` attribute.
        before = self.conn.execute(
            "SELECT COUNT(*) FROM conversations_v2 WHERE id = ?",
            [memory_id],
        ).fetchone()[0]
        self.conn.execute(
            "DELETE FROM conversations_v2 WHERE id = ?",
            [memory_id],
        )
        after = self.conn.execute(
            "SELECT COUNT(*) FROM conversations_v2 WHERE id = ?",
            [memory_id],
        ).fetchone()[0]
        return int(before) - int(after)

    async def reset_database(self) -> None:
        """Reset the database by dropping and recreating tables."""
        if not self._initialized:
            await self.initialize()

        # 2026-06-26 plan, Task 2 (Bug E): the v2 schema adds FK
        # constraints from ``memory_entities`` / ``memory_promotions`` /
        # ``memory_access_log`` / ``memory_relationships`` / the legacy
        # ``reflections`` table back to ``conversations_v2`` and
        # ``memory_entities``. DuckDB rejects a parent-table DROP while
        # any child still references it (Catalog Error: main key table
        # of ...). Drop children in topological order first, then
        # parents, then the FK-free auxiliary tables.
        child_tables_in_fk_order: tuple[str, ...] = (
            # 2nd-level: relationships reference entities.
            "memory_relationships",
            # Direct children of conversations_v2 (v2 schema).
            "memory_entities",
            "memory_promotions",
            "memory_access_log",
            # Legacy reflection/conversation FK chain.
            "reflections",
        )
        parent_tables_in_fk_order: tuple[str, ...] = ("conversations",)
        # Tables with no FK constraints in either schema — drop order
        # is irrelevant but listed explicitly so the reset is total.
        standalone_tables: tuple[str, ...] = (
            "rewritten_queries",
            "content_fingerprints",
            "memory_subcategories",
            "category_evolution_snapshots",
            "archived_subcategories",
            "result_interactions",
            "usage_metrics_summary",
            "causal_links",
            "user_models",
            "distilled_skills",
            "memory_provenance",
        )

        def _drop(name: str) -> None:
            with suppress(Exception):
                self.conn.execute(f"DROP TABLE IF EXISTS {name}")

        for name in child_tables_in_fk_order:
            # ``reflections`` resolves via ``_table`` (collection-scoped
            # or global v2). All other tables are global v2 names.
            if name == "reflections":
                _drop(self._table(name))
            else:
                _drop(name)

        for name in standalone_tables:
            _drop(name)

        for name in parent_tables_in_fk_order:
            # ``conversations`` resolves via ``_table``.
            _drop(self._table(name))

        # Recreate tables
        self._create_tables()

    async def health_check(self) -> bool:
        """Check if database is healthy.

        Returns:
            True if database is healthy, False otherwise

        """
        try:
            if not self._initialized:
                await self.initialize()
            # Simple query to test connection
            self.conn.execute("SELECT 1").fetchone()
            return True
        except Exception:
            logger.exception("Health check failed")
            return False

    async def generate_session_differential(
        self,
        session_id: str,
        window_hours: int = 24,
    ) -> dict[str, t.Any]:
        """Generate a 'session learning report' for the given session_id.

        Pure read over v2 tables; no new writes. The differential summarizes
        what memories were created, reinforced, contradicted, or had new
        causal links attributed to this session within the time window.

        Args:
            session_id: Session identifier to scope the report.
            window_hours: How far back to look (default 24 hours).

        Returns:
            Dictionary with keys:
            - session_id: Echo of the input.
            - window_hours: Echo of the input.
            - new_memory_count: Count of new memories in the window.
            - new_memories: Row dicts for those memories.
            - reinforced_memories: ``[{memory_id, access_count}, ...]``
              for memories accessed more than once in the window.
            - contradictions: ``[]`` (placeholder; NLP detection is out of
              scope for v1).
            - new_causal_links: ``[]`` (placeholder; will be wired up in
              Phase 2 Feature #3).
            - generated_at: ISO-8601 UTC timestamp of report generation.
        """
        if not self._initialized:
            await self.initialize()

        # New memories: rows in conversations_v2 with matching session_id
        # and timestamp inside the window.
        new_memories_result = self.conn.execute(
            """
            SELECT id, content, category, subcategory, project, namespace,
                   timestamp, session_id, importance_score
            FROM conversations_v2
            WHERE session_id = ?
              AND timestamp > now() - INTERVAL '1 hour' * ?
            ORDER BY timestamp DESC
            """,
            [session_id, window_hours],
        )
        new_memories_columns = [c[0] for c in (new_memories_result.description or [])]
        new_memories_rows = new_memories_result.fetchall()
        new_memories: list[dict[str, t.Any]] = [
            dict(zip(new_memories_columns, row, strict=False))
            for row in new_memories_rows
        ]
        new_memory_ids = [row["id"] for row in new_memories]

        # Reinforced: memories in this session whose id appears in
        # memory_access_log more than once during the window. We build
        # a comma-separated IN-list to avoid DuckDB's bind semantics
        # for ``ANY(?)`` lists.
        reinforced: list[dict[str, t.Any]] = []
        if new_memory_ids:
            placeholders = ",".join(["?"] * len(new_memory_ids))
            reinforced_rows = self.conn.execute(
                f"""
                SELECT memory_id, COUNT(*) AS access_count
                FROM memory_access_log
                WHERE memory_id IN ({placeholders})
                  AND timestamp > now() - INTERVAL '1 hour' * ?
                GROUP BY memory_id
                HAVING COUNT(*) > 1
                """,
                [*new_memory_ids, window_hours],
            ).fetchall()
            reinforced = [
                {"memory_id": row[0], "access_count": int(row[1])}
                for row in reinforced_rows
            ]

        # Contradictions: NLP-based detection is out of scope for v1.
        contradictions: list[dict[str, t.Any]] = []
        # New causal links: wired up in Phase 2 Feature #3.
        new_causal_links: list[dict[str, t.Any]] = []

        return {
            "session_id": session_id,
            "window_hours": window_hours,
            "new_memory_count": len(new_memory_ids),
            "new_memories": new_memories,
            "reinforced_memories": reinforced,
            "contradictions": contradictions,
            "new_causal_links": new_causal_links,
            "generated_at": datetime.now(UTC).isoformat(),
        }

    # ========================================================================
    # Per-project peer modeling (Phase 1.5 Feature #2: Honcho)
    # ========================================================================
    # ACL: the adapter exposes data-layer methods without permission
    # checks. Tool/agent callers MUST verify ``peer_models:read`` before
    # calling ``get_peer_model`` / ``peer_context`` and ``peer_models:write``
    # before calling ``update_peer_model``. A global user model would
    # leak preferences across projects — the composite
    # ``PRIMARY KEY (peer_id, project_id)`` in ``user_models`` enforces
    # per-project scoping at the schema level. See
    # ``session_buddy.memory.peer_modeling`` for the full ACL contract.

    async def get_peer_model(
        self, peer_id: str, project_id: str
    ) -> dict[str, t.Any] | None:
        """Return the row for ``(peer_id, project_id)`` or None.

        Phase 1.5 #2. Read miss returns None; the row is NOT created
        on read. Use :meth:`update_peer_model` to create a row.
        """
        if not self._initialized:
            await self.initialize()
        return get_peer_model(self.conn, peer_id=peer_id, project_id=project_id)

    async def update_peer_model(
        self,
        peer_id: str,
        project_id: str,
        *,
        representation_text: str | None = None,
        model: str = "heuristic",
    ) -> str:
        """Insert or update the peer model for ``(peer_id, project_id)``.

        Phase 1.5 #2. On the first call for a peer, this synthesizes a
        representation from the peer's recent memories in this project
        (heuristic; no LLM cost). On subsequent calls, the
        ``evidence_count`` is incremented and the ``representation_text``
        is refreshed (heuristically, or from the caller's
        ``representation_text`` arg when the Conscious Agent runs an
        LLM-driven synthesis).

        The composite ``PRIMARY KEY (peer_id, project_id)`` makes the
        upsert race-safe via DuckDB's ``ON CONFLICT`` clause — two
        workers updating the same peer is last-writer-wins on the row,
        which is acceptable because both writers produce equivalent
        representations from the same evidence.

        Returns:
            The ``representation_text`` that was stored.
        """
        if not self._initialized:
            await self.initialize()
        return upsert_peer_model(
            self.conn,
            peer_id=peer_id,
            project_id=project_id,
            representation_text=representation_text,
            model=model,
        )

    async def peer_context(
        self,
        peer_id: str,
        project_id: str,
        *,
        recent_limit: int = 5,
        target_peer_id: str | None = None,
    ) -> dict[str, t.Any]:
        """Bundle a peer's representation + recent memories into one dict.

        Phase 1.5 #2. When ``target_peer_id`` is set, the response also
        includes a ``target_peer`` field with that peer's model
        (useful for agent-vs-user theory of mind).

        Returns a dict with keys: ``peer_id``, ``project_id``,
        ``representation_text``, ``last_updated``, ``evidence_count``,
        ``model``, ``recent_memories``, ``target_peer``.
        """
        if not self._initialized:
            await self.initialize()
        return build_peer_context(
            self.conn,
            peer_id=peer_id,
            project_id=project_id,
            recent_limit=recent_limit,
            target_peer_id=target_peer_id,
        )

    # ========================================================================
    # Causal Memory Chains (Phase 1.5 Feature #3)
    # ========================================================================
    # The causal graph is a directed, weighted, ``link_origin``-tagged
    # network of "A caused B" relationships between memory rows. Two
    # flavors: ``observed`` (ground truth from a transcript
    # ``parentUuid`` chain, manual note, or a tool that asserts
    # "A caused B") and ``inferred`` (heuristic guess from same-
    # project co-occurrence + category overlap + time decay). Per
    # the plan, inference is LLM-free — pure DuckDB queries.
    #
    # See ``session_buddy.memory.causal`` for the heuristic and
    # the evidence-weight formula.

    async def record_observed_link(
        self,
        from_id: str,
        to_id: str,
        link_type: str,
        evidence: float,
    ) -> str:
        """Record an observed causal link from ``from_id`` to ``to_id``.

        Phase 1.5 #3. Self-links (``from_id == to_id``) are rejected
        with ``ValueError``. Calling with the same ``(from_id, to_id)``
        pair upserts (same ULID), bumping ``last_evidence_at`` and
        updating ``evidence``.

        Returns the link's id (a fresh ULID on insert; same id on
        upsert).
        """
        if not self._initialized:
            await self.initialize()
        return _record_observed_link(
            self.conn,
            from_id=from_id,
            to_id=to_id,
            link_type=link_type,
            evidence=evidence,
        )

    async def infer_causal_links_for(
        self,
        memory_id: str,
        *,
        lookback_limit: int = 20,
    ) -> list[dict[str, t.Any]]:
        """Infer causal links FROM prior memories TO ``memory_id``.

        Phase 1.5 #3. LLM-free heuristic: looks at the last
        ``lookback_limit`` same-project memories with
        ``timestamp < memory_id.timestamp``, computes an evidence
        weight from category overlap and time decay, and persists
        any link with ``evidence > 0.5`` as ``link_origin='inferred'``.

        Returns the list of newly inferred links.
        """
        if not self._initialized:
            await self.initialize()
        return _infer_causal_links_for(
            self.conn,
            memory_id=memory_id,
            lookback_limit=lookback_limit,
        )

    async def causal_chain(
        self,
        start_id: str,
        *,
        max_depth: int = 3,
    ) -> list[dict[str, t.Any]]:
        """BFS-walk the causal graph from ``start_id`` up to ``max_depth``.

        Phase 1.5 #3. Cycle-safe via a visited set keyed on the
        destination ``to_id``. Returns a list of walked edges, each
        with ``from_id``, ``to_id``, ``link_type``, ``evidence``,
        ``link_origin``, ``depth`` (hop count from ``start_id``).
        An isolated start returns ``[]``.
        """
        if not self._initialized:
            await self.initialize()
        return _walk_causal_chain(self.conn, start_id=start_id, max_depth=max_depth)

    async def prune_causal_links_older_than(self, *, days: int = 90) -> int:
        """Delete causal links stale for ``days``. Returns count.

        Phase 1.5 #3. The Conscious Agent calls this as a periodic
        cleanup. ``record_observed_link`` bumps ``last_evidence_at``
        so reused links survive another full window.
        """
        if not self._initialized:
            await self.initialize()
        return _prune_causal_links_older_than(self.conn, days=days)

    # ========================================================================
    # Skill Distillation (Phase 1.5 Feature #6)
    # ========================================================================
    # A "skill" is a learnable pattern extracted from observed session
    # activity: "for problems like X, try Y because Z worked in N prior
    # cases." The data layer is LLM-optional; the LLM path (Conscious
    # Agent) is an enhancement, not a dependency. Per the plan's LLM
    # Cost Ceiling: 100 calls/week cap, $Y/week (TBD with ops).
    #
    # See ``session_buddy.skills.distiller`` for the heuristic.

    async def distill_skills_now(
        self,
        *,
        evidence_threshold: int = _DEFAULT_EVIDENCE_THRESHOLD,
        model: str = _HEURISTIC_MODEL,
    ) -> list[dict[str, t.Any]]:
        """Distill skills from current session activity.

        Phase 1.5 #6. The first 10 distilled skills are sampled for
        human review (per the plan's quality gate). The function
        is idempotent on the same data — a re-run produces
        duplicate rows. The Conscious Agent is responsible for
        scheduling cadence and dedup.

        The importance floor (>= 0.7) is enforced by the CHECK
        constraint; the application filter is the first line of
        defense, the constraint is the second.
        """
        if not self._initialized:
            await self.initialize()
        return _distill_skills(
            self.conn,
            evidence_threshold=evidence_threshold,
            model=model,
        )

    async def search_distilled_skills(
        self,
        *,
        query: str = "",
        limit: int = 5,
    ) -> list[dict[str, t.Any]]:
        """Search distilled skills by problem_pattern / approach / because.

        Phase 1.5 #6. An empty ``query`` returns the top ``limit``
        skills by ``importance_score DESC, last_reinforced_at DESC``.
        A non-empty ``query`` does a case-insensitive substring
        match across the three text fields.

        LLM-based semantic search is a future Conscious Agent
        enhancement; the data layer is a thin LIKE wrapper.
        """
        if not self._initialized:
            await self.initialize()
        return _search_distilled_skills(self.conn, query=query, limit=limit)

    async def reinforce_skill(self, *, skill_id: str) -> bool:
        """Bump ``evidence_count`` + ``last_reinforced_at`` for a skill.

        Phase 1.5 #6. Returns ``True`` if the row existed and was
        updated, ``False`` if no row matched (idempotent no-op
        for unknown ids).
        """
        if not self._initialized:
            await self.initialize()
        return _reinforce_skill(self.conn, skill_id=skill_id)


# Alias for backward compatibility
ReflectionDatabase = ReflectionDatabaseAdapterOneiric


__all__ = [
    "ReflectionDatabase",
    "ReflectionDatabaseAdapterOneiric",
]
