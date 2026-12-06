"""Guards for the Session-Buddy SessionStart banner hook.

The script under test is ``plugins/session-buddy/scripts/session_start_status.py``:
a user-global ``SessionStart`` command hook. It prints exactly one JSON object
on stdout, exits 0 on every path, and must never hold up the first prompt.

These tests run the script as a subprocess against a local stub server, so they
observe the contract Claude Code actually sees -- the stdout bytes, the exit
code and the wall-clock cost -- rather than a function's return value. The stub
serves the MCP endpoint and ``/health`` from an ephemeral port, so the awkward
cases (a 503 with a JSON body, a health document with no ``version``, a probe
that hangs rather than refuses) are deterministic and never touch the live
server.

Spec: ``docs/specs/2026-11-20-fleet-session-start-status-banners-design.md``
(§5, §7.2, §7.5) in the mahavishnu repo.
Plan: ``docs/plans/2026-11-21-fleet-session-start-status-banners.md`` (Task 4).
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "plugins" / "session-buddy" / "scripts" / "session_start_status.py"

# The hook's one shared probe budget, mirrored from
# ``session_start_status.PROBE_BUDGET_SECONDS``. The hook must answer inside
# it, whatever the probes are doing.
PROBE_BUDGET_SECONDS = 1.5
# The longest stderr line the hook writes, mirrored from
# ``session_start_status.MAX_DIAGNOSTIC_CHARS``.
MAX_DIAGNOSTIC_CHARS = 120
# Slack for interpreter start-up, process teardown and a loaded machine.
STARTUP_SLACK_SECONDS = 1.0
# What the sequential script this replaces took with both probes hanging:
# one timeout per probe, measured end to end on 2026-12-05. The
# concurrent script spends one budget, so it must stay well under this.
SEQUENTIAL_HANG_SECONDS = 3.0

# The stub's delays, chosen so both probes cost the same TOTAL: the MCP
# probe is two round trips and the health probe is one request, so the
# health request is given twice one round trip's delay. A concurrent
# implementation then pays one probe's cost (0.7 s) and a sequential one
# pays both (1.4 s), which is the widest gap the shared budget allows.
MCP_ROUND_TRIP_SECONDS = 0.35
HEALTH_REQUEST_SECONDS = 0.7

# How long a hung stub holds the connection open. Long past any test budget,
# short enough that a stray worker thread does not outlive the session.
HANG_SECONDS = 30.0

# A dripping stub sends the body one byte at a time. Each byte resets the
# socket's own read timer, so a socket timeout never fires: only the hook's
# shared deadline can end the wait.
DRIP_INTERVAL_SECONDS = 0.4

HEALTHY_DOC: dict[str, Any] = {
    "status": "healthy",
    "version": "1.2.3",
    "checks": {"reflection": {"status": "healthy"}},
}

LIVENESS_PAYLOAD: dict[str, Any] = {
    "service": "session-buddy",
    "version": "0.39.2",
    "uptime_seconds": 3600,
}

BANNER_PREFIX = "○○○ Session-Buddy (wedgwoodwebworks)"


@dataclass
class StubState:
    """What the stub answers, and what it observed while answering."""

    health_status: int = 200
    health_body: dict[str, Any] = field(default_factory=dict)
    health_raw: str | None = None
    health_delay: float = 0.0
    health_hang: bool = False
    health_drip: bool = False
    mcp_delay: float = 0.0
    mcp_hang: bool = False
    mcp_hang_on_tools_call: bool = False
    mcp_session_id: str = "stub-session-id"
    liveness: dict[str, Any] = field(default_factory=dict)
    requests: list[dict[str, Any]] = field(default_factory=list)


class _StubHttpServer(ThreadingHTTPServer):
    """A threaded HTTP server that knows which stub state it serves."""

    state: StubState


class _StubHandler(BaseHTTPRequestHandler):
    """Answers the two endpoints the hook probes."""

    @property
    def state(self) -> StubState:
        server = cast("_StubHttpServer", self.server)
        return server.state

    def log_message(self, *args: Any, **kwargs: Any) -> None:
        """Keep the pytest output clean."""

    def _record(self, path: str) -> int:
        self.state.requests.append(
            {"path": path, "start": time.monotonic(), "end": None}
        )
        return len(self.state.requests) - 1

    def _close_record(self, index: int) -> None:
        self.state.requests[index]["end"] = time.monotonic()

    def _respond(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _drip(self, body: bytes) -> None:
        """Send the body one byte at a time, slowly enough to reset the timer."""
        self.send_response(self.state.health_status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            for byte in body:
                self.wfile.write(bytes([byte]))
                self.wfile.flush()
                time.sleep(DRIP_INTERVAL_SECONDS)
        except OSError:
            # The client gave up and closed the socket: that is the
            # point of the test.
            pass

    def do_GET(self) -> None:
        index = self._record(self.path)
        if self.state.health_hang:
            time.sleep(HANG_SECONDS)
            return
        if self.state.health_delay:
            time.sleep(self.state.health_delay)
        body = json.dumps(self.state.health_body).encode()
        if self.state.health_raw is not None:
            body = self.state.health_raw.encode()
        if self.state.health_drip:
            self._drip(body)
            self._close_record(index)
            return
        self._respond(self.state.health_status, "application/json", body)
        self._close_record(index)

    def do_POST(self) -> None:
        index = self._record(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.state.mcp_hang:
            time.sleep(HANG_SECONDS)
            return
        if self.state.mcp_delay:
            time.sleep(self.state.mcp_delay)
        if payload.get("method") == "initialize":
            body = json.dumps(
                {"jsonrpc": "2.0", "id": payload.get("id"), "result": {}}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("mcp-session-id", self.state.mcp_session_id)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.state.mcp_hang_on_tools_call:
            # The handshake answers; the tool call never does.
            time.sleep(HANG_SECONDS)
            self._close_record(index)
            return
        else:
            envelope = {
                "jsonrpc": "2.0",
                "id": payload.get("id"),
                "result": {
                    "content": [
                        {"type": "text", "text": json.dumps(self.state.liveness)}
                    ]
                },
            }
            # FastMCP answers a tools/call over SSE, and the hook has to
            # unwrap the frame.
            body = f"event: message\ndata: {json.dumps(envelope)}\n\n".encode()
            self._respond(200, "text/event-stream", body)
        self._close_record(index)


class StubServer:
    """A local stub answering the MCP endpoint and ``/health``."""

    def __init__(self, state: StubState) -> None:
        self.state = state
        self._server = _StubHttpServer(("127.0.0.1", 0), _StubHandler)
        self._server.state = state
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.02},
            daemon=True,
        )
        self._thread.start()

    @property
    def port(self) -> int:
        return int(self._server.server_address[1])

    @property
    def health_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/health"

    @property
    def mcp_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def state() -> StubState:
    return StubState(
        health_body=dict(HEALTHY_DOC),
        liveness=dict(LIVENESS_PAYLOAD),
    )


@pytest.fixture
def stub(state: StubState) -> Iterator[StubServer]:
    server = StubServer(state)
    try:
        yield server
    finally:
        server.close()


@pytest.fixture
def refused_url() -> str:
    """A base URL whose port nothing is listening on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = int(probe.getsockname()[1])
    return f"http://127.0.0.1:{port}"


