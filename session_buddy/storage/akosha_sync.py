"""Hybrid sync orchestrator for cloud and direct HTTP sync.

Cloud sync is used when a cloud bucket is configured; HTTP sync is used when
no cloud is configured or when explicitly forced. A failed cloud upload does
not fall back to HTTP: the HTTP path talks to Akosha, not the cloud bucket.

Example:
    >>> config = AkoshaSyncConfig.from_settings(settings)
    >>> hybrid = HybridAkoshaSync(config)
    >>> result = await hybrid.sync_memories()
    >>> print(result['method'])
    'cloud'  # or 'http' when no cloud is configured
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

import httpx2 as httpx
from mcp.shared.exceptions import MCPError
from mcp_common.clients import MCPClientError

from session_buddy.memory.duckdb_open import open_healthy_duckdb
from session_buddy.paths import data_dir, state_dir
from session_buddy.storage.akosha_config import AkoshaSyncConfig
from session_buddy.storage.akosha_mcp import (
    AKOSHA_BATCH_STORE_MEMORIES_TOOL,
    AKOSHA_DEFAULT_MCP_URL,
    AKOSHA_STORE_MEMORY_TOOL,
    AkoshaMCPClient,
    resolve_akosha_mcp_url,
)
from session_buddy.storage.cloud_sync import CloudSyncMethod
from session_buddy.storage.sync_protocol import (
    HTTPSyncError,
    HybridSyncError,
    SyncMethod,
)
from session_buddy.utils.error_management import _get_logger

if TYPE_CHECKING:
    from pathlib import Path

    import duckdb

logger = _get_logger()

# Default batch size for akosha_batch_store_memories
DEFAULT_BATCH_SIZE = 100

# Maximum retry attempts for HTTP requests
MAX_RETRIES = 3

# Base delay for exponential backoff (seconds)
BASE_BACKOFF_DELAY = 1.0

#: Source types that identify the originating harness for a conversation.
_SOURCE_TYPE_HARNESS: dict[str, str] = {
    "pax_session": "pax",
    "claude_code": "claude",
}


def _parse_conversation_metadata(value: Any) -> dict[str, Any]:
    """Decode the conversations_v2 ``metadata`` JSON column defensively."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _conversation_harness(conv: dict[str, Any]) -> str | None:
    """Resolve the origin harness from metadata, then ``source_type``.

    The shared memory-projection profile does not yet carry a ``harness``
    field; record it in the payload constructed here so recall can filter by
    origin. Akosha's lineage-field allowlist must be widened to preserve it
    across its MCP ingest.
    """
    metadata = conv.get("metadata")
    if isinstance(metadata, str):
        metadata = _parse_conversation_metadata(metadata)
    if isinstance(metadata, dict):
        harness = metadata.get("harness")
        if isinstance(harness, str) and harness.strip():
            return harness.strip()
    explicit = conv.get("harness")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    source_type = conv.get("source_type")
    if isinstance(source_type, str):
        return _SOURCE_TYPE_HARNESS.get(source_type)
    return None


def _unsupported_kg_message(entities: int, relationships: int) -> str:
    return (
        "unsupported: Akosha has no MCP tool for knowledge-graph writes; "
        f"skipped {entities} entities and {relationships} relationships"
    )


def _summarize_failure_errors(errors: list[Any]) -> str:
    first = errors[0]
    detail = first.get("error", str(first)) if isinstance(first, dict) else str(first)
    if len(errors) == 1:
        return str(detail)
    return f"{len(errors)} upload errors; first: {detail}"


#: Statuses a receiver may return for a dry-run tool call that validated
#: without writing. Akosha's patched tools may use any of these shapes.
_DRY_RUN_OK_STATUSES = frozenset(
    {"completed", "partial", "stored", "preview", "dry_run", "validated", "ok"}
)


def _dry_run_succeeded(result: dict[str, Any]) -> bool:
    """Whether a dry-run tool result validated the rows without writing.

    A receiver that does not understand ``dry_run`` rejects the call through
    its tool schema (``status == "failed"``), which is treated as a failure
    rather than a silent write.
    """
    status = result.get("status")
    if status == "failed":
        return False
    if status in _DRY_RUN_OK_STATUSES:
        return True
    if result.get("error"):
        return False
    return any(
        key in result
        for key in ("would_write", "would_write_rows", "preview", "preview_rows")
    )


def _dry_run_counts(
    result: dict[str, Any],
    fallback_rows: list[dict[str, Any]],
) -> tuple[int, list[Any]]:
    """Extract ``(would_write count, preview rows)`` from a dry-run result.

    Accepts the preview/count field names the Akosha receiver may return and
    falls back to the locally serialized rows when the receiver validated the
    batch without echoing them back.
    """
    preview: list[Any] = []
    for key in ("preview", "preview_rows", "would_write_rows", "rows"):
        value = result.get(key)
        if isinstance(value, list):
            preview = value
            break

    would_write: int | None = None
    for key in ("would_write", "would_write_rows", "would_write_count", "validated"):
        value = result.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            would_write = value
            break
    if would_write is None:
        stored = result.get("stored")
        if isinstance(stored, int) and not isinstance(stored, bool) and stored:
            would_write = stored
    if would_write is None and preview:
        would_write = len(preview)

    error_ids = {
        str(error.get("memory_id") or error.get("id"))
        for error in result.get("errors") or []
        if isinstance(error, dict) and (error.get("memory_id") or error.get("id"))
    }
    accepted = [
        row for row in fallback_rows if str(row.get("memory_id")) not in error_ids
    ]
    if would_write is None:
        would_write = len(accepted)
    if not preview and would_write:
        preview = [
            {"memory_id": row.get("memory_id")} for row in accepted[:would_write]
        ]
    return would_write, preview


