"""Integration test: Session-Buddy pushes runtime facts to Oneiric (Phase 3).

Three scenarios, each guarded by ``_oneiric_reachable()`` so the test
suite skips cleanly when the Oneiric MCP HTTP endpoint is offline:

* ``test_session_buddy_boot_pushes_runtime_to_oneiric`` — call the
  helper directly, then poll Oneiric for the single
  ``component / session-buddy`` fact and assert the runtime block
  carries the expected capability tags + config snapshot. The push is
  authenticated, so it also needs a minted service token
  (``oneiric auth issue-token --component session-buddy``) and skips
  when none can be resolved.

* ``test_session_buddy_no_oneiric_imports`` — grep the helper for
  ``from oneiric|import oneiric``, ``import httpx`` and ``tools/call``
  and assert zero hits. Pins the CommonMCPClient-only contract so a
  future refactor cannot silently re-introduce the resolver chain
  Phase 1/2 spent effort decoupling, or the hand-rolled JSON-RPC POST
  that Plan #16 Task 11 replaced.

* ``test_session_buddy_fail_soft_on_push_failure`` — make the client
  session fail to open, call the helper, assert it returns cleanly
  without raising. Pins the contract that Oneiric unavailability MUST
  NOT block SB boot.

All three skip cleanly when Oneiric's MCP HTTP endpoint is not
reachable on ``127.0.0.1:8681`` (guards unit CI). Marked with
``@pytest.mark.integration`` AND ``@pytest.mark.slow`` per project
conventions. asyncio_mode is ``auto`` per project pyproject, so no
``@pytest.mark.asyncio`` decorator.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx2 as httpx
import pytest

pytestmark = [pytest.mark.integration, pytest.mark.slow]

ONEIRIC_BASE_URL = "http://127.0.0.1:8681"
ONEIRIC_HEALTH_TIMEOUT_SECONDS = 5.0
PUSH_PROPAGATION_TIMEOUT_SECONDS = 30.0
PUSH_POLL_INTERVAL_SECONDS = 1.0

REPO_ROOT = Path(__file__).resolve().parents[2]
HELPER_PATH = REPO_ROOT / "session_buddy" / "mcp" / "oneiric_runtime.py"
SERVER_OPTIMIZED_PATH = REPO_ROOT / "session_buddy" / "server_optimized.py"

EXPECTED_KEY = "session-buddy"
EXPECTED_PROVIDER = "session-buddy"
EXPECTED_DOMAIN = "component"
EXPECTED_CALLER = "session-buddy"


def _oneiric_reachable(
    timeout_seconds: float = ONEIRIC_HEALTH_TIMEOUT_SECONDS,
) -> bool:
    """Probe the Oneiric MCP HTTP endpoint via a JSON-RPC tools/list call."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            response = httpx.post(
                f"{ONEIRIC_BASE_URL}/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": str(uuid.uuid4()),
                    "method": "tools/list",
                    "params": {},
                },
                timeout=2.0,
            )
            if response.status_code == 200:
                return True
        except httpx.RequestError, httpx.TimeoutException:
            time.sleep(0.5)
    return False


def _service_token_available() -> bool:
    """Return True when a ``session-buddy`` service token can be resolved.

    Token provisioning is operator-gated (Plan #16 Task 4 Step 6): with no
    token the push fails soft and Oneiric never records the fact, so the
    live assertion below cannot run.
    """
    from mcp_common.auth.exceptions import (
        LocalTokenFilePermissionError,
        LocalTokenNotFoundError,
    )
    from mcp_common.auth.local_token import resolve_service_token

    try:
        resolve_service_token(EXPECTED_CALLER)
    except LocalTokenNotFoundError, LocalTokenFilePermissionError:
        return False
    return True


def _fetch_runtime_block(
    *, domain: str, key: str, provider: str
) -> dict[str, Any] | None:
    """Call ``oneiric_get_adapter_health`` via JSON-RPC; return runtime block."""
    try:
        response = httpx.post(
            f"{ONEIRIC_BASE_URL}/mcp",
            json={
                "jsonrpc": "2.0",
                "id": str(uuid.uuid4()),
                "method": "tools/call",
                "params": {
                    "name": "oneiric_get_adapter_health",
                    "arguments": {
                        "domain": domain,
                        "key": key,
                        "provider": provider,
                    },
                },
            },
            timeout=5.0,
        )
        response.raise_for_status()
    except httpx.RequestError, httpx.TimeoutException:
        return None
    envelope: dict[str, Any] = response.json()
    result: dict[str, Any] = envelope.get("result") or {}
    runtime: dict[str, Any] | None = result.get("runtime")
    return runtime if isinstance(runtime, dict) else None


