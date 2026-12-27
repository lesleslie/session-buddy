"""CRUD operations for reflections and conversations.

Provides low-level database storage operations with proper
encoding/decoding and embedding support.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import typing
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol, cast

if TYPE_CHECKING:
    import duckdb

from session_buddy.memory.embedding_dim import (
    DEFAULT_EMBEDDING_DIM,
    coerce_embedding,
    read_live_embedding_width,
)

logger = logging.getLogger(__name__)

# UUID7 generator for conversation and reflection IDs
from uuid import uuid7

# Text encoding constants for Unicode support
_SURROGATE_PREFIX = "__SB64__"

# The table that holds reflections.
#
# The v2 schema promotion (commit cebc6a79) moved reflection storage to
# ``reflections_v2``. The legacy ``reflections`` table still exists in the
# schema -- and still carries its indexes -- but nothing writes to it, so a
# legacy read of that name returns an empty set rather than raising. That
# made a hard-coded table name a live trap: a legacy search for a row that
# demonstrably existed returned "no results" with nothing to indicate why.
#
# Every legacy read and write resolves the table through this constant, so
# the two halves of the legacy module cannot drift apart again. The
# Oneiric adapter does the same thing through its own ``_table()`` helper.
REFLECTIONS_TABLE = "reflections_v2"

# Same story for conversations. ``schema.py`` creates only the v2 tables --
# its ``create_conversations_table``/``create_reflections_table`` helpers are
# no-op shims that defer to ``schema_v2_sql()`` -- so the legacy table names
# do not even exist on a freshly initialised database. A legacy write to
# ``conversations`` therefore failed outright with
# "Table with name conversations does not exist! Did you mean
# conversations_v2?" rather than silently doing nothing.
CONVERSATIONS_TABLE = "conversations_v2"


class SupportsGetConn(Protocol):
    """Protocol for objects that support _get_conn method."""

    def _get_conn(self) -> duckdb.DuckDBPyConnection: ...


def has_get_conn(obj: Any) -> bool:
    """Check if object has _get_conn method."""
    return hasattr(obj, "_get_conn")


def _encode_text_for_db(text: str) -> str:
    """Encode text for database storage, handling Unicode edge cases.

    Args:
        text: Input text to encode

    Returns:
        Encoded text safe for database storage

    Example:
        >>> encoded = _encode_text_for_db("Hello 𝕌𝕟𝕚𝕔𝕠𝕕𝕖")
        >>> assert "\\x00" not in encoded
    """
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        # Handle surrogate pairs for database compatibility
        data = text.encode("utf-8", "surrogatepass")
        return _SURROGATE_PREFIX + base64.b64encode(data).decode("ascii")


def _decode_text_from_db(text: str) -> str:
    """Decode text from database storage.

    Args:
        text: Text from database

    Returns:
        Decoded original text
    """
    if text.startswith(_SURROGATE_PREFIX):
        data = base64.b64decode(text[len(_SURROGATE_PREFIX) :])
        return data.decode("utf-8", "surrogatepass")
    return text


def _serialize_metadata(metadata: dict[str, Any] | None) -> str | None:
    """Serialize metadata to JSON string.

    Args:
        metadata: Metadata dictionary or None

    Returns:
        JSON string or None
    """
    if not metadata:
        return None

    try:
        return json.dumps(metadata)
    except (TypeError, ValueError, OverflowError, RecursionError) as e:
        logger.warning(f"Failed to serialize metadata: {e}")
        return None


def _parse_metadata(metadata_str: str | None) -> dict[str, Any]:
    """Parse metadata from JSON string.

    Args:
        metadata_str: JSON string or None

    Returns:
        Parsed metadata dictionary
    """
    if not metadata_str:
        return {}

    try:
        return cast(dict[str, Any], json.loads(metadata_str))
    except TypeError, ValueError:
        logger.warning(f"Failed to parse metadata: {metadata_str[:100]}...")
        return {}


def _table_columns(conn: Any, table_name: str) -> set[str]:
    """Return the set of column names for a table, if available."""
    try:
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: sqlalchemy-execute-raw-query, python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        rows = conn.execute(f"PRAGMA table_info('{table_name}')").fetchall()
    except Exception:
        logger.exception("Failed to inspect table columns")
        return set()

    columns: set[str] = set()
    for row in rows:
        if len(row) > 1:
            columns.add(str(row[1]))
    return columns


def _validated_embedding(
    conn: Any,
    table_name: str,
    embedding: list[float] | None,
    db: Any,
) -> list[float] | None:
    """Validate an embedding against the live column width before writing.

    A missing or wrong-width vector is rejected with ``ValueError`` so no
    degraded row is stored. The only escape hatch is an explicit
    ``enable_embeddings=False`` on the owning database object, in which case
    a ``None`` embedding is allowed through.
    """
    if embedding is None and not getattr(db, "enable_embeddings", True):
        return None
    expected_width = read_live_embedding_width(conn, table_name)
    if expected_width is None:
        expected_width = int(getattr(db, "embedding_dim", DEFAULT_EMBEDDING_DIM))
    return coerce_embedding(embedding, expected_width)


async def store_conversation(
    db: duckdb.DuckDBPyConnection | Any,
    content: str,
    metadata: dict[str, Any],
    embedding: list[float] | None,
    is_temp_db: bool = False,
    lock: Any = None,
    *,
    source_type: str | None = None,
    turn_parent_id: str | None = None,
    causal_parent_id: str | None = None,
    category: str = "context",
    conversation_id: str | None = None,
) -> str:
    """Store a conversation in the database.

    Args:
        db: Database connection (or ReflectionDatabase instance)
        content: Conversation content
        metadata: Optional metadata dictionary
        embedding: Pre-generated embedding vector. Required unless
            embeddings are explicitly disabled on ``db``.
        is_temp_db: Whether this is an in-memory temp DB
        lock: Optional lock for thread-safe temp DB access
        source_type: Optional provenance tag (must match the schema's
            allowed values when supplied)
        turn_parent_id: Optional parent turn ID in a transcript chain
        causal_parent_id: Optional causal parent memory ID
        category: Conversation category (defaults to ``context``)
        conversation_id: Optional explicit canonical ID; otherwise UUID7-derived

    Returns:
        Conversation ID

    Raises:
        ValueError: The embedding is missing or does not match the live
            column width.

    Example:
        >>> from session_buddy.reflection import ReflectionDatabase
        >>> db = ReflectionDatabase()
        >>> await db.initialize()
        >>> vector = [0.0] * 1024  # a canonical-width embedding
        >>> conv_id = await store_conversation(
        ...     db, "Hello world", {"project": "test"}, vector
        ... )

        Pass ``None`` only with an explicitly disabled store
        (``ReflectionDatabase(enable_embeddings=False)``); otherwise a
        missing or wrong-width embedding raises ``ValueError``.
    """
    # Generate the conversation ID.
    #
    # Every load-bearing primary key in this project is a UUID7 rendered as
    # 32 lowercase hex characters -- see
    # ``tests/integration/test_uuid7_consolidation.py::test_uuid7_pk_enforced``.
    # This path used to mint an MD5 digest of the content and a timestamp,
    # which is the same width but not a UUID7 (and collides when the same
    # content was stored twice in the same clock tick).
    if conversation_id is None:
        conversation_id = uuid7().hex
    else:
        conversation_id = conversation_id.strip()
        if not conversation_id:
            raise ValueError("conversation_id must be a non-empty string")

    # Encode content for database
    db_content = _encode_text_for_db(content)

    # Insert into database
    #
    # There is no ``conversation_ulid`` column to consider: migration V6
    # renamed it to ``id`` and the UUID7 consolidation replaced the ULID
    # contract outright, so the old "does this schema still have the ULID
    # column" branch could never be taken on any migrated schema.
    #
    # ``category`` is the one NOT NULL column in the v2 schema that has no
    # DEFAULT, so it has to be supplied. The adapter writes the same
    # fallback value for it.
    def _store() -> None:
        # Resolve the connection INSIDE the worker thread: a DuckDB
        # connection is not thread-safe, and ReflectionDatabase hands out
        # one connection per thread (ReflectionDatabase._get_conn).
        # Resolving it on the calling thread and using it from the
        # executor made concurrent writes share one connection, which the
        # DuckDB client refuses ("connection is busy with another call").
        conn = db if hasattr(db, "execute") else typing.cast(Any, db)._get_conn()
        validated_embedding = _validated_embedding(
            conn, CONVERSATIONS_TABLE, embedding, db
        )
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: sqlalchemy-execute-raw-query, python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        conn.execute(
            f"""
            INSERT INTO {CONVERSATIONS_TABLE} (
                id, content, embedding, category, project, timestamp, metadata,
                source_type, turn_parent_id, causal_parent_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                conversation_id,
                db_content,
                validated_embedding,
                category or "context",
                metadata.get("project") if metadata else None,
                datetime.now(UTC),
                _serialize_metadata(metadata),
                source_type,
                turn_parent_id,
                causal_parent_id,
            ],
        )
        if source_type is not None:
            meta = metadata
            conn.execute(
                """
                INSERT INTO memory_provenance
                    (id, memory_id, source_type, source_ref, model)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    uuid7().hex,
                    conversation_id,
                    source_type,
                    meta.get("source_session"),
                    meta.get("model"),
                ],
            )

    if is_temp_db and lock:
        # For temp DB, use lock to protect database operations
        with lock:
            _store()
    else:
        # For normal file-based DB, run in executor for thread safety
        await asyncio.get_event_loop().run_in_executor(None, _store)

    return conversation_id


async def store_reflection(
    db: duckdb.DuckDBPyConnection | Any,
    content: str,
    tags: list[str] | None,
    metadata: dict[str, Any],
    embedding: list[float] | None,
    is_temp_db: bool = False,
    lock: Any = None,
) -> str:
    """Store a reflection in the database.

    Args:
        db: Database connection (or ReflectionDatabase instance)
        content: Reflection content
        tags: Optional tags for categorization
        metadata: Optional metadata dictionary
        embedding: Pre-generated embedding vector. Required unless
            embeddings are explicitly disabled on ``db``.
        is_temp_db: Whether this is an in-memory temp DB
        lock: Optional lock for thread-safe temp DB access

    Returns:
        Reflection ID

    Raises:
        TypeError: If content is None
        ValueError: The embedding is missing or does not match the live
            column width.

    Example:
        >>> from session_buddy.reflection import ReflectionDatabase
        >>> db = ReflectionDatabase()
        >>> await db.initialize()
        >>> vector = [0.0] * 1024  # a canonical-width embedding
        >>> refl_id = await store_reflection(
        ...     db, "Important insight", ["ai", "ml"], {}, vector
        ... )

        Pass ``None`` only with an explicitly disabled store
        (``ReflectionDatabase(enable_embeddings=False)``); otherwise a
        missing or wrong-width embedding raises ``ValueError``.
    """
    if content is None:
        msg = "content cannot be None"
        raise TypeError(msg)

    # Generate reflection ID.
    #
    # The project consolidated on UUID7 for every load-bearing primary key
    # (see ``tests/integration/test_uuid7_consolidation.py::test_uuid7_pk_enforced``):
    # 32 lowercase hex chars, never a 26-character ULID. The adapter mints
    # ``uuid7().hex``; this path used to mint an MD5 digest, which is the
    # same width but not a UUID7.
    reflection_id = uuid7().hex

    # Encode content for database
    db_content = _encode_text_for_db(content)

    tags_list = tags or []

    # Insert into database
    #
    # There is no ``reflection_ulid`` column to consider: migration V6
    # renamed it to ``id``, and the UUID7 consolidation replaced the ULID
    # contract outright. The old "does this schema still have the ULID
    # column" branch could therefore never be taken on any migrated schema.
    #
    # ``category`` is the one NOT NULL column in the v2 schema that has no
    # DEFAULT, so it has to be supplied. The adapter writes the same
    # fallback value for it, and ``MIGRATION_SQL`` backfills migrated rows
    # with it too.
    def _store() -> None:
        # Resolve the connection INSIDE the worker thread: a DuckDB
        # connection is not thread-safe, and ReflectionDatabase hands out
        # one connection per thread (ReflectionDatabase._get_conn).
        # Resolving it on the calling thread and using it from the
        # executor made concurrent writes share one connection, which the
        # DuckDB client refuses ("connection is busy with another call").
        conn = db if hasattr(db, "execute") else typing.cast(Any, db)._get_conn()
        validated_embedding = _validated_embedding(
            conn, REFLECTIONS_TABLE, embedding, db
        )
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: sqlalchemy-execute-raw-query, python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        conn.execute(
            f"""
            INSERT INTO {REFLECTIONS_TABLE} (id, content, embedding, category, project, tags, timestamp, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                reflection_id,
                db_content,
                validated_embedding,
                "context",
                metadata.get("project") if metadata else None,
                tags_list,
                datetime.now(UTC),
                _serialize_metadata(metadata),
            ],
        )

    if is_temp_db and lock:
        # For temp DB, use lock to protect database operations
        with lock:
            _store()
    else:
        # For normal file-based DB, run in executor for thread safety
        await asyncio.get_event_loop().run_in_executor(None, _store)

    return reflection_id


