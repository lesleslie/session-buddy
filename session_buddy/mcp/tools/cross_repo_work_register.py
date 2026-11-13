"""Register store_cross_repo_work on a FastMCP server.

Composition:
  - @require_auth(optional=False) — session-buddy's local auth wrapper;
    requires a valid token kwarg.
  - @mcp_server.tool(name="session_buddy_store_cross_repo_work") — FastMCP
    registration.

The client-visible name is
"mcp__session-buddy__session_buddy_store_cross_repo_work"
(the client prefix is added by FastMCP).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcp_common.fastmcp import FastMCP

from session_buddy.core.checkpoint.manifest_resolver import resolve_manifest_path
from session_buddy.core.checkpoint.merge_primitive import MergePrimitive
from session_buddy.mcp.auth import require_auth
from session_buddy.mcp.tools.cross_repo_work import (
    CrossRepoStoreResult,
    StoreCrossRepoWorkRequest,
    store_cross_repo_work,
)
from session_buddy.utils.database_tools import require_reflection_database


def register_cross_repo_work_tools(mcp_server: FastMCP) -> None:
    """Register store_cross_repo_work on the given FastMCP server instance.

    The merge primitive is module-level (stateless); the DuckDB connection
    is acquired per-call via require_reflection_database().conn.
    """
    merge_primitive = MergePrimitive()

    @require_auth(optional=False)
    @mcp_server.tool(name="session_buddy_store_cross_repo_work")
    async def _store_cross_repo_work(
        request: StoreCrossRepoWorkRequest,
        token: str | None = None,  # populated by FastMCP auth context
    ) -> CrossRepoStoreResult:
        """Record work performed on other repos against this conversation.

        Stores a batch of per-repo work entries under the given
        conversation id, so a caller in another repo can push what was
        done and have it land in the shared cross-repo work table. The
        conversation id must already exist; each repo in the request is
        resolved to its path from the ecosystem manifest, and repos that
        are not listed there are rejected without failing the rest of
        the batch. Returns a result describing the outcome per repo
        (stored, deduplicated, or rejected) along with the overall
        status and the entry counts.

        Args:
            request: The conversation id plus the per-repo work entries.
            token: Auth token, required when the server enforces auth.
        """
        ecosystem_path = resolve_manifest_path()
        adapter = await require_reflection_database()
        # ``adapter.conn`` is thread-local; the adapter is initialised on
        # whichever thread first acquired it, so this handler's thread may
        # have no connection and the property returns None. ``_get_conn``
        # resolves the connection for the CURRENT thread.
        conn = adapter._get_conn() if hasattr(adapter, "_get_conn") else adapter.conn
        return await store_cross_repo_work(
            request=request,
            merge_primitive=merge_primitive,
            conn=conn,
            ecosystem_path=ecosystem_path,
        )