async def test_session_buddy_boot_pushes_runtime_to_oneiric() -> None:
    """After ``report_runtime_to_oneiric``, Oneiric sees the SB fact.

    SB has no per-adapter enum, so the single fact is the component
    itself: ``component / session-buddy / session-buddy``. We assert the
    runtime block carries the canonical capability tags and the expected
    source tag.
    """
    if not _oneiric_reachable():
        pytest.skip("Oneiric MCP HTTP endpoint unreachable on 127.0.0.1:8681")
    if not _service_token_available():
        pytest.skip(
            "no session-buddy service token; mint one with "
            "'oneiric auth issue-token --component session-buddy'",
        )

    from session_buddy.mcp.oneiric_runtime import report_runtime_to_oneiric
    from session_buddy.settings import get_settings

    settings = get_settings()
    await report_runtime_to_oneiric()

    deadline = time.monotonic() + PUSH_PROPAGATION_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        runtime = _fetch_runtime_block(
            domain=EXPECTED_DOMAIN,
            key=EXPECTED_KEY,
            provider=EXPECTED_PROVIDER,
        )
        if runtime is not None:
            features = runtime.get("features") or []
            assert "enabled" in runtime, "runtime block missing 'enabled'"
            assert isinstance(features, list) and features, (
                f"features empty in runtime block: {runtime}"
            )
            assert runtime.get("source") == "session_buddy.mcp.oneiric_runtime", (
                f"runtime source tag mismatch: {runtime.get('source')!r}"
            )
            expected_llm_tag = f"llm:{settings.llm.default_provider}"
            assert expected_llm_tag in features, (
                f"missing capability tag {expected_llm_tag!r} in {features!r}"
            )
            assert "storage:duckdb" in features, (
                f"missing storage:duckdb tag in {features!r}"
            )
            assert f"http:{settings.http_port}" in features, (
                f"missing http:{settings.http_port} tag in {features!r}"
            )
            ws_port = getattr(settings, "websocket_port", 8677)
            assert f"ws:{ws_port}" in features, (
                f"missing ws:{ws_port} tag in {features!r}"
            )
            config = runtime.get("config") or {}
            llm_config = config.get("llm") or {}
            assert llm_config.get("default_provider") == settings.llm.default_provider
            return
        await asyncio.sleep(PUSH_POLL_INTERVAL_SECONDS)

    pytest.fail(
        f"Oneiric did not reflect {EXPECTED_DOMAIN}/{EXPECTED_KEY} fact within "
        f"{PUSH_PROPAGATION_TIMEOUT_SECONDS}s",
    )


def test_session_buddy_no_oneiric_imports() -> None:
    """The helper MUST NOT import oneiric directly or hand-roll the POST.

    Phase 1/2 spent effort decoupling the runtime-fact push from the
    oneiric resolver chain, and Plan #16 Task 11 moved the transport to
    mcp-common's ``CommonMCPClient``. This test pins both halves of that
    contract for the helper. We intentionally do NOT scan
    ``server_optimized.py`` here — that file pre-exists with a
    legitimate ``from oneiric.core.logging`` import for the
    logging-infrastructure surface, which is unrelated to the
    runtime-fact push and is pure-additive protected.
    """
    assert HELPER_PATH.exists(), f"expected {HELPER_PATH} to exist"
    text = HELPER_PATH.read_text(encoding="utf-8")
    forbidden = (
        "from oneiric",
        "import oneiric",
        "import httpx",
        "tools/call",
    )
    hits = [line for line in text.splitlines() if any(f in line for f in forbidden)]
    assert not hits, (
        f"file={HELPER_PATH} must not import oneiric directly or POST raw "
        f"JSON-RPC; found hits={hits!r}"
    )


async def test_session_buddy_fail_soft_on_push_failure() -> None:
    """Helper MUST swallow a Oneiric outage and return None (no raise).

    Oneiric unavailability MUST NOT block SB boot. The facts builder, the
    token resolver and the client are replaced at the module boundary so
    the simulated outage is the only failure in play.
    """
    from mcp_common.clients import MCPClientConnectionError

    from session_buddy.mcp import oneiric_runtime

    class _UnreachableClient:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            """Accept the CommonMCPClient constructor arguments."""

        async def __aenter__(self) -> Any:
            raise MCPClientConnectionError("simulated oneiric outage")

        async def __aexit__(self, *_exc: object) -> bool:
            return False

    with (
        patch.object(
            oneiric_runtime,
            "_build_runtime_facts",
            lambda _settings: {"enabled": True},
        ),
        patch.object(
            oneiric_runtime,
            "resolve_service_token",
            lambda component: "onr_integration-test-token",
        ),
        patch.object(oneiric_runtime, "CommonMCPClient", _UnreachableClient),
    ):
        result = await oneiric_runtime.report_runtime_to_oneiric()
    assert result is None, f"helper must return None on push failure; got {result!r}"