async def get_conversation(
    db: duckdb.DuckDBPyConnection | Any,
    conv_id: str,
    is_temp_db: bool = False,
    lock: Any = None,
) -> dict[str, Any] | None:
    """Get a conversation by ID.

    Args:
        db: Database connection (or ReflectionDatabase instance)
        conv_id: Conversation ID
        is_temp_db: Whether this is an in-memory temp DB
        lock: Optional lock for thread-safe temp DB access

    Returns:
        Conversation dict or None if not found

    Example:
        >>> conv = await get_conversation(db, "abc123")
        >>> if conv:
        ...     print(conv["content"])
    """

    def _get() -> dict[str, Any] | None:
        # Resolve the connection INSIDE the worker thread: a DuckDB
        # connection is not thread-safe, and ReflectionDatabase hands out
        # one connection per thread (ReflectionDatabase._get_conn).
        # Resolving it on the calling thread and using it from the
        # executor made concurrent reads share one connection, which the
        # DuckDB client refuses ("connection is busy with another call").
        conn = db if hasattr(db, "execute") else typing.cast(Any, db)._get_conn()
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: sqlalchemy-execute-raw-query, python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        result = conn.execute(
            f"""
            SELECT id, content, embedding, project, timestamp, metadata
            FROM {CONVERSATIONS_TABLE}
            WHERE id = ?
            """,
            [conv_id],
        ).fetchone()

        if not result:
            return None

        return {
            "id": result[0],
            "content": _decode_text_from_db(result[1]),
            "embedding": result[2],
            "project": result[3],
            "timestamp": result[4],
            "metadata": _parse_metadata(result[5]),
        }

    if is_temp_db and lock:
        with lock:
            return _get()
    else:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _get)


