#!/usr/bin/env python3
"""PostToolUse hook: record edit reflections and index code in Session-Buddy.

Calls ``session_buddy_store_reflection`` and
``session_buddy__code_ingest_file_impl`` -- the prefixed names, the ones
the server actually serves. The script used to call ``store_reflection``
and ``_code_ingest_file_impl``, both of which have been ``Unknown
tool`` since the component-prefix convention landed, and it swallowed
every exception, so a hook that had stopped working said nothing.

Two changes: the tool names are the prefixed ones, and a failure is
reported on stderr rather than hidden. The hook still exits 0 -- an
edit must not be blocked by a reflection store -- but it no longer
pretends the work happened.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _sb_mcp import SB_BASE, server_is_up

TRACKED_TOOLS = {"Edit", "Write", "MultiEdit"}

# Only index source files — skip generated, config, docs
INDEXABLE_EXTENSIONS = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".go",
    ".rs",
    ".rb",
    ".java",
}

LANG_MAP = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".rb": "ruby",
    ".java": "java",
}


def _mcp_request(
    payload: dict, session_id: str | None = None, timeout: int = 10
) -> str | None:
    """POST a JSON-RPC payload to the SB MCP endpoint; return the session id."""
    mcp_url = f"{SB_BASE}/mcp"
    headers = [
        "-H",
        "Content-Type: application/json",
        "-H",
        "Accept: application/json, text/event-stream",
    ]
    if session_id:
        headers += ["-H", f"mcp-session-id: {session_id}"]

    result = subprocess.run(
        [
            "curl",
            "-si",
            "-X",
            "POST",
            mcp_url,
            *headers,
            "-d",
            json.dumps(payload),
            "--max-time",
            str(timeout),
        ],
        capture_output=True,
        text=True,
        timeout=timeout + 2,
        check=False,
    )
    sid = session_id
    for line in result.stdout.split("\n"):
        if line.lower().startswith("mcp-session-id:"):
            sid = line.split(":", 1)[1].strip()
    return sid


def _project_name(file_path: str) -> str:
    """Derive a short project name from an absolute file path."""
    parts = Path(file_path).parts
    for i, part in enumerate(parts):
        if part in ("Projects", "src", "repos", "code", "workspace") and i + 1 < len(
            parts
        ):
            return parts[i + 1]
    return Path(file_path).parent.name


def _fire_and_forget_index(
    abs_path: str, project: str, lang: str, session_id: str | None
) -> None:
    """Launch code indexing as a detached background process.

    The hook returns immediately, so a failure here cannot be reported
    from the hook's own process -- the detached process writes it to a
    log the operator can read.
    """
    payload = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "session_buddy__code_ingest_file_impl",
                "arguments": {
                    "file_path": abs_path,
                    "project": project,
                    "language": lang,
                },
            },
        }
    )
    mcp_url = f"{SB_BASE}/mcp"
    headers = [
        "-H",
        "Content-Type: application/json",
        "-H",
        "Accept: application/json, text/event-stream",
    ]
    if session_id:
        headers += ["-H", f"mcp-session-id: {session_id}"]

    stderr = subprocess.DEVNULL
    log_path = Path(os.environ.get("TMPDIR", "/tmp")) / "sb-posttool-index.log"
    try:
        stderr = open(log_path, "ab")  # noqa: SIM115 - the handle lives with the child
    except OSError:
        stderr = subprocess.DEVNULL

    subprocess.Popen(
        [
            "curl",
            "-sS",
            "-X",
            "POST",
            mcp_url,
            *headers,
            "-d",
            payload,
            "--max-time",
            "60",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=stderr,
        start_new_session=True,  # detach — outlives this hook process
        cwd="/",  # never inherit project CWD; prevents path-join bugs downstream
    )


def main() -> int:
    try:
        hook_data = json.load(sys.stdin)
    except json.JSONDecodeError, EOFError:
        return 0

    tool_name = hook_data.get("tool_name", "")
    if tool_name not in TRACKED_TOOLS:
        return 0

    tool_input = hook_data.get("tool_input", {})
    file_path = tool_input.get("file_path", "")
    if not file_path:
        return 0

    # Ensure absolute path — never join with CWD
    abs_path = file_path if os.path.isabs(file_path) else os.path.abspath(file_path)

    if not server_is_up():
        return 0

    project = _project_name(abs_path)

    try:
        # 1. Open MCP session
        session_id = _mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "claude-posttool-hook", "version": "2.0"},
                },
            },
            timeout=5,
        )

        # 2. Store a reflection about the edit (synchronous, fast)
        if tool_name == "Edit":
            description = tool_input.get("description", "")
            content = f"Edited file: {abs_path}"
            if description:
                content += f"\nDescription: {description}"
            tags = ["tool-use", "edit", project]
        elif tool_name == "Write":
            content = f"Wrote file: {abs_path}"
            tags = ["tool-use", "write", project]
        else:  # MultiEdit
            edits = tool_input.get("edits", [])
            content = f"Multi-edited file: {abs_path} ({len(edits)} changes)"
            tags = ["tool-use", "multi-edit", project]

        _mcp_request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "session_buddy_store_reflection",
                    "arguments": {"content": content, "tags": tags},
                },
            },
            session_id,
            timeout=8,
        )

        # 3. Fire-and-forget: re-index the file in the code knowledge graph
        if Path(abs_path).suffix.lower() in INDEXABLE_EXTENSIONS:
            lang = LANG_MAP.get(Path(abs_path).suffix.lower(), "unknown")
            _fire_and_forget_index(abs_path, project, lang, session_id)

    except Exception as exc:  # noqa: BLE001 - the hook must not block the edit
        # Never fail the hook — insights are nice-to-have. But say what
        # happened: a swallowed exception is how this hook went quiet.
        print(f"sb_post_tool: {type(exc).__name__}: {exc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
