#!/usr/bin/env python3
"""Auto-checkpoint to Session-Buddy on the Claude Code Stop event.

Calls ``session_buddy_checkpoint`` -- the prefixed name, the one the
server actually serves. The hook script used to live in
``~/.claude/scripts`` and called ``checkpoint``, which has been an
``Unknown tool`` since the component-prefix convention landed; the
response was discarded, so the hook reported success while doing
nothing.

The hook does not block Claude Code: it exits 0 either way. What
changed is that a failure is reported on stderr instead of hidden --
see ``_sb_mcp.py``.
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
        "session_buddy_checkpoint",
        {"working_directory": working_dir},
        client_name="claude-stop-hook",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