def _run_hook(
    mcp_url: str,
    health_url: str,
    stdin_text: str = '{"hook_event_name":"SessionStart","source":"startup"}',
    interpreter: str | None = None,
    timeout: float = 30.0,
) -> subprocess.CompletedProcess[str]:
    """Run the hook as a subprocess, the way Claude Code runs it."""
    env = os.environ.copy()
    env["SESSION_BUDDY_MCP_URL"] = mcp_url
    env["SESSION_BUDDY_HEALTH_URL"] = health_url
    return subprocess.run(
        [interpreter or sys.executable, str(SCRIPT)],
        input=stdin_text,
        capture_output=True,
        text=True,
        env=env,
        cwd=str(REPO_ROOT),
        timeout=timeout,
        check=False,
    )


def _banner(proc: subprocess.CompletedProcess[str]) -> str:
    """The ``systemMessage`` the hook printed."""
    payload = json.loads(proc.stdout)
    return str(payload["systemMessage"])


def _probe_lines(proc: subprocess.CompletedProcess[str]) -> list[str]:
    """The stderr lines the hook wrote about its probes."""
    return [
        line
        for line in proc.stderr.splitlines()
        if line.startswith("session-buddy hook: ") and " probe " in line
    ]


def _phase_seconds(proc: subprocess.CompletedProcess[str]) -> float:
    """How long the hook's probe phase took, as the hook itself measured it.

    The hook times the phase itself, so this is free of the cost of
    starting a process -- which the machine's load can inflate by most of
    a second, and which must not decide whether a guard passes.
    """
    for line in proc.stderr.splitlines():
        if "banner phase took" in line:
            return float(line.rsplit(" ", 1)[-1].rstrip("s"))
    raise AssertionError(f"no phase line on stderr: {proc.stderr!r}")


