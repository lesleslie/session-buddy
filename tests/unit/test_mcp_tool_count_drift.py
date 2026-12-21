"""CI guard: pin session-buddy MCP tool count to prevent docs drift.

Refreshed 2026-08-19 from stale `42 MCP tools` claim in README.md:330 and
CLAUDE.md:443, then re-verified 2026-11-21 against the live surface. The
FULL profile count is 227 after adding the mandatory embedding-system
inspection tool (fleet standard §3.5).

The count is measured against the *live* surface -- the instance the
server actually serves -- via
``session_buddy.server_optimized.build_live_server()``. It used to be
measured against ``session_buddy.mcp.server``, whose import applied the
profile; that module is only imported by tests, so the running server
served a smaller, hard-coded surface than the count claimed.

**The count is measured in a fresh subprocess**, for the same reason
``tests/unit/test_wiring.py`` measures its golden-fixture comparison in
one: ``session_buddy`` performs module-load side effects, and the live
surface is only well-defined for a process that has imported exactly what
the server imports at startup.

Measuring in-process made this test depend on the import history of the
whole suite. ``session_buddy/server.py`` registers ``search_code_graph``
onto the SAME module-level ``mcp`` instance that ``server_optimized.py``
owns (``from session_buddy.server_optimized import mcp``), so once any
earlier test imports that legacy module the in-process surface grows by
one extra tool beyond the 227 golden count and the pin fails for a reason
that has nothing to do with the surface the server actually starts with.
The golden fixture (``tests/fixtures/full/tool_names.json``) is captured
by ``scripts/capture_profile_fixtures.py``, which also uses a subprocess,
so both measurements agree at 227.

If this test fails, regenerate the count with:

    cd /Users/les/Projects/session-buddy && \\
        SESSION_BUDDY_TOOL_PROFILE=full uv run python -c \\
        "import asyncio; from session_buddy.server_optimized import build_live_server; \\
        print(len(asyncio.run(build_live_server().list_tools())))"

Then update this assertion AND the README/CLAUDE.md tool counts in the
same commit.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]

# The live FULL surface serves 227 tools, measured against
# ``session_buddy.server_optimized.build_live_server()``.
# The golden fixture ``tests/fixtures/full/tool_names.json`` holds the same
# 227 names; regenerate it with ``scripts/capture_profile_fixtures.py full``
# whenever the surface changes.
EXPECTED_FULL_TOOL_COUNT = 227


def _list_full_profile_tools() -> list[str]:
    """List the FULL-profile tool names via a fresh subprocess.

    A subprocess is required, not merely convenient: the live surface is
    the module-level ``mcp`` instance that ``server_optimized.py`` builds
    and that ``session_buddy/server.py`` can add to, so an in-process
    measurement inherits every test's import history.
    """
    script = (
        "import asyncio, json, os, sys\n"
        "os.environ['SESSION_BUDDY_TOOL_PROFILE'] = 'full'\n"
        "from session_buddy.server_optimized import build_live_server\n"
        "names = sorted(t.name for t in asyncio.run(build_live_server().list_tools()))\n"
        "print(json.dumps(names))\n"
    )
    project_root = str(_REPO_ROOT)
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ.copy(), "PWD": project_root},
        cwd=project_root,
    )
    if result.returncode != 0:
        # Deliberately NOT a skip. A subprocess that ran and failed means
        # the live surface is broken -- skipping here would silently
        # disable the drift guard exactly when it matters most.
        msg = (
            f"live surface subprocess failed (exit {result.returncode}).\n"
            f"--- stdout ---\n{result.stdout}\n"
            f"--- stderr ---\n{result.stderr}"
        )
        raise RuntimeError(msg)
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_full_profile_tool_count_pinned() -> None:
    """Pin the FULL profile tool count to prevent doc drift.

    There is deliberately no skip branch. The measurement runs in a
    SUBPROCESS, so a missing or broken ``session_buddy.server_optimized``
    surfaces as a non-zero exit from that subprocess -- which
    ``_list_full_profile_tools`` turns into a RuntimeError carrying the
    subprocess output, not an ImportError raised here. An earlier
    ``except ImportError: skip`` was therefore unreachable, and had it
    been reachable it would have disarmed the guard exactly when the
    live surface was broken.
    """
    names = _list_full_profile_tools()

    assert len(names) == EXPECTED_FULL_TOOL_COUNT, (
        f"Tool count drifted from {EXPECTED_FULL_TOOL_COUNT} to {len(names)}. "
        "Update the README/CLAUDE.md tool counts + this test in the same commit."
    )
