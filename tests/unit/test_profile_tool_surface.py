"""Per-tier tool surface: the pool and reflection-reset tools.

The operator decided on 2026-12-18 that the MINIMAL tier must not expose
the pool tools or the reflection-reset tool. Before that fix, MINIMAL
served them anyway, for two reasons the profile lists did not show:

* ``server_optimized.py`` called ``register_pool_tools(mcp)`` and
  ``register_memory_tools(mcp)`` (which included the reset tool) at
  import time, outside the profile dispatch, so both reached every tier.
* ``register_search_tools`` -- a MINIMAL group -- also registered the
  reset tool.

These tests measure the surface the running server actually serves:
each tier is built through ``build_live_server()`` in a fresh
subprocess, the same path the launcher takes. A profile-list check alone
would have passed before the fix.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]

POOL_TOOLS: frozenset[str] = frozenset(
    {
        "session_buddy_check_pool_health",
        "session_buddy_create_pool",
        "session_buddy_delete_pool",
        "session_buddy_execute_batch_on_pool",
        "session_buddy_execute_on_pool",
        "session_buddy_get_pool_manager_status",
        "session_buddy_get_pool_status",
        "session_buddy_list_pools",
        "session_buddy_route_to_pool",
    }
)
RESET_TOOLS: frozenset[str] = frozenset({"session_buddy_reset_reflection_database"})

# Measured with ``build_live_server()`` on 2026-12-18. MINIMAL was 95
# before the fix; removing the nine pool tools and the reset tool gives
# 85. STANDARD and FULL are unchanged by the fix. The mandatory
# ``session_buddy_get_embedding_system_info`` tool adds one to every tier.
EXPECTED_COUNTS: dict[str, int] = {"minimal": 86, "standard": 152, "full": 227}


@cache
def _live_tool_names(profile: str) -> frozenset[str]:
    """Return the tool names the live server serves at ``profile``.

    A fresh interpreter per profile, because importing
    ``session_buddy.server_optimized`` has module-load side effects
    (registrations on the module-level ``mcp``, Prometheus collectors)
    that cannot be re-run under a different profile in one process.
    """
    script = (
        "import asyncio, json\n"
        "from session_buddy.server_optimized import build_live_server\n"
        "names = sorted(t.name for t in asyncio.run(build_live_server().list_tools()))\n"
        "print(json.dumps(names))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "SESSION_BUDDY_TOOL_PROFILE": profile},
        cwd=str(_REPO_ROOT),
    )
    return frozenset(json.loads(result.stdout.strip().splitlines()[-1]))


def test_minimal_serves_no_pool_tools() -> None:
    """MINIMAL must not serve any pool tool."""
    assert not (_live_tool_names("minimal") & POOL_TOOLS)


def test_minimal_serves_no_reset_tool() -> None:
    """MINIMAL must not serve the reflection-reset tool."""
    assert not (_live_tool_names("minimal") & RESET_TOOLS)


@pytest.mark.parametrize("profile", ["standard", "full"])
def test_higher_tiers_serve_pool_and_reset_tools(profile: str) -> None:
    """STANDARD and FULL keep every pool tool and the reset tool."""
    names = _live_tool_names(profile)
    assert POOL_TOOLS <= names, f"missing: {sorted(POOL_TOOLS - names)}"
    assert RESET_TOOLS <= names, f"missing: {sorted(RESET_TOOLS - names)}"


@pytest.mark.parametrize("profile", ["minimal", "standard", "full"])
def test_tier_tool_counts(profile: str) -> None:
    """Each tier serves exactly the expected number of tools."""
    assert len(_live_tool_names(profile)) == EXPECTED_COUNTS[profile]


def test_minimal_is_full_minus_only_its_omitted_groups() -> None:
    """MINIMAL is a strict subset of FULL, and the pool/reset tools are in the gap."""
    minimal = _live_tool_names("minimal")
    full = _live_tool_names("full")
    assert minimal < full
    assert POOL_TOOLS | RESET_TOOLS <= full - minimal


def test_search_group_can_omit_the_reset_tool() -> None:
    """The search group can be registered without the reset tool.

    The profile dispatch relies on ``include_reset=False`` to keep the
    reset tool out of MINIMAL, which lists the search group.
    """
    from session_buddy.mcp.tools.memory.search_tools import (
        register_reflection_reset_tools,
        register_search_tools,
    )

    class _RecordingMCP:
        """Records the name of every function registered as a tool."""

        def __init__(self) -> None:
            self.names: list[str] = []

        def tool(
            self, *_args: object, **_kwargs: object
        ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
            def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
                self.names.append(fn.__name__)
                return fn

            return decorator

    without_reset = _RecordingMCP()
    register_search_tools(without_reset, include_reset=False)
    assert not RESET_TOOLS & set(without_reset.names)

    reset_only = _RecordingMCP()
    register_reflection_reset_tools(reset_only)
    assert set(reset_only.names) == RESET_TOOLS