def _spans(state: StubState, path: str) -> list[tuple[float, float]]:
    """The (start, end) intervals of the requests the stub served."""
    spans: list[tuple[float, float]] = []
    for record in state.requests:
        if record["path"] != path:
            continue
        end = record["end"] if record["end"] is not None else record["start"]
        spans.append((float(record["start"]), float(end)))
    return spans


def _stub_span(state: StubState) -> float:
    """How long the stub was serving requests, first arrival to last answer.

    This is the probe phase as the SERVER saw it: one probe's cost when
    the probes overlap, the sum of both when they do not.
    """
    spans = [
        (float(record["start"]), float(record["end"] or record["start"]))
        for record in state.requests
    ]
    if not spans:
        return 0.0
    starts = [start for start, _ in spans]
    ends = [end for _, end in spans]
    return max(ends) - min(starts)


def _stub_span_of(state: StubState, path: str) -> float:
    """How long the stub spent on the requests for one path."""
    spans = _spans(state, path)
    if not spans:
        return 0.0
    return max(end for _, end in spans) - min(start for start, _ in spans)


def _overlaps(state: StubState) -> bool:
    """True when the health request started while an MCP request was in flight.

    The comparison is against the FIRST MCP round trip, not the last: a
    sequential implementation starts the health request only after the MCP
    chain has finished, so the margin is a whole round trip either way.
    """
    health = _spans(state, "/health")
    mcp = _spans(state, "/mcp")
    if not health or not mcp:
        return False
    health_start = health[0][0]
    mcp_first_end = mcp[0][1]
    return health_start < mcp_first_end


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_stdout_carries_exactly_one_json_object(stub: StubServer) -> None:
    """stdout holds one JSON object and nothing else around it.

    Claude Code parses stdout as JSON only when it is exactly one object;
    anything else reaches the model as plain text.
    """
    proc = _run_hook(stub.mcp_url, stub.health_url)

    assert proc.returncode == 0
    # json.loads rejects a second object, trailing prose or a stray line.
    payload = json.loads(proc.stdout)
    assert isinstance(payload, dict)
    assert list(payload) == ["systemMessage"]
    assert proc.stdout.count("\n") == 1


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_exit_code_is_zero_and_the_banner_says_unreachable(
    refused_url: str,
) -> None:
    """Both probes refused: the hook still exits 0 and says UNREACHABLE."""
    proc = _run_hook(f"{refused_url}/mcp", f"{refused_url}/health")

    assert proc.returncode == 0
    authority = refused_url.split("://", 1)[1]
    assert _banner(proc) == (
        f"{BANNER_PREFIX}: UNREACHABLE at {authority}, "
        "memory tools will not work this session"
    )


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_health_503_with_a_json_body_reports_degraded(stub: StubServer) -> None:
    """A degraded feed answers 503 with a JSON body: DEGRADED, not UNREACHABLE."""
    stub.state.health_status = 503
    stub.state.health_body = {
        "status": "degraded",
        "version": "1.2.3",
        "checks": {"reflection": {"status": "unhealthy"}},
    }

    proc = _run_hook(stub.mcp_url, stub.health_url)

    assert proc.returncode == 0
    banner = _banner(proc)
    assert banner == (
        f"{BANNER_PREFIX}: DEGRADED, v1.2.3, MCP ok, 0/1 feeds healthy, uptime 1h 0m"
    )
    assert "UNREACHABLE" not in banner


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_health_unreachable_reports_unreachable(
    stub: StubServer, refused_url: str
) -> None:
    """A refused /health means the service cannot be reached.

    The health document is the source of truth for the service's own state,
    so a banner that says "alive" without it would be a guess.
    """
    proc = _run_hook(stub.mcp_url, f"{refused_url}/health")

    assert proc.returncode == 0
    banner = _banner(proc)
    authority = refused_url.split("://", 1)[1]
    assert banner == (
        f"{BANNER_PREFIX}: UNREACHABLE at {authority}, health endpoint unreachable"
    )
    assert "alive" not in banner


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_mcp_unreachable_with_healthy_health_reports_partially_up(
    stub: StubServer, refused_url: str
) -> None:
    """The tool surface is down but the service is up: partially up."""
    proc = _run_hook(f"{refused_url}/mcp", stub.health_url)

    assert proc.returncode == 0
    banner = _banner(proc)
    assert banner == (
        f"{BANNER_PREFIX}: partially up, v1.2.3, MCP unreachable, "
        "1/1 feeds healthy, memory tools will not work"
    )
    assert "UNREACHABLE" not in banner


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_health_document_with_a_version_reports_it(stub: StubServer) -> None:
    """The version fragment is present when the health document has one."""
    proc = _run_hook(stub.mcp_url, stub.health_url)

    banner = _banner(proc)
    assert banner == (
        f"{BANNER_PREFIX}: alive, v1.2.3, MCP ok, 1/1 feeds healthy, uptime 1h 0m"
    )


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_health_document_without_a_version_omits_the_version_fragment(
    stub: StubServer,
) -> None:
    """No version in the health document means NO version fragment at all.

    Not "v?" and not "vNone": a placeholder is still a version claim about a
    version nobody published. Oneiric's /health answers with no version.
    """
    stub.state.health_body = {
        "status": "healthy",
        "checks": {"reflection": {"status": "healthy"}},
    }

    proc = _run_hook(stub.mcp_url, stub.health_url)

    assert proc.returncode == 0
    banner = _banner(proc)
    assert banner == (
        f"{BANNER_PREFIX}: alive, MCP ok, 1/1 feeds healthy, uptime 1h 0m"
    )
    assert "vNone" not in proc.stdout
    assert "v?" not in proc.stdout


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_health_document_with_a_null_version_omits_the_version_fragment(
    stub: StubServer,
) -> None:
    """A null version is no version."""
    stub.state.health_body = {
        "status": "healthy",
        "version": None,
        "checks": {"reflection": {"status": "healthy"}},
    }

    proc = _run_hook(stub.mcp_url, stub.health_url)

    assert proc.returncode == 0
    banner = _banner(proc)
    assert banner == (
        f"{BANNER_PREFIX}: alive, MCP ok, 1/1 feeds healthy, uptime 1h 0m"
    )
    assert "vNone" not in proc.stdout


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_stderr_carries_one_bounded_diagnostic_line_per_probe(
    stub: StubServer,
) -> None:
    """Each probe writes ONE bounded line to stderr, and stdout stays clean.

    The banner is a point-in-time snapshot, so the stderr line is what tells
    the operator whether a probe was refused, timed out or got a malformed
    body. It must not carry the server's text, or a session-start hook
    becomes a way to dump a 4 KB error into the transcript.
    """
    proc = _run_hook(stub.mcp_url, stub.health_url)

    lines = _probe_lines(proc)
    assert len(lines) == 2
    assert any("mcp probe ok in " in line for line in lines)
    assert any("health probe http 200 in " in line for line in lines)
    for line in lines:
        assert len(line) <= MAX_DIAGNOSTIC_CHARS

    # stdout is untouched by the diagnostics: still exactly one JSON object.
    payload = json.loads(proc.stdout)
    assert list(payload) == ["systemMessage"]


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_the_diagnostic_does_not_grow_with_the_response_body(
    stub: StubServer,
) -> None:
    """A big response must not make a big diagnostic line.

    A session-start hook that dumps the server's text into the transcript
    is a new problem, not a diagnostic: the line stays bounded whatever
    the server sends.
    """
    stub.state.health_body = {
        "status": "healthy",
        "version": "1.2.3",
        "checks": {"reflection": {"status": "healthy"}},
        "notes": "x" * 20_000,
    }

    proc = _run_hook(stub.mcp_url, stub.health_url)

    assert proc.returncode == 0
    for line in proc.stderr.splitlines():
        assert len(line) <= MAX_DIAGNOSTIC_CHARS
    # The banner is a narrow projection too: no response body in it.
    assert "xxxx" not in proc.stdout


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_the_diagnostic_names_the_http_status_of_a_degraded_probe(
    stub: StubServer,
) -> None:
    """A 503 is a reachable service with a bad status, and says so."""
    stub.state.health_status = 503
    stub.state.health_body = {
        "status": "degraded",
        "version": "1.2.3",
        "checks": {"reflection": {"status": "unhealthy"}},
    }

    proc = _run_hook(stub.mcp_url, stub.health_url)

    assert any("health probe http 503 in " in line for line in _probe_lines(proc))


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_the_diagnostic_names_a_refused_probe(
    stub: StubServer, refused_url: str
) -> None:
    """A refused connection is reported as refused, not as a generic failure."""
    proc = _run_hook(stub.mcp_url, f"{refused_url}/health")

    assert any("health probe refused in " in line for line in _probe_lines(proc))


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_the_diagnostic_names_a_malformed_body(stub: StubServer) -> None:
    """A body that is not a health document is reported as malformed."""
    stub.state.health_raw = "not a health document"

    proc = _run_hook(stub.mcp_url, stub.health_url)

    assert any("health probe malformed body in " in line for line in _probe_lines(proc))


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_empty_stdin_does_not_hang(stub: StubServer) -> None:
    """The hook drains stdin, so an empty payload cannot block it."""
    started = time.monotonic()
    proc = _run_hook(stub.mcp_url, stub.health_url, stdin_text="")
    elapsed = time.monotonic() - started

    assert proc.returncode == 0
    assert elapsed < PROBE_BUDGET_SECONDS + STARTUP_SLACK_SECONDS
    assert BANNER_PREFIX in _banner(proc)


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_a_hung_probe_is_cut_off_and_the_hook_still_exits_zero(
    stub: StubServer,
) -> None:
    """A probe that hangs is cut off by the deadline; the hook still answers.

    The stub accepts the connection and never replies, so the probe cannot
    finish on its own. The shared deadline must end the wait and the hook
    must exit 0 inside its budget.

    The sequential script this replaces spent one timeout per probe: it
    took 3.65 s end to end with both probes hanging. The concurrent script
    spends ONE budget, so its probe phase cannot exceed that budget, and
    the end-to-end time cannot reach the sequential figure.
    """
    stub.state.health_hang = True
    stub.state.mcp_hang = True

    started = time.monotonic()
    proc = _run_hook(stub.mcp_url, stub.health_url)
    elapsed = time.monotonic() - started

    assert proc.returncode == 0
    # The probe phase itself is bounded by the one shared budget.
    assert _phase_seconds(proc) < PROBE_BUDGET_SECONDS + 0.5
    # End to end, including the cost of starting the process, the hook is
    # still well inside the sequential figure of 3.65 s.
    assert elapsed < SEQUENTIAL_HANG_SECONDS
    assert "UNREACHABLE" in _banner(proc)
    # The hook says on stderr which probe it had to cut off, so the
    # diagnosis does not need a re-run.
    assert "cut off by the deadline" in proc.stderr


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_a_hanging_second_mcp_round_trip_still_respects_the_deadline(
    stub: StubServer,
) -> None:
    """The deadline bounds the WHOLE probe, not each of its round trips.

    The MCP probe is two round trips. A server that answers the handshake
    and then hangs on the tool call would cost two timeouts if the budget
    were spent per request; the shared budget must end the second round
    trip with the first one already paid for.
    """
    stub.state.mcp_hang_on_tools_call = True

    started = time.monotonic()
    proc = _run_hook(stub.mcp_url, stub.health_url)
    elapsed = time.monotonic() - started

    assert proc.returncode == 0
    # One budget for the whole probe: a per-request budget would let the
    # second round trip start a fresh 1.5 s timeout and take 3 s.
    assert _phase_seconds(proc) < 1.5 * PROBE_BUDGET_SECONDS
    assert elapsed < SEQUENTIAL_HANG_SECONDS
    # The MCP probe never completed: it either timed out inside the budget
    # or was cut off by it.
    mcp_line = next(line for line in _probe_lines(proc) if "mcp probe" in line)
    assert " ok " not in mcp_line


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_a_dripping_probe_is_cut_off_by_the_shared_deadline(
    stub: StubServer,
) -> None:
    """Only the shared deadline can end a probe that keeps trickling bytes.

    A socket timeout is reset by every byte the server sends, so a server
    that dribbles its answer never trips one. Without the deadline the
    hook would wait for the whole body, and the session would wait with it.
    """
    stub.state.health_drip = True

    started = time.monotonic()
    proc = _run_hook(stub.mcp_url, stub.health_url)
    elapsed = time.monotonic() - started

    assert proc.returncode == 0
    assert _phase_seconds(proc) < PROBE_BUDGET_SECONDS + 0.5
    assert elapsed < SEQUENTIAL_HANG_SECONDS
    assert "cut off by the deadline" in proc.stderr


