#!/usr/bin/env python3
"""SessionStart command hook: report that Session-Buddy is alive.

Claude Code renders a synchronous SessionStart hook's ``systemMessage`` as a
user-facing banner. This hook prints exactly one JSON object on stdout::

    {"systemMessage": "○○○ Session-Buddy (wedgwoodwebworks): alive, v0.39.0, ..."}

Contract notes (Claude Code hooks reference, v2.1.x):

* stdout must contain exactly one JSON object and nothing else around it.
  Anything else is treated as plain text and injected as model context.
* exit code 0 on every path. A SessionStart hook must never block session
  startup, so every failure degrades to a banner that reports the failure.
* ``systemMessage`` is shown to the USER. Use ``additionalContext`` for
  model-facing context; the two channels are not interchangeable.
* Only ``command`` hooks are dependable at initial launch. ``mcp_tool``
  hooks are skipped at launch because MCP servers are not yet up, which is
  why this is a plain script rather than a direct MCP tool call.

Two independent probes are made, so the banner names the layer that is
broken instead of a generic failure:

1. the MCP JSON-RPC endpoint (initialize handshake + ``tools/call``) -
   proves the tool surface is actually dispatchable;
2. ``GET /health`` - reports the real service identity, version and
   per-feed state. ``get_liveness`` is deliberately not used for identity:
   it answers with mcp-common's generic ``mcp-server``/``0.0.0`` envelope
   rather than Session-Buddy's own service name and version.

``/health`` answers 503 with a JSON body when a feed is degraded. That is
still "reachable", so the body is parsed and reported as DEGRADED rather
than UNREACHABLE.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from typing import Any

DEFAULT_MCP_URL = "http://localhost:8678/mcp"
DEFAULT_HEALTH_URL = "http://localhost:8678/health"
PROTOCOL_VERSION = "2025-03-26"
MCP_TIMEOUT_SECONDS = 1.5
HEALTH_TIMEOUT_SECONDS = 1.5
GATEWAY_LABEL = "wedgwoodwebworks"


def _mcp_url() -> str:
    return os.environ.get("SESSION_BUDDY_MCP_URL", DEFAULT_MCP_URL)


def _health_url() -> str:
    return os.environ.get("SESSION_BUDDY_HEALTH_URL", DEFAULT_HEALTH_URL)


def _authority(url: str) -> str:
    """Return the host:port of a URL, for use in a human-facing message."""
    trimmed = url.split("://", 1)[-1]
    return trimmed.split("/", 1)[0] or trimmed


def _post_mcp(url: str, payload: dict[str, Any], session_id: str | None = None) -> tuple[Any, str]:
    """POST one JSON-RPC message to a FastMCP streamable-HTTP endpoint.

    Returns the response headers object and the raw body. The headers object
    is deliberately not converted to a dict: ``http.client.HTTPMessage``
    looks up header names case-insensitively, and the session id header is
    spelled ``mcp-session-id`` on the wire.
    """
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if session_id:
        headers["mcp-session-id"] = session_id
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers=headers, method="POST"
    )
    with urllib.request.urlopen(request, timeout=MCP_TIMEOUT_SECONDS) as response:
        return response.headers, response.read().decode("utf-8", "replace")


def _unwrap_sse(body: str) -> str:
    """Extract the JSON payload from a FastMCP SSE frame (or plain JSON)."""
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("data:"):
            return stripped[len("data:") :].strip()
    return body


def _mcp_liveness() -> dict[str, Any] | None:
    """Probe the MCP tool surface. Returns the liveness payload or None."""
    try:
        headers, _ = _post_mcp(
            _mcp_url(),
            {
                "jsonrpc": "2.0",
                "id": str(uuid.uuid4()),
                "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "session-buddy-hook", "version": "1"},
                },
            },
        )
        session_id = headers.get("mcp-session-id")
        if not session_id:
            return None
        _, body = _post_mcp(
            _mcp_url(),
            {
                "jsonrpc": "2.0",
                "id": str(uuid.uuid4()),
                "method": "tools/call",
                "params": {"name": "get_liveness", "arguments": {}},
            },
            session_id,
        )
        envelope = json.loads(_unwrap_sse(body))
        content = envelope.get("result", {}).get("content", [])
        if not content:
            return None
        payload = json.loads(content[0].get("text", "{}"))
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def _http_health() -> dict[str, Any] | None:
    """Fetch the service health document. Returns None when unreachable."""
    try:
        with urllib.request.urlopen(_health_url(), timeout=HEALTH_TIMEOUT_SECONDS) as response:
            body = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        # A degraded feed answers 503 with a JSON body. Still reachable.
        body = exc.read().decode("utf-8", "replace")
    except Exception:
        return None
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _format_uptime(seconds: Any) -> str:
    """Render an uptime in seconds as a compact '4d 13h' string."""
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    if total <= 0:
        return ""
    days, remainder = divmod(total, 86400)
    hours, minutes = divmod(remainder, 3600)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _feed_summary(health: dict[str, Any]) -> tuple[int, int]:
    """Return (healthy feed count, total feed count) from the health doc."""
    checks = health.get("checks")
    if not isinstance(checks, dict):
        return (0, 0)
    feeds = {
        name: value
        for name, value in checks.items()
        if name != "_aggregate" and isinstance(value, dict)
    }
    healthy = sum(1 for value in feeds.values() if value.get("status") == "healthy")
    return (healthy, len(feeds))


def _compose_message(
    mcp: dict[str, Any] | None, health: dict[str, Any] | None
) -> str:
    """Build the user-facing banner text from the two probe results."""
    prefix = f"○○○ Session-Buddy ({GATEWAY_LABEL})"

    if health is None and mcp is None:
        return (
            f"{prefix}: UNREACHABLE at {_authority(_health_url())}, "
            "memory tools will not work this session"
        )

    version = str(health.get("version", "?")) if health else "?"
    healthy, total = _feed_summary(health) if health else (0, 0)
    uptime = _format_uptime(mcp.get("uptime_seconds")) if mcp else ""

    parts: list[str] = [f"v{version}"]
    parts.append("MCP ok" if mcp else "MCP unreachable")
    if total:
        parts.append(f"{healthy}/{total} feeds healthy")
    else:
        parts.append("feed state unknown")
    if uptime:
        parts.append(f"uptime {uptime}")

    if health is not None and str(health.get("status")) != "healthy":
        return f"{prefix}: DEGRADED, " + ", ".join(parts)
    if mcp is None:
        return (
            f"{prefix}: partially up, " + ", ".join(parts) + ", memory tools will not work"
        )
    return f"{prefix}: alive, " + ", ".join(parts)


def main() -> int:
    """Emit the banner. Always returns 0 so the session can start."""
    # Drain stdin so the harness never blocks on a full pipe. The payload is
    # not needed: this hook reports liveness, not session context.
    try:
        sys.stdin.read()
    except Exception:
        pass

    mcp = _mcp_liveness()
    health = _http_health()
    message = _compose_message(mcp, health)

    try:
        # ensure_ascii=False keeps the status glyph literal, matching how
        # other Claude Code plugins emit their banners.
        sys.stdout.write(
            json.dumps({"systemMessage": message}, ensure_ascii=False) + "\n"
        )
        sys.stdout.flush()
    except Exception as exc:
        sys.stderr.write(f"session-buddy hook: could not write banner: {exc}\n")
        sys.stderr.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
