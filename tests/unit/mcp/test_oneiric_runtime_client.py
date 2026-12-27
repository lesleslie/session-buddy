"""Unit tests: Session-Buddy reports runtime facts through ``CommonMCPClient``.

Plan #16 Task 11 replaced the hand-rolled JSON-RPC POST in
``session_buddy/mcp/oneiric_runtime.py`` with mcp-common's
``CommonMCPClient`` plus a per-component service token. These tests pin the
wire contract Oneiric's ``oneiric_report_runtime`` now expects:

* the canonical component identity (``component`` / ``session-buddy`` /
  ``session-buddy``) and exactly the five report arguments -- no envelope;
* the token resolved for component ``session-buddy``, one session per push
  that is closed again, and a per-call timeout on ``call_tool``;
* fail-soft behaviour on every consumed error channel -- a missing or unsafe
  token, a rejected report (``isError`` / ``success: false``), ``MCPError``,
  a timeout, HTTP 5xx, a refused connection, a failed session open and the
  loopback guard -- with the token never reaching a log record.

The client, the token resolver and the facts builder are replaced at the
module boundary, so no socket is opened, no token file is read and the
assertions do not depend on the shape of the loaded settings.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any, Self

import pytest
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolResult, TextContent
from mcp_common.auth.exceptions import (
    LocalTokenFilePermissionError,
    LocalTokenNotFoundError,
)
from mcp_common.clients import (
    MCPClientConnectionError,
    MCPClientHTTPError,
    MCPClientTimeoutError,
)

COMPONENT = "session-buddy"
SENTINEL_TOKEN = "onr_sentinel-never-log-this-0123456789abcdefghijklmnop"
LOOPBACK_MCP_URL = "http://127.0.0.1:8681/mcp"
RUNTIME_FACTS = {"enabled": True, "source": "session_buddy.mcp.oneiric_runtime"}


def _module() -> Any:
    """Import the module under test inside the test (conftest purges stubs)."""
    from session_buddy.mcp import oneiric_runtime

    return oneiric_runtime


def _ok_result() -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text='{"success": true}')],
        structured_content={"success": True},
    )


def _error_result() -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text="denied")],
        is_error=True,
    )


def _rejected_result() -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text='{"success": false}')],
        structured_content={"success": False, "error": "rejected"},
    )


class _FakeClient:
    """Stand-in for ``CommonMCPClient`` that records what it is given."""

    result: CallToolResult = _ok_result()
    enter_error: BaseException | None = None
    call_error: BaseException | None = None

    def __init__(
        self,
        base_url: str,
        timeout: float = 30.0,
        token: str | None = None,
    ) -> None:
        self.base_url = base_url
        self.timeout = timeout
        self.token = token
        self.entered = False
        self.exited = False
        self.calls: list[tuple[str, dict[str, Any], float | None]] = []

    async def __aenter__(self) -> Self:
        if type(self).enter_error is not None:
            raise type(self).enter_error
        self.entered = True
        return self

    async def __aexit__(
        self,
        exc_type: object,
        exc_val: object,
        exc_tb: object,
    ) -> bool:
        self.exited = True
        return False

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        timeout: float | None = 5.0,
    ) -> CallToolResult:
        self.calls.append((name, arguments, timeout))
        if type(self).call_error is not None:
            raise type(self).call_error
        return type(self).result


def _install_fake_client(
    monkeypatch: pytest.MonkeyPatch,
    mod: Any,
    *,
    result: CallToolResult | None = None,
    enter_error: BaseException | None = None,
    call_error: BaseException | None = None,
) -> list[_FakeClient]:
    """Replace ``mod.CommonMCPClient``; return the instances it constructs."""
    created: list[_FakeClient] = []

    class _Recording(_FakeClient):
        def __init__(
            self,
            base_url: str,
            timeout: float = 30.0,
            token: str | None = None,
        ) -> None:
            super().__init__(base_url, timeout=timeout, token=token)
            created.append(self)

    _Recording.result = result if result is not None else _ok_result()
    _Recording.enter_error = enter_error
    _Recording.call_error = call_error
    monkeypatch.setattr(mod, "CommonMCPClient", _Recording)
    return created


def _install_runtime_facts(monkeypatch: pytest.MonkeyPatch, mod: Any) -> None:
    """Replace the facts builder with a fixed payload."""
    monkeypatch.setattr(mod, "_build_runtime_facts", lambda _settings: RUNTIME_FACTS)


def _install_token_resolver(
    monkeypatch: pytest.MonkeyPatch,
    mod: Any,
    *,
    token: str = SENTINEL_TOKEN,
    error: BaseException | None = None,
) -> list[str]:
    """Replace ``mod.resolve_service_token``; return the components asked for."""
    resolved: list[str] = []

    def _resolve(component: str) -> str:
        resolved.append(component)
        if error is not None:
            raise error
        return token

    monkeypatch.setattr(mod, "resolve_service_token", _resolve)
    return resolved


_FAILURE_SCENARIOS: list[tuple[str, dict[str, Any]]] = [
    (
        "missing token",
        {
            "token_error": LocalTokenNotFoundError(
                f"no local token for component {COMPONENT!r}"
            )
        },
    ),
    (
        "token permission error",
        {
            "token_error": LocalTokenFilePermissionError(
                "local token directory cannot be inspected"
            )
        },
    ),
    ("isError result", {"result": _error_result()}),
    ("success false", {"result": _rejected_result()}),
    ("MCPError", {"call_error": MCPError(-32600, "auth rejected")}),
    ("timeout", {"call_error": MCPClientTimeoutError("timed out after 5.0 seconds")}),
    (
        "http 5xx",
        {"call_error": MCPClientHTTPError("MCP server returned HTTP 503", 503)},
    ),
    (
        "connection error",
        {"call_error": MCPClientConnectionError("connection closed")},
    ),
    (
        "connect refused",
        {"enter_error": MCPClientConnectionError("MCP connect failed")},
    ),
    ("session open failure", {"enter_error": MCPError(-32603, "initialize failed")}),
    # The real client refuses to attach a bearer token to a non-loopback host.
    ("loopback guard", {"real_client": True, "url": "http://10.0.0.1:8681/mcp"}),
]


def _install_scenario(
    monkeypatch: pytest.MonkeyPatch,
    mod: Any,
    scenario: dict[str, Any],
) -> list[_FakeClient]:
    _install_runtime_facts(monkeypatch, mod)
    _install_token_resolver(monkeypatch, mod, error=scenario.get("token_error"))
    if scenario.get("real_client"):
        monkeypatch.setattr(mod, "ONEIRIC_MCP_URL", scenario["url"])
        return []
    return _install_fake_client(
        monkeypatch,
        mod,
        result=scenario.get("result"),
        enter_error=scenario.get("enter_error"),
        call_error=scenario.get("call_error"),
    )


@pytest.mark.unit
async def test_report_uses_component_identity_and_five_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One report, canonical component id, exactly the five arguments."""
    mod = _module()
    created = _install_fake_client(monkeypatch, mod)
    _install_token_resolver(monkeypatch, mod)
    _install_runtime_facts(monkeypatch, mod)

    await mod.report_runtime_to_oneiric()

    assert len(created) == 1, f"expected one client session; got {len(created)}"
    client = created[0]
    assert len(client.calls) == 1, f"expected one tool call; got {client.calls}"
    name, arguments, _timeout = client.calls[0]

    assert name == "oneiric_report_runtime"
    assert set(arguments) == {
        "domain",
        "key",
        "provider",
        "runtime_facts",
        "caller_component",
    }, f"unexpected argument set: {sorted(arguments)}"
    assert "envelope" not in arguments
    assert arguments["domain"] == "component"
    assert arguments["key"] == COMPONENT
    assert arguments["provider"] == COMPONENT
    assert arguments["caller_component"] == COMPONENT
    assert arguments["runtime_facts"] is RUNTIME_FACTS