@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_the_two_probes_run_concurrently_under_one_budget(
    stub: StubServer,
) -> None:
    """The MCP probe and the health probe overlap; the wall clock is one budget.

    The MCP probe is two round trips and the health probe is one request, so
    a sequential implementation pays for both probes and a concurrent one
    pays for the slower of the two. Running them one after another would
    also let the MCP probe starve the health probe of the shared budget,
    so the health detail would go missing from the banner.
    """
    stub.state.mcp_delay = MCP_ROUND_TRIP_SECONDS
    stub.state.health_delay = HEALTH_REQUEST_SECONDS

    started = time.monotonic()
    proc = _run_hook(stub.mcp_url, stub.health_url)
    elapsed = time.monotonic() - started

    assert proc.returncode == 0
    banner = _banner(proc)

    # Both probes actually ran.
    paths = [str(record["path"]) for record in stub.state.requests]
    assert paths.count("/mcp") == 2
    assert paths.count("/health") == 1

    # ... and they overlapped in time.
    assert _overlaps(stub.state)

    # The health probe's answer reached the banner, so it finished inside
    # the shared budget instead of being starved by the MCP probe.
    assert "1/1 feeds healthy" in banner

    # The phase costs one probe, not the sum of the two. The bound sits
    # halfway between the two, so a sequential implementation has to clear
    # it by a whole probe's cost.
    probe_cost = 2 * MCP_ROUND_TRIP_SECONDS
    assert _phase_seconds(proc) < 1.5 * probe_cost
    # The server saw the same thing: one probe's cost, not the sum of two.
    assert _stub_span(stub.state) < 1.5 * probe_cost

    # The hook as a whole still answers inside its budget.
    assert elapsed < PROBE_BUDGET_SECONDS + STARTUP_SLACK_SECONDS


@pytest.mark.skipif(
    not Path("/usr/bin/python3").exists(),
    reason="no system python3 to prove the 3.9 floor",
)
@pytest.mark.req(["REQ-FLEETHOOK-001", "REQ-FLEETHOOK-007"])
def test_the_hook_runs_on_the_system_python(stub: StubServer) -> None:
    """The hook is registered user-globally, so it must run on system Python.

    ``/usr/bin/python3`` is 3.9 here. The script is stdlib-only and has no
    3.10+ syntax, because the registration pins an absolute interpreter path
    and cannot assume a venv.
    """
    proc = _run_hook(
        stub.mcp_url,
        stub.health_url,
        interpreter="/usr/bin/python3",
    )

    assert proc.returncode == 0
    assert BANNER_PREFIX in _banner(proc)
