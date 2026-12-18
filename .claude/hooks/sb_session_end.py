#!/usr/bin/env python3
"""End the Session-Buddy session on the Claude Code SessionEnd event.

Calls ``session_buddy_end`` -- the prefixed name, the one the server
actually serves. The script used to call ``end``, which has been an
``Unknown tool`` since the component-prefix convention landed, and the
response was discarded.

The hook does not block Claude Code: it exits 0 either way. A failure
is reported on stderr instead of hidden -- see ``_sb_mcp.py``.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _sb_mcp import call_tool, server_is_up


def main() -> int:
    if not server_is_up():
        return 0

    working_dir = os.environ.get("CLAUDE_WORKING_DIR", os.getcwd())
    call_tool(
        "session_buddy_end",
        {"working_directory": working_dir},
        client_name="claude-sessionend-hook",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
