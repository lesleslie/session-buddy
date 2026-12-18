"""One MCP call, with its failures on stderr instead of swallowed.

The lifecycle hook scripts used to live in ``~/.claude/scripts`` and
called Session-Buddy's tools by their **old, unprefixed** names --
``checkpoint``, ``end``, ``pre_compact_sync``,
``_code_ingest_file_impl``. Every one of those calls has been
``Unknown tool`` since the component-prefix convention landed, and the
scripts discarded the response, so the hooks reported success while
doing nothing.

Two things follow from that, and this module is both of them:

* the tool names are the prefixed ones
  (``session_buddy_checkpoint`` and friends);
* a failed call is **reported**. The MCP error text goes to stderr, so
  a hook that stopped working says so instead of failing silently. The
  hook still exits 0 -- a hook must not block Claude Code -- but it no
  longer pretends.

Every served tool name carries its component prefix, per
``docs/decisions/2026-11-08-mcp-tool-component-prefix-convention.md``
Rule 1.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

SB_HOST = "localhost"
SB_PORT = "8678"
SB_BASE = f"http://{SB_HOST}:{SB_PORT}"

#: How long a single MCP call may take. A hook that hangs blocks the
#: session, so every call is bounded.
CALL_TIMEOUT_SECONDS = 10


def server_is_up() -> bool:
    """Whether Session-Buddy's MCP server is answering."""
    try:
        result = subprocess.run(
            ["curl", "-sf", "-m", "3", f"{SB_BASE}/health"],
            capture_output=True,
            timeout=5,
            check=False,
        )
    except subprocess.TimeoutExpired, OSError:
        return False
    return result.returncode == 0


def _post(
    url: str, payload: dict[str, Any], session_id: str | None
) -> tuple[dict, str | None]:
    """One JSON-RPC POST, returning the parsed body and the session id."""
    headers = [
        "-H",
        "Content-Type: application/json",
        "-H",
        "Accept: application/json, text/event-stream",
    ]
    if session_id:
        headers += ["-H", f"mcp-session-id: {session_id}"]

    try:
        result = subprocess.run(
            ["curl", "-si", "-X", "POST", url, *headers, "-d", json.dumps(payload)],
            capture_output=True,
            text=True,
            timeout=CALL_TIMEOUT_SECONDS,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return {"error": f"the MCP call did not complete: {exc}"}, session_id

    out = result.stdout
    sid = session_id
    for line in out.split("\n"):
        if line.lower().startswith("mcp-session-id:"):
            sid = line.split(":", 1)[1].strip()
        if line.startswith("data:"):
            try:
                return json.loads(line[5:].strip()), sid
            except json.JSONDecodeError:
                continue
    if result.returncode != 0:
        return {
            "error": f"curl exited {result.returncode}: {result.stderr.strip()}"
        }, sid
    return {}, sid


def call_tool(
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    client_name: str = "sb-hook",
) -> bool:
    """Call one Session-Buddy tool, and report whether it worked.

    Returns True when the tool answered without an error. A failure is
    written to stderr -- the MCP error text, not a summary of it --
    because a hook that silently stops working is how this broke in the
    first place.
    """
    mcp_url = f"{SB_BASE}/mcp"

    _, session_id = _post(
        mcp_url,
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": client_name, "version": "1.0"},
            },
        },
        None,
    )

    body, _ = _post(
        mcp_url,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments or {}},
        },
        session_id,
    )

    error = body.get("error")
    if error is not None:
        print(f"{tool_name}: MCP error: {error}", file=sys.stderr)
        return False

    result = body.get("result") or {}
    if result.get("isError"):
        detail = result.get("content") or []
        text = detail[0].get("text", "") if detail else ""
        print(f"{tool_name}: tool error: {text}", file=sys.stderr)
        return False

    return True
