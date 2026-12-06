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
  hooks are skipped at launch because MCP servers are not yet up, which
  is why this is a plain script rather than a direct MCP tool call.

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

The probes run CONCURRENTLY under ONE shared deadline. The MCP probe is
two sequential round trips and the health probe is one request, so running
them one after another costs three timeouts (4.5 s as written). Running
them concurrently costs the slower probe instead, and the shared deadline
cuts off a probe that hangs rather than refuses.

Each probe writes ONE bounded line to stderr, naming its outcome and how
long it took, and one summary line says how long the whole probe phase
took. The banner is a point-in-time snapshot: without those lines a
"UNREACHABLE" banner says only that something failed, and the operator has
to re-run the session to learn whether the probe was refused, timed out or
got a malformed body. The lines carry no response body and no error
message, so they cannot grow with what a server chose to send.

The script is stdlib-only and runs on system Python 3.9: it is registered
user-globally, where ``$CLAUDE_PROJECT_DIR`` does not exist and no venv can
be assumed.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

DEFAULT_MCP_URL = "http://localhost:8678/mcp"
DEFAULT_HEALTH_URL = "http://localhost:8678/health"
PROTOCOL_VERSION = "2025-03-26"
MCP_TIMEOUT_SECONDS = 1.5
HEALTH_TIMEOUT_SECONDS = 1.5
# The one budget the whole probe phase shares. Two probes running
# concurrently cost this once, not once per probe and not once per
# request: a hung component must not hold up the first prompt.
PROBE_BUDGET_SECONDS = 1.5
GATEWAY_LABEL = "wedgwoodwebworks"
# The longest failure name the hook reports, and the longest stderr line it
# writes. Neither can grow with a response body or an error message: a
# session-start hook that dumps a server's text into the transcript is a new
# problem, not a diagnostic.
MAX_OUTCOME_CHARS = 40
MAX_DIAGNOSTIC_CHARS = 120


@dataclass
class ProbeResult:
    """What one probe found, how it went, and how long it took.

    ``elapsed`` is None when the shared deadline cut the probe off before
    it finished, so the time it did take is not known.
    """

    payload: dict[str, Any] | None
    outcome: str
    elapsed: float | None


def _mcp_url() -> str:
    return os.environ.get("SESSION_BUDDY_MCP_URL", DEFAULT_MCP_URL)


def _health_url() -> str:
    return os.environ.get("SESSION_BUDDY_HEALTH_URL", DEFAULT_HEALTH_URL)


def _authority(url: str) -> str:
    """Return the host:port of a URL, for use in a human-facing message."""
    trimmed = url.split("://", 1)[-1]
    return trimmed.split("/", 1)[0] or trimmed


def _request_timeout(deadline: float, per_request: float) -> float | None:
    """The socket timeout for one request, clamped to the shared deadline.

    Returns ``None`` when the shared budget is already spent: the request is
    not started at all, because starting it would overrun the budget the
    hook promised the session.
    """
    remaining = deadline - time.monotonic()
    if remaining <= 0.0:
        return None
    return min(per_request, remaining)


def _post_mcp(
    url: str,
    payload: dict[str, Any],
    deadline: float,
    session_id: str | None = None,
) -> tuple[Any, str]:
    """POST one JSON-RPC message to a FastMCP streamable-HTTP endpoint.

    Returns the response headers object and the raw body. The headers object
    is deliberately not converted to a dict: ``http.client.HTTPMessage``
    looks up header names case-insensitively, and the session id header is
    spelled ``mcp-session-id`` on the wire.
    """
    timeout = _request_timeout(deadline, MCP_TIMEOUT_SECONDS)
    if timeout is None:
        raise TimeoutError("shared probe budget spent before the MCP request")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if session_id:
        headers["mcp-session-id"] = session_id
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode(), headers=headers, method="POST"
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.headers, response.read().decode("utf-8", "replace")


def _unwrap_sse(body: str) -> str:
    """Extract the JSON payload from a FastMCP SSE frame (or plain JSON)."""
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("data:"):
            return stripped[len("data:") :].strip()
    return body