class HttpSyncMethod(SyncMethod):
    """HTTP sync method for direct upload to Akosha.

    Pushes memories directly to Akosha's MCP endpoint at ``/mcp`` using the
    registered ``akosha_store_memory`` and ``akosha_batch_store_memories``
    tools. This is intended for development environments where cloud storage
    is not configured; it is not a fallback for a failed cloud upload.

    Features:
        - Batch upload of conversations and single upload of reflections
        - Knowledge-graph records reported as unsupported (no Akosha receiver)
        - Incremental sync with change detection via timestamps
        - Retry logic with exponential backoff
        - Configurable batch size
    """

    AKOSHA_DEFAULT_URL = AKOSHA_DEFAULT_MCP_URL

    def _akosha_url(self) -> str:
        """Return the configured Akosha MCP URL (never the cloud endpoint)."""
        return resolve_akosha_mcp_url()

    def _health_url(self) -> str:
        base = self._akosha_url()
        base = base.removesuffix("/mcp")
        return f"{base}/healthz"

    def __init__(self, config: AkoshaSyncConfig) -> None:
        """Initialize HTTP sync method.

        Args:
            config: Akosha sync configuration
        """
        self.config = config
        self._last_sync_timestamp: dict[str, str] = {}
        self._sync_state_file = state_dir() / "akosha_sync_state.json"
        self._load_sync_state()

        # Database paths (same as CloudSyncMethod)
        self.reflection_db_path = data_dir() / "reflection.duckdb"
        self.knowledge_graph_db_path = data_dir() / "knowledge_graph.duckdb"

    def _open_reader(
        self, db_path: Path, config: dict[str, Any] | None = None
    ) -> duckdb.DuckDBPyConnection:
        """Open one of this process's DuckDB files for reading.

        DuckDB refuses a second connection to the same file whose
        configuration differs from the one already established, and
        ``read_only`` counts as part of that configuration. Opening the
        reflection database read-only while the reflection adapter held
        it open read-write therefore failed with "Can't open a
        connection to same database file with a different configuration",
        which silently emptied this sync -- and, through it, the
        cross-repo-work section of the session handoff.

        Each file has exactly one configuration in this process:
        ``reflection.duckdb`` is opened with
        ``allow_unsigned_extensions`` (the adapter needs unsigned vector
        extensions) and ``knowledge_graph.duckdb`` with no extra config.
        Routing every reader through ``open_healthy_duckdb`` with that
        same configuration keeps one instance per file, and also recovers
        a poisoned WAL sidecar instead of leaving the instance invalid
        on arrival.
        """
        return open_healthy_duckdb(str(db_path), config=config)

    def _load_sync_state(self) -> None:
        """Load last sync timestamps from state file."""
        try:
            if self._sync_state_file.exists():
                with self._sync_state_file.open() as f:
                    self._last_sync_timestamp = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            logger.debug(f"Could not load sync state: {e}")
            self._last_sync_timestamp = {}

    def _save_sync_state(self) -> None:
        """Save last sync timestamps to state file."""
        try:
            self._sync_state_file.parent.mkdir(parents=True, exist_ok=True)
            with self._sync_state_file.open("w") as f:
                json.dump(self._last_sync_timestamp, f, indent=2)
        except OSError as e:
            logger.warning(f"Could not save sync state: {e}")

    def is_available(self) -> bool:
        """Check if Akosha HTTP endpoint is reachable.

        Returns:
            True if Akosha server is running

        Example:
            >>> http_sync.is_available()
            True  # Akosha server reachable
        """
        # Quick check: try to connect to Akosha
        return self._check_akosha_reachable()

    def get_method_name(self) -> str:
        """Get method name for logging.

        Returns:
            Method name string
        """
        return "http"

    async def sync(
        self,
        upload_reflections: bool = True,
        upload_knowledge_graph: bool = True,
        dry_run: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Sync memories via HTTP POST to Akosha.

        This method implements batch upload of memories, reflections, and
        knowledge graph data to Akosha's MCP endpoints.

        Args:
            upload_reflections: Whether to upload reflections
            upload_knowledge_graph: Whether to upload knowledge graph
            dry_run: Rehearse the push against the live receiver. The Akosha
                store tools are called with ``dry_run=True`` so they validate
                and return what they would write without storing rows; local
                sync state is not advanced and no rows are written.
            **kwargs: Additional parameters (batch_size, incremental)

        Returns:
            Sync result dictionary with:
                - method: "http"
                - success: bool
                - memories_uploaded: int
                - reflections_uploaded: int
                - entities_uploaded: int
                - relationships_uploaded: int
                - bytes_transferred: int
                - duration_seconds: float
                - error: str | None

        Raises:
            HTTPSyncError: If HTTP sync fails
        """
        start_time = time.monotonic()
        akosha_url = self._akosha_url()
        batch_size = kwargs.get("batch_size", DEFAULT_BATCH_SIZE)
        incremental = kwargs.get("incremental", True)

        logger.info(f"Starting HTTP sync to Akosha: {akosha_url}")

        stats = self._init_sync_stats(dry_run=dry_run)
        previous_sync_state = self._last_sync_timestamp.copy()

        try:
            async with AkoshaMCPClient(
                akosha_url,
                timeout=float(self.config.upload_timeout_seconds),
            ) as client:
                await self._sync_with_client(
                    client,
                    akosha_url,
                    batch_size,
                    incremental,
                    upload_reflections,
                    upload_knowledge_graph,
                    stats,
                    dry_run=dry_run,
                )

            if not dry_run:
                self._update_sync_state()

            duration = time.monotonic() - start_time

            if dry_run:
                logger.info(
                    f"HTTP sync dry run completed: "
                    f"{stats.get('would_write', 0)} rows would be written "
                    f"in {duration:.2f}s"
                )
            else:
                logger.info(
                    f"HTTP sync completed: {stats['memories_uploaded']} memories, "
                    f"{stats['reflections_uploaded']} reflections, "
                    f"{stats['entities_uploaded']} entities, "
                    f"{stats['relationships_uploaded']} relationships, "
                    f"{stats['bytes_transferred']} bytes in {duration:.2f}s"
                )

            return self._build_sync_result(stats, duration, dry_run=dry_run)

        except (
            MCPClientError,
            MCPError,
            httpx.HTTPError,
            OSError,
            BaseExceptionGroup,
        ) as e:
            logger.error(f"Akosha MCP sync failed: {e}")
            raise HTTPSyncError(
                message=f"Akosha MCP sync failed: {e}",
                method="http",
                original=e,
            ) from e
        except Exception as e:
            logger.exception("HTTP sync failed")
            raise HTTPSyncError(
                message=f"Akosha HTTP sync failed: {e}",
                method="http",
                original=e,
            ) from e
        finally:
            if dry_run:
                self._last_sync_timestamp = previous_sync_state

    def _init_sync_stats(self, dry_run: bool = False) -> dict[str, Any]:
        """Initialize sync statistics dictionary."""
        errors: list[dict[str, Any]] = []
        stats: dict[str, Any] = {
            "memories_uploaded": 0,
            "reflections_uploaded": 0,
            "entities_uploaded": 0,
            "relationships_uploaded": 0,
            "bytes_transferred": 0,
            "errors": errors,
        }
        if dry_run:
            stats["would_write"] = 0
            stats["preview"] = []
        return stats

    async def _sync_with_client(
        self,
        client: AkoshaMCPClient,
        akosha_url: str,
        batch_size: int,
        incremental: bool,
        upload_reflections: bool,
        upload_knowledge_graph: bool,
        stats: dict[str, Any],
        dry_run: bool = False,
    ) -> None:
        """Execute all sync operations with HTTP client."""
        memories_result = await self._sync_conversations(
            client=client,
            akosha_url=akosha_url,
            batch_size=batch_size,
            incremental=incremental,
            dry_run=dry_run,
        )
        stats["memories_uploaded"] = memories_result["count"]
        stats["bytes_transferred"] += memories_result["bytes"]
        stats["errors"].extend(memories_result.get("errors", []))
        if dry_run:
            stats["would_write"] += memories_result.get("would_write", 0)
            stats["preview"].extend(memories_result.get("preview", []))

        if upload_reflections:
            reflections_result = await self._sync_reflections(
                client=client,
                akosha_url=akosha_url,
                batch_size=batch_size,
                incremental=incremental,
                dry_run=dry_run,
            )
            stats["reflections_uploaded"] = reflections_result["count"]
            stats["bytes_transferred"] += reflections_result["bytes"]
            stats["errors"].extend(reflections_result.get("errors", []))
            if dry_run:
                stats["would_write"] += reflections_result.get("would_write", 0)
                stats["preview"].extend(reflections_result.get("preview", []))

        if upload_knowledge_graph:
            kg_result = await self._sync_knowledge_graph(
                client=client,
                akosha_url=akosha_url,
                batch_size=batch_size,
                incremental=incremental,
            )
            stats["entities_uploaded"] = kg_result["entities_count"]
            stats["relationships_uploaded"] = kg_result["relationships_count"]
            stats["bytes_transferred"] += kg_result["bytes"]
            stats["errors"].extend(kg_result.get("errors", []))

    def _update_sync_state(self) -> None:
        """Update sync state on successful completion."""
        current_time = datetime.now(UTC).isoformat()
        self._last_sync_timestamp["last_sync"] = current_time
        self._save_sync_state()

    def _build_sync_result(
        self,
        stats: dict[str, Any],
        duration: float,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Build final sync result dictionary."""
        errors: list[dict[str, Any]] = stats["errors"]
        failure_errors = [
            error
            for error in errors
            if not (isinstance(error, dict) and error.get("status") == "unsupported")
        ]
        success = not failure_errors
        result: dict[str, Any] = {
            "method": "http",
            "success": success,
            "memories_uploaded": stats["memories_uploaded"],
            "reflections_uploaded": stats["reflections_uploaded"],
            "entities_uploaded": stats["entities_uploaded"],
            "relationships_uploaded": stats["relationships_uploaded"],
            "bytes_transferred": stats["bytes_transferred"],
            "duration_seconds": duration,
            "errors": errors or None,
        }
        if dry_run:
            result["dry_run"] = True
            result["would_write"] = stats.get("would_write", 0)
            result["preview"] = stats.get("preview", [])
        if not success:
            result["error"] = _summarize_failure_errors(failure_errors)
        return result

    async def _sync_conversations(
        self,
        client: AkoshaMCPClient,
        akosha_url: str,
        batch_size: int,
        incremental: bool,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Sync conversations from DuckDB to Akosha.

        Args:
            client: HTTP client instance
            akosha_url: Akosha MCP endpoint URL
            batch_size: Number of records per batch
            incremental: Only sync records modified since last sync
            dry_run: Rehearse against the receiver without writing rows

        Returns:
            Dict with count, bytes, and errors (plus would_write/preview on
            dry runs)
        """
        conversations = await self._fetch_conversations(
            incremental=incremental, batch_size=batch_size
        )

        if not conversations:
            logger.debug("No conversations to sync")
            summary: dict[str, Any] = {"count": 0, "bytes": 0, "errors": []}
            if dry_run:
                summary["would_write"] = 0
                summary["preview"] = []
            return summary

        # Convert to Akosha format
        memories = [self._serialize_conversation(conv) for conv in conversations]

        # Batch upload
        result = await self._batch_upload_memories(
            client=client,
            akosha_url=akosha_url,
            memories=memories,
            batch_size=batch_size,
            dry_run=dry_run,
        )

        return result

    async def _fetch_conversations(
        self,
        incremental: bool,
        batch_size: int,
    ) -> list[dict[str, Any]]:
        """Fetch conversations from DuckDB.

        Args:
            incremental: Only fetch records modified since last sync
            batch_size: Maximum number of records to fetch

        Returns:
            List of conversation dictionaries
        """
        try:
            import duckdb
        except ImportError:
            return []

        if not self.reflection_db_path.exists():
            logger.debug(f"Reflection database not found: {self.reflection_db_path}")
            return []

        try:
            conn = self._open_reader(
                self.reflection_db_path,
                config={"allow_unsigned_extensions": True},
            )

            # Build query with optional incremental filter
            where_clause = ""
            params: list[Any] = []

            if incremental and "conversations" in self._last_sync_timestamp:
                where_clause = "WHERE updated_at > ? OR timestamp > ?"
                last_sync = self._last_sync_timestamp["conversations"]
                params = [last_sync, last_sync]

            query = f"""
                SELECT
                    id, content, embedding, category, subcategory,
                    importance_score, memory_tier, access_count, last_accessed,
                    project, namespace, timestamp, session_id, user_id,
                    searchable_content, reasoning, source_type, metadata
                FROM conversations_v2
                {where_clause}
                ORDER BY timestamp DESC
                LIMIT ?
            """
            params.append(batch_size * 10)  # Allow larger fetch for batching

            results = conn.execute(query, params).fetchall()
            conn.close()

            conversations = [
                {
                    "id": row[0],
                    "content": row[1],
                    "embedding": list(row[2]) if row[2] else None,
                    "category": row[3],
                    "subcategory": row[4],
                    "importance_score": row[5],
                    "memory_tier": row[6],
                    "access_count": row[7],
                    "last_accessed": row[8],
                    "project": row[9],
                    "namespace": row[10],
                    "timestamp": row[11],
                    "session_id": row[12],
                    "user_id": row[13],
                    "searchable_content": row[14],
                    "reasoning": row[15],
                    "source_type": row[16],
                    "metadata": _parse_conversation_metadata(row[17]),
                }
                for row in results
            ]

            return conversations

        except (duckdb.Error, OSError, ValueError) as e:
            logger.error(f"Failed to fetch conversations: {e}")
            return []

    def _serialize_conversation(self, conv: dict[str, Any]) -> dict[str, Any]:
        """Serialize a conversation for Akosha ingestion.

        Args:
            conv: Conversation dictionary from DuckDB

        Returns:
            Serialized memory dict for Akosha akosha_batch_store_memories
        """
        # Build rich text content with metadata
        text_parts = [conv.get("content", "")]

        if conv.get("reasoning"):
            text_parts.append(f"Reasoning: {conv['reasoning']}")

        text = "\n\n".join(filter(None, text_parts))

        # Build metadata
        metadata = {
            "source": self.config.system_id_resolved,
            "original_id": conv["id"],
            "type": "conversation",
            "category": conv.get("category", "context"),
            "subcategory": conv.get("subcategory"),
            "importance_score": conv.get("importance_score", 0.5),
            "memory_tier": conv.get("memory_tier", "long_term"),
            "source_type": conv.get("source_type"),
            "harness": _conversation_harness(conv),
            "project": conv.get("project"),
            "namespace": conv.get("namespace", "default"),
            "session_id": conv.get("session_id"),
            "user_id": conv.get("user_id", "default"),
            "created_at": (
                conv["timestamp"].isoformat()
                if isinstance(conv.get("timestamp"), datetime)
                else conv.get("timestamp")
            ),
            "ingestion_method": "http_push",
        }

        # Remove None values
        metadata = {k: v for k, v in metadata.items() if v is not None}

        return {
            "memory_id": conv["id"],
            "text": text,
            "embedding": conv.get("embedding"),
            "metadata": metadata,
        }

    async def _sync_reflections(
        self,
        client: AkoshaMCPClient,
        akosha_url: str,
        batch_size: int,
        incremental: bool,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Sync reflections from DuckDB to Akosha.

        Args:
            client: HTTP client instance
            akosha_url: Akosha MCP endpoint URL
            batch_size: Number of records per batch
            incremental: Only sync records modified since last sync
            dry_run: Rehearse against the receiver without writing rows

        Returns:
            Dict with count, bytes, and errors (plus would_write/preview on
            dry runs)
        """
        reflections = await self._fetch_reflections(
            incremental=incremental, batch_size=batch_size
        )

        if not reflections:
            logger.debug("No reflections to sync")
            summary: dict[str, Any] = {"count": 0, "bytes": 0, "errors": []}
            if dry_run:
                summary["would_write"] = 0
                summary["preview"] = []
            return summary

        # Upload reflections one at a time via akosha_store_memory (Akosha has
        # no separate reflection tool).
        uploaded = 0
        total_bytes = 0
        would_write = 0
        preview_rows: list[Any] = []
        errors: list[dict[str, Any]] = []

        for reflection in reflections:
            try:
                serialized = self._serialize_reflection(reflection)
                arguments: dict[str, Any] = serialized.copy()
                if dry_run:
                    arguments["dry_run"] = True
                result = await self._call_mcp_tool(
                    client=client,
                    akosha_url=akosha_url,
                    tool_name=AKOSHA_STORE_MEMORY_TOOL,
                    arguments=arguments,
                )

                if dry_run:
                    if _dry_run_succeeded(result):
                        count, preview = _dry_run_counts(result, [serialized])
                        would_write += count
                        preview_rows.extend(preview)
                        total_bytes += len(json.dumps(serialized))
                    else:
                        errors.append(
                            {
                                "id": reflection["id"],
                                "error": result.get("error", "Unknown error"),
                            }
                        )
                elif result.get("status") == "stored":
                    uploaded += 1
                    total_bytes += len(json.dumps(serialized))
                else:
                    errors.append(
                        {
                            "id": reflection["id"],
                            "error": result.get("error", "Unknown error"),
                        }
                    )

            except (
                MCPClientError,
                MCPError,
                httpx.HTTPError,
                OSError,
                BaseExceptionGroup,
            ) as e:
                errors.append({"id": reflection["id"], "error": str(e)})

        summary = {"count": uploaded, "bytes": total_bytes, "errors": errors}
        if dry_run:
            summary["would_write"] = would_write
            summary["preview"] = preview_rows
        return summary

    async def _fetch_reflections(
        self,
        incremental: bool,
        batch_size: int,
    ) -> list[dict[str, Any]]:
        """Fetch reflections from DuckDB.

        Args:
            incremental: Only fetch records modified since last sync
            batch_size: Maximum number of records to fetch

        Returns:
            List of reflection dictionaries
        """
        try:
            import duckdb
        except ImportError:
            return []

        if not self.reflection_db_path.exists():
            return []

        try:
            conn = self._open_reader(
                self.reflection_db_path,
                config={"allow_unsigned_extensions": True},
            )

            where_clause = ""
            params: list[Any] = []

            if incremental and "reflections" in self._last_sync_timestamp:
                where_clause = "WHERE timestamp > ?"
                params = [self._last_sync_timestamp["reflections"]]

            query = f"""
                SELECT
                    id, content, embedding, category, importance_score,
                    memory_tier, tags, related_entities, timestamp,
                    project, namespace, access_count, last_accessed
                FROM reflections_v2
                {where_clause}
                ORDER BY timestamp DESC
                LIMIT ?
            """
            params.append(batch_size * 5)

            results = conn.execute(query, params).fetchall()
            conn.close()

            reflections = [
                {
                    "id": row[0],
                    "content": row[1],
                    "embedding": list(row[2]) if row[2] else None,
                    "category": row[3],
                    "importance_score": row[4],
                    "memory_tier": row[5],
                    "tags": list(row[6]) if row[6] else [],
                    "related_entities": list(row[7]) if row[7] else [],
                    "timestamp": row[8],
                    "project": row[9],
                    "namespace": row[10],
                    "access_count": row[11],
                    "last_accessed": row[12],
                }
                for row in results
            ]

            return reflections

        except (duckdb.Error, OSError, ValueError) as e:
            logger.error(f"Failed to fetch reflections: {e}")
            return []

    def _serialize_reflection(self, reflection: dict[str, Any]) -> dict[str, Any]:
        """Serialize a reflection for Akosha ingestion.

        Args:
            reflection: Reflection dictionary from DuckDB

        Returns:
            Serialized dict for the akosha_store_memory MCP tool
        """
        metadata = {
            "source": self.config.system_id_resolved,
            "original_id": reflection["id"],
            "type": "reflection",
            "category": reflection.get("category", "context"),
            "importance_score": reflection.get("importance_score", 0.5),
            "memory_tier": reflection.get("memory_tier", "long_term"),
            "tags": reflection.get("tags", []),
            "related_entities": reflection.get("related_entities", []),
            "project": reflection.get("project"),
            "namespace": reflection.get("namespace", "default"),
            "created_at": (
                reflection["timestamp"].isoformat()
                if isinstance(reflection.get("timestamp"), datetime)
                else reflection.get("timestamp")
            ),
            "ingestion_method": "http_push",
        }
        metadata = {k: v for k, v in metadata.items() if v is not None}
        return {
            "memory_id": str(reflection["id"]),
            "text": reflection.get("content", ""),
            "embedding": reflection.get("embedding"),
            "metadata": metadata,
        }

    async def _sync_knowledge_graph(
        self,
        client: AkoshaMCPClient,
        akosha_url: str,
        batch_size: int,
        incremental: bool,
    ) -> dict[str, Any]:
        """Report knowledge-graph records as unsupported by Akosha.

        Akosha's MCP server registers only ``akosha_store_memory`` and
        ``akosha_batch_store_memories`` in the store family; there is no
        receiver for knowledge-graph entities or relationships. Calling
        ``create_entity``/``create_relation`` would only produce MCP
        "unknown tool" errors, so local KG records are skipped and reported
        in one summary entry in ``errors`` until Akosha exposes graph-write
        tools (fleet plan §3.5 follow-up). ``client`` and ``akosha_url`` are
        intentionally unused so no nonexistent tool is called.

        Returns:
            Dict with zero counts, zero bytes, and one unsupported summary
        """
        entities = await self._fetch_entities(
            incremental=incremental, batch_size=batch_size
        )
        relationships = await self._fetch_relationships(
            incremental=incremental, batch_size=batch_size
        )
        errors: list[dict[str, Any]] = []
        if entities or relationships:
            signature = json.dumps(
                {
                    "entities": sorted(
                        (str(entity.get("id")), str(entity.get("updated_at")))
                        for entity in entities
                    ),
                    "relationships": sorted(
                        (str(rel.get("id")), str(rel.get("updated_at")))
                        for rel in relationships
                    ),
                },
                sort_keys=True,
            )
            if self._last_sync_timestamp.get("kg_unsupported_ack") != signature:
                self._last_sync_timestamp["kg_unsupported_ack"] = signature
                errors.append(
                    {
                        "type": "knowledge_graph",
                        "status": "unsupported",
                        "entities_skipped": len(entities),
                        "relationships_skipped": len(relationships),
                        "error": _unsupported_kg_message(
                            len(entities), len(relationships)
                        ),
                    }
                )
                logger.warning(
                    f"Skipped {len(entities)} knowledge-graph entities and "
                    f"{len(relationships)} relationships: Akosha has no "
                    "knowledge-graph write tool"
                )
        else:
            self._last_sync_timestamp.pop("kg_unsupported_ack", None)
        return {
            "entities_count": 0,
            "relationships_count": 0,
            "bytes": 0,
            "errors": errors,
        }

    async def _fetch_entities(
        self,
        incremental: bool,
        batch_size: int,
    ) -> list[dict[str, Any]]:
        """Fetch entities from knowledge graph DuckDB.

        Args:
            incremental: Only fetch records modified since last sync
            batch_size: Maximum number of records to fetch

        Returns:
            List of entity dictionaries
        """
        try:
            import duckdb
        except ImportError:
            return []

        if not self.knowledge_graph_db_path.exists():
            return []

        try:
            conn = self._open_reader(self.knowledge_graph_db_path)

            where_clause = ""
            params: list[Any] = []

            if incremental and "entities" in self._last_sync_timestamp:
                where_clause = "WHERE updated_at > ?"
                params = [self._last_sync_timestamp["entities"]]

            query = f"""
                SELECT
                    id, name, entity_type, observations, properties,
                    created_at, updated_at, metadata, embedding
                FROM kg_entities
                {where_clause}
                ORDER BY updated_at DESC
                LIMIT ?
            """
            params.append(batch_size * 5)

            results = conn.execute(query, params).fetchall()
            conn.close()

            entities = [
                {
                    "id": row[0],
                    "name": row[1],
                    "entity_type": row[2],
                    "observations": list(row[3]) if row[3] else [],
                    "properties": json.loads(row[4]) if row[4] else {},
                    "created_at": row[5],
                    "updated_at": row[6],
                    "metadata": json.loads(row[7]) if row[7] else {},
                    "embedding": list(row[8]) if row[8] else None,
                }
                for row in results
            ]

            return entities

        except (duckdb.Error, OSError, ValueError, json.JSONDecodeError) as e:
            logger.error(f"Failed to fetch entities: {e}")
            return []

    async def _fetch_relationships(
        self,
        incremental: bool,
        batch_size: int,
    ) -> list[dict[str, Any]]:
        """Fetch relationships from knowledge graph DuckDB.

        Args:
            incremental: Only fetch records modified since last sync
            batch_size: Maximum number of records to fetch

        Returns:
            List of relationship dictionaries
        """
        try:
            import duckdb
        except ImportError:
            return []

        if not self.knowledge_graph_db_path.exists():
            return []

        try:
            conn = self._open_reader(self.knowledge_graph_db_path)

            where_clause = ""
            params: list[Any] = []

            if incremental and "relationships" in self._last_sync_timestamp:
                where_clause = "WHERE updated_at > ?"
                params = [self._last_sync_timestamp["relationships"]]

            query = f"""
                SELECT
                    id, from_entity, to_entity, relation_type,
                    properties, created_at, updated_at, metadata
                FROM kg_relationships
                {where_clause}
                ORDER BY updated_at DESC
                LIMIT ?
            """
            params.append(batch_size * 5)

            results = conn.execute(query, params).fetchall()
            conn.close()

            relationships = [
                {
                    "id": row[0],
                    "from_entity": row[1],
                    "to_entity": row[2],
                    "relation_type": row[3],
                    "properties": json.loads(row[4]) if row[4] else {},
                    "created_at": row[5],
                    "updated_at": row[6],
                    "metadata": json.loads(row[7]) if row[7] else {},
                }
                for row in results
            ]

            return relationships

        except (duckdb.Error, OSError, ValueError, json.JSONDecodeError) as e:
            logger.error(f"Failed to fetch relationships: {e}")
            return []

    async def _batch_upload_memories(
        self,
        client: AkoshaMCPClient,
        akosha_url: str,
        memories: list[dict[str, Any]],
        batch_size: int,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Upload memories in batches to Akosha.

        Args:
            client: HTTP client instance
            akosha_url: Akosha MCP endpoint URL
            memories: List of serialized memories
            batch_size: Number of memories per batch
            dry_run: Pass ``dry_run=True`` to the receiver so it validates and
                returns what it would write without storing rows

        Returns:
            Dict with count, bytes, and errors (plus would_write/preview on
            dry runs)
        """
        total_uploaded = 0
        total_bytes = 0
        total_would_write = 0
        preview_rows: list[Any] = []
        all_errors: list[dict[str, Any]] = []

        # Process in batches
        for i in range(0, len(memories), batch_size):
            batch = memories[i : i + batch_size]
            batch_json = json.dumps(batch)
            batch_bytes = len(batch_json)

            # Retry logic with exponential backoff
            for attempt in range(MAX_RETRIES):
                try:
                    arguments: dict[str, Any] = {"memories": batch}
                    if dry_run:
                        arguments["dry_run"] = True
                    result = await self._call_mcp_tool(
                        client=client,
                        akosha_url=akosha_url,
                        tool_name=AKOSHA_BATCH_STORE_MEMORIES_TOOL,
                        arguments=arguments,
                    )

                    if dry_run:
                        succeeded = _dry_run_succeeded(result)
                    else:
                        succeeded = result.get("status") in ("completed", "partial")

                    if succeeded:
                        if dry_run:
                            count, preview = _dry_run_counts(result, batch)
                            total_would_write += count
                            preview_rows.extend(preview)
                        else:
                            total_uploaded += result.get("stored", 0)
                        total_bytes += batch_bytes

                        # Collect errors from partial success
                        if result.get("errors"):
                            all_errors.extend(result["errors"])
                        break

                    # Complete failure
                    all_errors.append(
                        {
                            "batch": i // batch_size,
                            "error": result.get("error", "Unknown error"),
                        }
                    )
                    break

                except MCPClientError as e:
                    if attempt < MAX_RETRIES - 1:
                        delay = BASE_BACKOFF_DELAY * (2**attempt)
                        logger.warning(
                            f"Batch upload attempt {attempt + 1} failed, "
                            f"retrying in {delay}s: {e}"
                        )
                        await asyncio.sleep(delay)
                    else:
                        all_errors.append(
                            {
                                "batch": i // batch_size,
                                "error": str(e),
                            }
                        )

                except (
                    MCPError,
                    httpx.HTTPError,
                    OSError,
                    TimeoutError,
                    BaseExceptionGroup,
                ) as e:
                    all_errors.append(
                        {
                            "batch": i // batch_size,
                            "error": str(e),
                        }
                    )
                    break

        summary: dict[str, Any] = {
            "count": total_uploaded,
            "bytes": total_bytes,
            "errors": all_errors,
        }
        if dry_run:
            summary["would_write"] = total_would_write
            summary["preview"] = preview_rows
        return summary

    async def _call_mcp_tool(
        self,
        client: AkoshaMCPClient,
        akosha_url: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        """Call an MCP tool on Akosha server.

        Args:
            client: Session-holding Akosha MCP client
            akosha_url: Akosha MCP endpoint URL (retained for callers)
            tool_name: Name of the MCP tool to call
            arguments: Tool arguments

        Returns:
            Tool result dictionary

        Raises:
            MCPClientError: On transport or server errors after retries
        """
        _ = akosha_url
        for attempt in range(MAX_RETRIES):
            try:
                result = await client.call_tool(tool_name, arguments)
                return result if isinstance(result, dict) else {}
            except MCPError as e:
                return {"status": "failed", "error": str(e)}
            except (
                MCPClientError,
                httpx.HTTPError,
                OSError,
                TimeoutError,
                BaseExceptionGroup,
            ) as e:
                if attempt >= MAX_RETRIES - 1:
                    raise
                delay = BASE_BACKOFF_DELAY * (2**attempt)
                logger.warning(
                    f"Akosha MCP tool {tool_name} attempt {attempt + 1} "
                    f"failed, retrying in {delay}s: {e}"
                )
                await asyncio.sleep(delay)

        return {"status": "failed", "error": "Max retries exceeded"}

    def _check_akosha_reachable(self) -> bool:
        """Check if Akosha server is reachable (non-blocking).

        Returns:
            True if reachable, False otherwise
        """
        # Quick check with 1s timeout
        try:
            # Use synchronous check with timeout
            response = httpx.get(self._health_url(), timeout=1.0)
            return 200 <= response.status_code < 300

        except httpx.HTTPError, OSError:
            return False


class HybridAkoshaSync:
    """Hybrid sync orchestrator for cloud and direct HTTP sync.

    Auto mode uses cloud when configured (and fails loudly if it fails),
    or HTTP when no cloud is configured. Forcing a method selects it
    explicitly.

    Example:
        >>> config = AkoshaSyncConfig.from_settings(settings)
        >>> hybrid = HybridAkoshaSync(config)
        >>> result = await hybrid.sync_memories()
        >>> print(result['method'])
        'cloud'  # or 'http' when no cloud is configured
    """

    def __init__(self, config: AkoshaSyncConfig) -> None:
        """Initialize hybrid sync orchestrator.

        Args:
            config: Akosha sync configuration
        """
        self.config = config

        # Initialize sync methods in priority order
        self.methods: list[SyncMethod] = [
            CloudSyncMethod(config),
            HttpSyncMethod(config),
        ]

        logger.info(
            f"HybridAkoshaSync initialized: {len(self.methods)} methods available"
        )

    async def sync_memories(
        self,
        force_method: Literal["auto", "cloud", "http"] = "auto",
        upload_reflections: bool = True,
        upload_knowledge_graph: bool = True,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Sync memories using the configured method.

        In auto mode, cloud is tried when configured (with no HTTP
        fallback), and HTTP is used only when no cloud is configured.

        With ``dry_run=True``, only the HTTP Akosha receiver path can be
        rehearsed: cloud sync has no preview, so it is skipped in auto mode
        and rejected when forced. No rows are written and no sync state is
        advanced.

        Args:
            force_method: Force specific method ("auto", "cloud", "http")
            upload_reflections: Whether to upload reflection database
            upload_knowledge_graph: Whether to upload knowledge graph database
            dry_run: Rehearse against the live Akosha receiver without writing

        Returns:
            Sync result dictionary with method, success status, and metadata

        Raises:
            HybridSyncError: If all sync methods fail

        Example:
            >>> result = await hybrid.sync_memories(force_method="auto")
            >>> print(result['method'])
            'cloud'

            >>> result = await hybrid.sync_memories(force_method="http")
            >>> print(result['method'])
            'http'
        """
        # If method forced, use only that method
        if force_method != "auto":
            if dry_run and force_method != "http":
                raise HybridSyncError(
                    message=(
                        f"Requested method '{force_method}' does not support "
                        "dry_run; only the http Akosha receiver can preview"
                    ),
                    method="hybrid",
                    errors=[
                        {
                            "method": force_method,
                            "error": "dry_run is only supported for http sync",
                        }
                    ],
                )
            method = self._get_method(force_method)
            if method is None:
                raise HybridSyncError(
                    message=f"Requested method '{force_method}' not available",
                    method="hybrid",
                    errors=[{"method": force_method, "error": "Method not configured"}],
                )

            logger.info(f"Using forced method: {force_method}")
            if dry_run:
                return await method.sync(
                    upload_reflections=upload_reflections,
                    upload_knowledge_graph=upload_knowledge_graph,
                    dry_run=True,
                )
            return await method.sync(
                upload_reflections=upload_reflections,
                upload_knowledge_graph=upload_knowledge_graph,
            )

        # Auto mode: try each method allowed by the configuration
        errors: list[dict[str, Any]] = []

        for method in self.methods:
            method_name = method.get_method_name()

            if dry_run:
                # Cloud cannot rehearse; only the Akosha receiver HTTP path
                # has dry-run validation.
                if method_name != "http":
                    continue
            else:
                if method_name == "cloud" and not self.config.should_use_cloud:
                    continue
                if method_name == "http" and not self.config.should_use_http:
                    continue

            # Check if method is available
            if not method.is_available():
                logger.debug(f"Method '{method_name}' not available, skipping")
                continue

            # Try sync with this method
            try:
                logger.info(f"Trying sync method: {method_name}")

                if dry_run:
                    result = await method.sync(
                        upload_reflections=upload_reflections,
                        upload_knowledge_graph=upload_knowledge_graph,
                        dry_run=True,
                    )
                else:
                    result = await method.sync(
                        upload_reflections=upload_reflections,
                        upload_knowledge_graph=upload_knowledge_graph,
                    )

                if result.get("success"):
                    logger.info(f"Sync successful using method: {method_name}")
                    return result

                # Method reported failure
                error_msg = result.get("error", "Unknown error")
                logger.warning(f"Method '{method_name}' reported failure: {error_msg}")
                errors.append({"method": method_name, "error": error_msg})

            except Exception as e:  # noqa: BLE001 - hybrid sync must attempt every method; each can raise network/auth/serialization errors that the loop aggregates
                logger.warning(f"Method '{method_name}' raised exception: {e}")
                errors.append({"method": method_name, "error": str(e)})

                # Continue to next method
                continue

        # All methods failed
        logger.error(f"All sync methods failed: {errors}")
        raise HybridSyncError(
            message=f"All {len(self.methods)} sync methods failed",
            method="hybrid",
            errors=errors,
        )

    def _get_method(self, method_name: str) -> SyncMethod | None:
        """Get sync method by name.

        Args:
            method_name: Method name ("cloud" or "http")

        Returns:
            SyncMethod instance or None if not found
        """
        for method in self.methods:
            if method.get_method_name() == method_name:
                return method
        return None


__all__ = [
    "HttpSyncMethod",
    "HybridAkoshaSync",
]
