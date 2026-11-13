"""Tests for discovery_tools.py"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from session_buddy.mcp.tools.discovery_tools import (
    ALL_TOOLS_REGISTRY,
    discover_tools,
    register_discovery_tools,
)


# ---------------------------------------------------------------------------
# ALL_TOOLS_REGISTRY tests
# ---------------------------------------------------------------------------


class TestAllToolsRegistry:
    """Tests for the ALL_TOOLS_REGISTRY dict."""

    def test_registry_is_non_empty(self):
        """Registry must contain entries."""
        assert len(ALL_TOOLS_REGISTRY) > 0

    def test_registry_values_are_strings(self):
        """All registry values must be non-empty strings."""
        for name, description in ALL_TOOLS_REGISTRY.items():
            assert isinstance(name, str), f"Tool name {name!r} is not a string"
            assert isinstance(description, str), f"Description for {name} is not a string"
            assert len(description) > 0, f"Description for {name} is empty"

    def test_registry_keys_are_unique(self):
        """Tool names must be unique."""
        assert len(ALL_TOOLS_REGISTRY) == len(set(ALL_TOOLS_REGISTRY.keys()))

    def test_registry_has_expected_categories(self):
        """Registry should contain tools from expected categories."""
        expected_prefixes = [
            "session_buddy_health_check",  # Health (ping removed — deprecated alias)
            "session_buddy_start",  # Session lifecycle
            "session_buddy_search",  # Search
            "session_buddy_list_hooks",  # Hooks
            "session_buddy_store_conversation",  # Conversation
            "session_buddy_extract",  # Extraction
            "session_buddy_create_entity",  # Knowledge graph
            "session_buddy_clear_query_cache",  # Cache
            "session_buddy_detect_intent",  # Intent detection
            "session_buddy_crackerjack",  # Crackerjack integration
            "session_buddy_feature_flags",  # Feature flags
            "session_buddy_get_prometheus_metrics",  # Monitoring
            "session_buddy_create_pool",  # Pools
            "session_buddy_create_serverless_session",  # Serverless
            "session_buddy_create_team",  # Team tools
            "session_buddy_chat_with_llm",  # LLM tools
        ]
        for prefix in expected_prefixes:
            matches = [k for k in ALL_TOOLS_REGISTRY if k.startswith(prefix)]
            assert len(matches) > 0, f"No tools found with prefix '{prefix}'"

    def test_registry_has_aliases(self):
        """Registry should contain pool aliases."""
        alias_names = ["pool_list", "pool_create", "pool_delete", "pool_execute"]
        for name in alias_names:
            assert name in ALL_TOOLS_REGISTRY, f"Alias '{name}' not found in registry"


# ---------------------------------------------------------------------------
# discover_tools() function tests
# ---------------------------------------------------------------------------


class TestDiscoverTools:
    """Tests for the discover_tools() function."""

    @pytest.fixture
    def mock_mcp(self):
        """Create a mock FastMCP server."""
        mcp = MagicMock()
        mcp.tool = MagicMock(return_value=lambda f: f)
        return mcp

    @pytest.mark.asyncio
    async def test_empty_query_returns_empty_results(self):
        """Empty query should return empty results with hint."""
        result = await discover_tools("")

        assert result["found"] == 0
        assert result["tools"] == []
        assert "hint" in result

    @pytest.mark.asyncio
    async def test_whitespace_query_returns_empty_results(self):
        """Whitespace-only query should return empty results."""
        result = await discover_tools("   ")

        assert result["found"] == 0
        assert result["tools"] == []

    @pytest.mark.asyncio
    async def test_exact_tool_name_match(self):
        """Exact tool name match should return that tool."""
        result = await discover_tools("status")

        # "status" matches by tool name; verify the exact tool is present
        # alongside any other description matches.
        names = [t["name"] for t in result["tools"]]
        assert "session_buddy_status" in names
        status_tool = next(t for t in result["tools"] if t["name"] == "session_buddy_status")
        assert "session" in status_tool["description"].lower()

    @pytest.mark.asyncio
    async def test_partial_tool_name_match(self):
        """Partial tool name match should return matching tools."""
        result = await discover_tools("pool")

        assert result["found"] > 1
        names = [t["name"] for t in result["tools"]]
        assert all("pool" in n.lower() for n in names)

    @pytest.mark.asyncio
    async def test_description_match(self):
        """Search should match tool descriptions."""
        result = await discover_tools("health check")

        # Should match health_check, get_health_status, pycharm_health, etc.
        assert result["found"] > 0
        # All returned tools should have "health" or "check" in name or description
        for tool in result["tools"]:
            text = tool["name"] + " " + tool["description"]
            assert "health" in text.lower() or "check" in text.lower()

    @pytest.mark.asyncio
    async def test_case_insensitive_match(self):
        """Search should be case-insensitive."""
        lower_result = await discover_tools("search")
        upper_result = await discover_tools("SEARCH")
        mixed_result = await discover_tools("SeArCh")

        assert lower_result["found"] == upper_result["found"]
        assert upper_result["found"] == mixed_result["found"]

    @pytest.mark.asyncio
    async def test_results_sorted_alphabetically(self):
        """Results should be sorted alphabetically by name."""
        result = await discover_tools("get")

        names = [t["name"] for t in result["tools"]]
        assert names == sorted(names)

    @pytest.mark.asyncio
    async def test_results_limited_to_25(self):
        """Results should be limited to 25 tools."""
        # Use a query that matches many tools
        result = await discover_tools("get")

        assert len(result["tools"]) <= 25

    @pytest.mark.asyncio
    async def test_no_match_returns_hint(self):
        """No matches should return helpful hint."""
        result = await discover_tools("xyzzy_nonexistent_tool")

        assert result["found"] == 0
        assert result["tools"] == []
        assert "No matching tools found" in result["hint"]

    @pytest.mark.asyncio
    async def test_matches_return_enablement_hint(self):
        """Matches should return profile enablement hint."""
        result = await discover_tools("status")

        assert result["found"] > 0
        assert "hint" in result
        assert "SESSION_BUDDY_TOOL_PROFILE" in result["hint"]

    @pytest.mark.asyncio
    async def test_query_matching_both_name_and_description(self):
        """Tools matching on both name and description should be included."""
        # "search" matches in names (quick_search, search_conversations, etc.)
        # but also matches in descriptions containing "search"
        result = await discover_tools("search")

        assert result["found"] > 0
        for tool in result["tools"]:
            combined = tool["name"].lower() + " " + tool["description"].lower()
            assert "search" in combined

    @pytest.mark.asyncio
    async def test_capability_matching(self):
        """Test matching by capability keywords in descriptions."""
        # Search for something that appears in descriptions but not tool names
        result = await discover_tools("semantic")

        # Should find tools with "semantic" in their description
        for tool in result["tools"]:
            assert "semantic" in tool["description"].lower() or "semantic" in tool["name"].lower()

    @pytest.mark.asyncio
    async def test_registry_contains_expected_tools(self):
        """Verify specific important tools are in the registry.

        Note: The Bodai baseline tools (discover_tools, get_liveness,
        get_readiness, health_check_all) are registered via FastMCP
        directly (not via ALL_TOOLS_REGISTRY) and are not asserted here.
        """
        important_tools = [
            # Session lifecycle
            "session_buddy_health_check",
            "session_buddy_start",
            "session_buddy_end",
            "session_buddy_status",
            "session_buddy_checkpoint",
            "session_buddy_quick_search",
            "session_buddy_progressive_search",
            "session_buddy_create_entity",
            "session_buddy_create_pool",
            "session_buddy_list_pools",
            "session_buddy_crackerjack_run",
            "session_buddy_sync_to_akosha",
        ]
        for tool_name in important_tools:
            assert tool_name in ALL_TOOLS_REGISTRY, f"Tool '{tool_name}' not in registry"

    @pytest.mark.asyncio
    async def test_ping_removed_from_registry(self):
        """``ping`` is a deprecated alias removed from the discover_tools registry.

        The tool itself is still registered (as a deprecation alias
        for ``get_liveness``) but is intentionally absent from
        ``ALL_TOOLS_REGISTRY`` so the search surface reflects current
        tooling.
        """
        assert "ping" not in ALL_TOOLS_REGISTRY


# ---------------------------------------------------------------------------
# register_discovery_tools() tests
# ---------------------------------------------------------------------------


class TestRegisterDiscoveryTools:
    """Tests for register_discovery_tools()."""

    @pytest.fixture
    def mock_mcp(self):
        """Create a mock FastMCP server.

        Production code uses the two-step decorator pattern
        ``mcp.tool()(discover_tools)`` — the outer ``mcp.tool()`` is
        called with no args, and the inner decorator is then called
        with the function. Both layers need to be mocks.
        """
        mcp = MagicMock()
        decorator = MagicMock(side_effect=lambda f: f)
        mcp.tool = MagicMock(return_value=decorator)
        return mcp

    def test_registers_tool_decorator(self, mock_mcp):
        """register_discovery_tools should call mcp.tool()."""
        register_discovery_tools(mock_mcp)
        mock_mcp.tool.assert_called_once()

    def test_registers_discover_tools(self, mock_mcp):
        """register_discovery_tools should register discover_tools function."""
        register_discovery_tools(mock_mcp)

        # The decorator was applied, verify it was called with the function
        call_args = mock_mcp.tool.call_args
        assert call_args is not None

    def test_decorated_function_is_async(self, mock_mcp):
        """The decorated discover_tools should be an async function."""
        register_discovery_tools(mock_mcp)

        # Production code calls ``mcp.tool()`` (no args) then calls the
        # returned decorator with the function. The decorated function
        # is therefore at ``mock_mcp.tool.return_value.call_args[0][0]``.
        decorated_func = mock_mcp.tool.return_value.call_args[0][0]

        # It should be awaitable
        import asyncio
        result = decorated_func(query="ping")
        assert asyncio.iscoroutine(result)

    @pytest.mark.asyncio
    async def test_registered_function_behaves_correctly(self, mock_mcp):
        """The registered discover_tools should work correctly."""
        register_discovery_tools(mock_mcp)

        # Production uses the two-step ``mcp.tool()(func)`` pattern, so
        # the decorated function is at ``mcp.tool.return_value.call_args[0][0]``.
        decorated_func = mock_mcp.tool.return_value.call_args[0][0]
        result = await decorated_func(query="health")

        assert "found" in result
        assert "tools" in result
        assert "hint" in result


# ---------------------------------------------------------------------------
# Integration-style tests
# ---------------------------------------------------------------------------


class TestDiscoveryToolsIntegration:
    """Integration tests for discovery tools behavior."""

    @pytest.mark.asyncio
    async def test_search_returns_valid_structure(self):
        """Verify search results have expected structure."""
        result = await discover_tools("session")

        for tool in result["tools"]:
            assert "name" in tool
            assert "description" in tool
            assert isinstance(tool["name"], str)
            assert isinstance(tool["description"], str)

    @pytest.mark.asyncio
    async def test_search_with_common_word(self):
        """Search with common words should return reasonable number of results."""
        result = await discover_tools("get")

        # "get" is a common prefix, should find many
        assert result["found"] > 10
        assert len(result["tools"]) == min(25, result["found"])

    @pytest.mark.asyncio
    async def test_search_tool_name_substring(self):
        """Tool name substring search should work."""
        # "conversation" appears in tool names
        result = await discover_tools("conversation")

        names = [t["name"] for t in result["tools"]]
        assert any("conversation" in n for n in names)

    @pytest.mark.asyncio
    async def test_registry_count_reasonable(self):
        """Registry should have a reasonable number of tools."""
        # Session-buddy should have many tools
        assert len(ALL_TOOLS_REGISTRY) >= 100

    @pytest.mark.asyncio
    async def test_phrase_search(self):
        """Search for multi-word phrase should work."""
        result = await discover_tools("health check")

        assert result["found"] > 0
        for tool in result["tools"]:
            combined = (tool["name"] + " " + tool["description"]).lower()
            assert "health" in combined or "check" in combined