async def get_reflection(
    db: duckdb.DuckDBPyConnection | Any,
    refl_id: str,
    is_temp_db: bool = False,
    lock: Any = None,
) -> dict[str, Any] | None:
    """Get a reflection by ID.

    Args:
        db: Database connection (or ReflectionDatabase instance)
        refl_id: Reflection ID (UUID7, as 32 lowercase hex characters)
        is_temp_db: Whether this is an in-memory temp DB
        lock: Optional lock for thread-safe temp DB access

    Returns:
        Reflection dict or None if not found

    Example:
        >>> from session_buddy.reflection import ReflectionDatabase
        >>> db = ReflectionDatabase()
        >>> await db.initialize()
        >>> # Query by the reflection's UUID7 id
        >>> refl = await get_reflection(db, "0198f0a1b2c3d4e5f60718293a4b5c6d")

    """

    def _get() -> dict[str, Any] | None:
        # Resolve the connection INSIDE the worker thread: a DuckDB
        # connection is not thread-safe, and ReflectionDatabase hands out
        # one connection per thread (ReflectionDatabase._get_conn).
        # Resolving it on the calling thread and using it from the
        # executor made concurrent reads share one connection, which the
        # DuckDB client refuses ("connection is busy with another call").
        conn = db if hasattr(db, "execute") else typing.cast(Any, db)._get_conn()
        # DuckDB connection, not SQLAlchemy; the only interpolated
        # value is a module-level table-name constant.
        # nosemgrep: sqlalchemy-execute-raw-query, python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
        result = conn.execute(
            f"""
            SELECT id, content, embedding, project, tags, timestamp, metadata
            FROM {REFLECTIONS_TABLE}
            WHERE id = ?
            """,
            [refl_id],
        ).fetchone()

        if not result:
            return None

        return {
            "id": result[0],
            "content": _decode_text_from_db(result[1]),
            "embedding": result[2],
            "project": result[3],
            "tags": result[4] or [],
            "timestamp": result[5],
            "metadata": _parse_metadata(result[6]),
        }

    if is_temp_db and lock:
        with lock:
            return _get()
    else:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _get)


