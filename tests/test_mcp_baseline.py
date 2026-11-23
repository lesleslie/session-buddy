"""Per-repo baseline-surface gate for Session-Buddy.

Phase 3 of ``docs/plans/2026-08-20-bodai-mcp-surface-standardization.md``
adds a Session-Buddy-specific test that runs in Session-Buddy's own
CI. It asserts that Session-Buddy's MCP server exposes the 4 Bodai
baseline tools (``discover_tools``, ``get_liveness``, ``get_readiness``,
``health_check_all``), and that the deprecated bare ``ping`` alias is
NOT served - the component-prefix sweep renamed it to
``session_buddy_ping`` and this fleet keeps no deprecated surface.

The helper is provided by ``mcp_common.testing.baseline_surface``,
which is pinned to the Phase 1 commit on the
``feat/bodai-mcp-baseline-tools`` branch of mcp-common (see the
``pyproject.toml`` dependency). The test is marked
``@pytest.mark.integration`` so it only runs when Session-Buddy's
local server is reachable.
"""

from __future__ import annotations

import pytest
from mcp_common.testing.baseline_surface import assert_baseline_surface

SESSION_BUDDY_MCP_URL = "http://localhost:8678/mcp"


@pytest.mark.integration
async def test_session_buddy_baseline_surface() -> None:
    """Session-Buddy exposes the 4 Bodai baseline tools."""
    tool_names = await assert_baseline_surface(SESSION_BUDDY_MCP_URL)

    expected = {"discover_tools", "get_liveness", "get_readiness", "health_check_all"}
    missing = expected - set(tool_names)
    assert not missing, (
        f"Session-Buddy missing baseline tools {sorted(missing)}; "
        f"got {sorted(tool_names)}"
    )

    # The bare ``ping`` name was a deprecated alias, kept for a migration
    # window after the component-prefix sweep renamed the tool to
    # ``session_buddy_ping`` (commit bb06a2cf, 2026-11-13). That window
    # has closed: this fleet keeps no deprecated or legacy surface, so the
    # alias is gone and the prefixed name is the only spelling served.
    #
    # The bare name is asserted ABSENT on purpose. A negative assertion
    # still pins a contract - it locks in the removal, so reintroducing
    # the alias would fail here rather than pass unnoticed.
    assert "ping" not in set(tool_names), (
        "the deprecated bare 'ping' alias must not be served; the tool is "
        "spelled 'session_buddy_ping'"
    )
    assert "session_buddy_ping" in set(tool_names), (
        "Session-Buddy should serve the component-prefixed 'session_buddy_ping'"
    )