def _classify(exc: BaseException) -> str:
    """A bounded name for a failure.

    Only the CLASS of the failure is reported, never its message: a
    server's error text can be arbitrarily long, and a session-start hook
    that dumps it into the transcript is a new problem, not a diagnostic.
    """
    reason = getattr(exc, "reason", None)
    if isinstance(reason, BaseException):
        exc = reason
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "timeout"
    if isinstance(exc, ConnectionRefusedError):
        return "refused"
    if isinstance(exc, urllib.error.HTTPError):
        return f"http {exc.code}"
    return type(exc).__name__[:MAX_OUTCOME_CHARS]


def _mcp_liveness(deadline: float) -> tuple[dict[str, Any] | None, str]:
    """Probe the MCP tool surface. Returns the payload and the outcome."""
    if _request_timeout(deadline, MCP_TIMEOUT_SECONDS) is None:
        return None, "cut off by the deadline"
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
            deadline,
        )
        session_id = headers.get("mcp-session-id")
        if not session_id:
            return None, "no session id"
        _, body = _post_mcp(
            _mcp_url(),
            {
                "jsonrpc": "2.0",
                "id": str(uuid.uuid4()),
                "method": "tools/call",
                "params": {"name": "get_liveness", "arguments": {}},
            },
            deadline,
            session_id,
        )
        envelope = json.loads(_unwrap_sse(body))
        content = envelope.get("result", {}).get("content", [])
        if not content:
            return None, "empty result"
        payload = json.loads(content[0].get("text", "{}"))
    except Exception as exc:  # noqa: BLE001 - a probe must never raise past the hook
        return None, _classify(exc)
    if not isinstance(payload, dict):
        return None, "malformed payload"
    return payload, "ok"


