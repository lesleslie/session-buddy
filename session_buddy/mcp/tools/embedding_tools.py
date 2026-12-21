"""MCP tool for inspecting Session-Buddy's embedding system.

Exposes :func:`session_buddy.reflection.embeddings.get_embedding_system_info`
so operators and orchestrators can see which provider serves the canonical
vector width and what the frozen index space and swappable ranker are
configured to be (fleet standard §1.2).
"""

from __future__ import annotations

import typing as t

from session_buddy.reflection.embeddings import get_embedding_system_info


def register_embedding_tools(server: t.Any) -> None:
    """Register the embedding-system info MCP tool.

    Args:
        server: FastMCP server instance to register the tool on.
    """

    @server.tool()
    async def session_buddy_get_embedding_system_info() -> dict[str, t.Any]:
        """Get the embedding index space and ranker configuration.

        Returns the same report as ``get_embedding_system_info()``:
        ``index_space`` and ``ranker`` (each with ``provider``, ``model``,
        ``dimensions``, ``space_id`` and ``space_version``), the active
        provider and dimension, eligible/skipped providers, and the
        embedding cache size.
        """
        return get_embedding_system_info()
