#!/usr/bin/env python3
"""Sync the session state before a Claude Code compaction.

Calls ``session_buddy_pre_compact_sync`` -- the prefixed name, the one
the server actually serves. The script used to call
``pre_compact_sync``, which has been an ``Unknown tool`` since the
component-prefix convention landed, and the response was discarded.

The hook does not block compaction: it exits 0 either way. A failure is
reported on stderr instead of hidden -- see ``_sb_mcp.py``.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _sb_mcp import call_tool, server_is_up


def main() -> int:
    if not server_is_up():
        return 0

    call_tool(
        "session_buddy_pre_compact_sync",
        {},
        client_name="claude-precompact-hook",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