def _http_health(deadline: float) -> tuple[dict[str, Any] | None, str]:
    """Fetch the service health document. Returns the payload and the outcome."""
    timeout = _request_timeout(deadline, HEALTH_TIMEOUT_SECONDS)
    if timeout is None:
        return None, "cut off by the deadline"
    try:
        with urllib.request.urlopen(_health_url(), timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
            status = int(getattr(response, "status", 0) or 0)
    except urllib.error.HTTPError as exc:
        # A degraded feed answers 503 with a JSON body. Still reachable.
        body = exc.read().decode("utf-8", "replace")
        status = int(exc.code)
    except Exception as exc:  # noqa: BLE001 - a probe must never raise past the hook
        return None, _classify(exc)
    try:
        payload = json.loads(body)
    except ValueError:
        # json.JSONDecodeError is a ValueError; a non-JSON body is not a
        # health document.
        return None, "malformed body"
    if not isinstance(payload, dict):
        return None, "malformed body"
    return payload, f"http {status}"


def _timed_probe(
    probe: Callable[[float], tuple[dict[str, Any] | None, str]],
    deadline: float,
) -> ProbeResult:
    """Run one probe and report what it found and how long it took."""
    started = time.monotonic()
    try:
        payload, outcome = probe(deadline)
    except Exception as exc:  # noqa: BLE001 - a probe must never raise past the hook
        payload, outcome = None, _classify(exc)
    return ProbeResult(payload, outcome, time.monotonic() - started)


def _probe_outcome(future: concurrent.futures.Future[Any]) -> ProbeResult:
    """The probe's result, or the cut-off marker when it ran out of time."""
    if not future.done():
        return ProbeResult(None, "cut off by the deadline", None)
    try:
        return future.result()
    except Exception as exc:  # noqa: BLE001 - a failed or cancelled probe is "not up"
        return ProbeResult(None, _classify(exc), None)


def _diagnostic(label: str, result: ProbeResult) -> str:
    """One bounded line per probe: the outcome and how long it took.

    The line carries no response body and no error message, so it cannot
    grow with what a server chose to send.
    """
    outcome = result.outcome[:MAX_OUTCOME_CHARS]
    if result.elapsed is None:
        line = f"session-buddy hook: {label} probe {outcome}"
    else:
        line = f"session-buddy hook: {label} probe {outcome} in {result.elapsed:.3f}s"
    return line[:MAX_DIAGNOSTIC_CHARS]


def _run_probes(
    deadline: float,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Run both probes concurrently under one shared deadline.

    The MCP probe is two sequential round trips and the health probe is one
    request, so running them one after another costs three timeouts. Run
    concurrently, the phase costs the slower probe instead, and both share
    the one deadline: a probe that hangs is cut off when the budget is
    spent, and the hook still answers.
    """
    started = time.monotonic()
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=2)
    try:
        mcp_future = executor.submit(_timed_probe, _mcp_liveness, deadline)
        health_future = executor.submit(_timed_probe, _http_health, deadline)
        remaining = max(0.0, deadline - time.monotonic())
        concurrent.futures.wait((mcp_future, health_future), timeout=remaining)
        mcp = _probe_outcome(mcp_future)
        health = _probe_outcome(health_future)
    finally:
        # Do not join a wedged worker: the hook's budget is the contract.
        executor.shutdown(wait=False, cancel_futures=True)
    for label, result in (("mcp", mcp), ("health", health)):
        sys.stderr.write(_diagnostic(label, result) + "\n")
    phase = time.monotonic() - started
    sys.stderr.write(f"session-buddy hook: banner phase took {phase:.3f}s\n")
    return mcp.payload, health.payload


def _format_uptime(seconds: Any) -> str:
    """Render an uptime in seconds as a compact '4d 13h' string."""
    try:
        total = int(float(seconds))
    except ValueError:
        return ""
    except TypeError:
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


def _version_fragment(health: dict[str, Any]) -> str:
    """The ``vX.Y.Z`` fragment, or an empty string when there is no version.

    A health document without a ``version`` gets NO version fragment at all:
    not ``v?`` and not ``vNone``. Oneiric's ``/health`` answers with neither
    ``version`` nor ``service``, and a placeholder would be a lie about a
    version nobody published.
    """
    raw = health.get("version")
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    return f"v{text}"


def _compose_message(mcp: dict[str, Any] | None, health: dict[str, Any] | None) -> str:
    """Build the user-facing banner text from the two probe results."""
    prefix = f"○○○ Session-Buddy ({GATEWAY_LABEL})"

    if health is None:
        # The health document is the source of truth for the service's own
        # state. Without it the banner cannot claim the service is alive.
        detail = (
            "memory tools will not work this session"
            if mcp is None
            else "health endpoint unreachable"
        )
        return f"{prefix}: UNREACHABLE at {_authority(_health_url())}, {detail}"

    parts: list[str] = []
    version = _version_fragment(health)
    if version:
        parts.append(version)
    parts.append("MCP ok" if mcp else "MCP unreachable")
    healthy, total = _feed_summary(health)
    if total:
        parts.append(f"{healthy}/{total} feeds healthy")
    else:
        parts.append("feed state unknown")
    uptime = _format_uptime(mcp.get("uptime_seconds")) if mcp else ""
    if uptime:
        parts.append(f"uptime {uptime}")

    if str(health.get("status")) != "healthy":
        return f"{prefix}: DEGRADED, " + ", ".join(parts)
    if mcp is None:
        return (
            f"{prefix}: partially up, "
            + ", ".join(parts)
            + ", memory tools will not work"
        )
    return f"{prefix}: alive, " + ", ".join(parts)


# req: REQ-FLEETHOOK-001, REQ-FLEETHOOK-007
def main() -> int:
    """Emit the banner. Always returns 0 so the session can start."""
    # Drain stdin so the harness never blocks on a full pipe. The payload is
    # not needed: this hook reports liveness, not session context.
    with contextlib.suppress(Exception):
        sys.stdin.read()

    try:
        deadline = time.monotonic() + PROBE_BUDGET_SECONDS
        mcp, health = _run_probes(deadline)
        message = _compose_message(mcp, health)
    except Exception as exc:  # noqa: BLE001 - the hook must exit 0 on every path
        sys.stderr.write(f"session-buddy hook: probe failed: {_classify(exc)}\n")
        message = f"○○○ Session-Buddy ({GATEWAY_LABEL}): UNREACHABLE, probe failed"

    try:
        # ensure_ascii=False keeps the status glyph literal, matching how
        # other Claude Code plugins emit their banners.
        sys.stdout.write(
            json.dumps({"systemMessage": message}, ensure_ascii=False) + "\n"
        )
        sys.stdout.flush()
    except Exception as exc:  # noqa: BLE001 - the hook must exit 0 on every path
        sys.stderr.write(
            f"session-buddy hook: could not write banner: {_classify(exc)}\n"
        )
        sys.stderr.flush()
    return 0


if __name__ == "__main__":
    _exit_code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # Exit without the interpreter's atexit join of the probe workers. A
    # wedged probe must not keep the hook alive past its budget, and the
    # banner is already on stdout.
    os._exit(_exit_code)