async def store_code_graph(
    db: duckdb.DuckDBPyConnection | Any,
    repo_path: str,
    commit_hash: str,
    indexed_at: str,
    nodes_count: int,
    graph_data: dict[str, Any],
    metadata: dict[str, Any] | None = None,
    lock: Any = None,
) -> str:
    """Store a code graph from Mahavishnu in the reflection database.

    Args:
        db: Database connection (or ReflectionDatabase instance)
        repo_path: Path to the repository
        commit_hash: Git commit hash
        indexed_at: When indexing was completed (ISO timestamp string)
        nodes_count: Number of nodes in the code graph
        graph_data: Code graph data (nodes, edges, etc.)
        metadata: Optional metadata dictionary
        lock: Optional lock for thread-safe temp DB access

    Returns:
        Code graph ID (repo_path + commit_hash)

    Example:
        >>> from session_buddy.reflection import ReflectionDatabase
        >>> db = ReflectionDatabase()
        >>> await db.initialize()
        >>> graph_id = await store_code_graph(
        ...     db,
        ...     "/path/to/repo",
        ...     "abc123",
        ...     "2025-02-03T12:00:00Z",
        ...     1234,
        ...     {"nodes": [...], "edges": [...]}
        ... )
    """
    # Generate unique ID (repo_path + commit_hash)
    code_graph_id = f"{repo_path}:{commit_hash}"

    # Serialize graph data to JSON
    graph_json = json.dumps(graph_data)

    # Serialize metadata
    metadata_json = _serialize_metadata(metadata or {})

    # Insert into database
    def _store() -> None:
        # Resolve the connection INSIDE the worker thread: a DuckDB
        # connection is not thread-safe, and ReflectionDatabase hands out
        # one connection per thread (ReflectionDatabase._get_conn).
        # Resolving it on the calling thread and using it from the
        # executor made concurrent writes share one connection, which the
        # DuckDB client refuses ("connection is busy with another call").
        conn = db if hasattr(db, "execute") else typing.cast(Any, db)._get_conn()
        conn.execute(
            """
            INSERT OR REPLACE INTO code_graphs
            (id, repo_path, commit_hash, indexed_at, nodes_count, graph_data, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                code_graph_id,
                repo_path,
                commit_hash,
                indexed_at,
                nodes_count,
                graph_json,
                metadata_json,
            ],
        )

    if lock:
        with lock:
            _store()
    else:
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, _store)

    return code_graph_id


async def get_code_graph(
    db: duckdb.DuckDBPyConnection | Any,
    repo_path: str,
    commit_hash: str,
    is_temp_db: bool = False,
    lock: Any = None,
) -> dict[str, Any] | None:
    """Get a code graph by repo path and commit hash.

    Args:
        db: Database connection (or ReflectionDatabase instance)
        repo_path: Path to the repository
        commit_hash: Git commit hash
        is_temp_db: Whether this is an in-memory temp DB
        lock: Optional lock for thread-safe temp DB access

    Returns:
        Code graph dict or None if not found
    """
    import json

    def _get() -> dict[str, Any] | None:
        # Resolve the connection INSIDE the worker thread: a DuckDB
        # connection is not thread-safe, and ReflectionDatabase hands out
        # one connection per thread (ReflectionDatabase._get_conn).
        # Resolving it on the calling thread and using it from the
        # executor made concurrent reads share one connection, which the
        # DuckDB client refuses ("connection is busy with another call").
        conn = db if hasattr(db, "execute") else typing.cast(Any, db)._get_conn()
        result = conn.execute(
            """
            SELECT repo_path, commit_hash, nodes_count, graph_data, metadata
            FROM code_graphs
            WHERE repo_path = ? AND commit_hash = ?
            """,
            [repo_path, commit_hash],
        ).fetchone()

        if not result:
            return None

        return {
            "repo_path": result[0],
            "commit_hash": result[1],
            "nodes_count": result[2],
            "graph_data": json.loads(result[3]) if result[3] else {},
            "metadata": json.loads(result[4]) if result[4] else {},
        }

    if is_temp_db and lock:
        with lock:
            return _get()
    else:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, _get)


async def list_code_graphs(
    db: duckdb.DuckDBPyConnection | Any,
    repo_path: str | None = None,
    limit: int = 100,
    is_temp_db: bool = False,
    lock: Any = None,
) -> dict[str, Any]:
    """List code graphs with optional filtering.

    Args:
        db: Database connection (or ReflectionDatabase instance)
        repo_path: Optional filter by repository path
        limit: Maximum number of results
        is_temp_db: Whether this is an in-memory temp DB
        lock: Optional lock for thread-safe temp DB access

    Returns:
        Dict with list of code graphs
    """

    def _query() -> list[dict[str, Any]]:
        # Resolve the connection INSIDE the worker thread: a DuckDB
        # connection is not thread-safe, and ReflectionDatabase hands out
        # one connection per thread (ReflectionDatabase._get_conn).
        # Resolving it on the calling thread and using it from the
        # executor made concurrent reads share one connection, which the
        # DuckDB client refuses ("connection is busy with another call").
        conn = db if hasattr(db, "execute") else typing.cast(Any, db)._get_conn()
        if repo_path:
            result = conn.execute(
                """
                SELECT repo_path, commit_hash, nodes_count
                FROM code_graphs
                WHERE repo_path = ?
                ORDER BY indexed_at DESC
                LIMIT ?
                """,
                [repo_path, limit],
            ).fetchall()
        else:
            result = conn.execute(
                """
                SELECT repo_path, commit_hash, nodes_count
                FROM code_graphs
                ORDER BY indexed_at DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()

        return [
            {
                "repo_path": row[0],
                "commit_hash": row[1],
                "nodes_count": row[2],
            }
            for row in result
        ]

    if is_temp_db and lock:
        with lock:
            graphs = _query()
    else:
        loop = asyncio.get_event_loop()
        graphs = await loop.run_in_executor(None, _query)

    return {
        "status": "success",
        "count": len(graphs),
        "code_graphs": graphs,
    }