@pytest.mark.unit
async def test_report_uses_service_token_closes_session_and_passes_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The token is resolved for ``session-buddy`` and the session is closed."""
    mod = _module()
    created = _install_fake_client(monkeypatch, mod)
    resolved = _install_token_resolver(monkeypatch, mod)
    _install_runtime_facts(monkeypatch, mod)

    await mod.report_runtime_to_oneiric()

    assert resolved == [COMPONENT], f"token resolved for {resolved}"
    assert len(created) == 1
    client = created[0]

    assert client.token == SENTINEL_TOKEN
    assert client.base_url == LOOPBACK_MCP_URL
    assert client.entered, "the client session must be opened"
    assert client.exited, "the client session must be closed again"

    assert client.timeout == mod.ONEIRIC_PUSH_TIMEOUT_SECONDS
    _name, _arguments, timeout = client.calls[0]
    assert timeout == mod.ONEIRIC_PUSH_TIMEOUT_SECONDS
    assert isinstance(timeout, float)


@pytest.mark.unit
async def test_report_fail_soft_on_all_error_channels(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Every consumed error channel logs ``status=fail`` and never raises."""
    mod = _module()
    caplog.set_level(logging.WARNING, logger="session_management")

    for label, scenario in _FAILURE_SCENARIOS:
        _install_scenario(monkeypatch, mod, scenario)
        caplog.clear()

        result = await mod.report_runtime_to_oneiric()

        assert result is None, f"{label}: helper must return None; got {result!r}"
        failures = [
            record
            for record in caplog.records
            if record.levelno >= logging.WARNING
            and "status=fail" in record.getMessage()
        ]
        assert failures, (
            f"{label}: expected a status=fail warning; captured "
            f"{[record.getMessage() for record in caplog.records]}"
        )
        assert SENTINEL_TOKEN not in caplog.text, (
            f"{label}: the token leaked into the logs"
        )


@pytest.mark.unit
def test_runtime_facts_fall_back_to_default_websocket_port() -> None:
    """SessionBuddySettings omits websocket_port; facts still carry 8677."""
    mod = _module()
    settings = SimpleNamespace(
        llm=SimpleNamespace(default_provider="minimax", fallback_providers=()),
        bodai_events=SimpleNamespace(
            enabled=False, stream="bodai", consumer_group="sb"
        ),
        http_port=8678,
    )
    facts = mod._build_runtime_facts(settings)
    assert "ws:8677" in facts["features"]
    assert facts["config"]["network"]["websocket_port"] == 8677
