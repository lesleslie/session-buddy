"""Tests for ``session_buddy.cli.base.start_server_handler`` after the
mcp-common launcher migration (Phase 4d, REQ-013).

The handler now delegates the FastMCP ``run`` call to
``mcp_common.server.launcher.launch`` so transport/http, uvicorn
grace timeout, and secrets loading are enforced by mcp-common rather
than scattered across per-component glue. These tests pin the new
contract:

- The pre-bind ``_port_holder`` check still raises SystemExit when the
  target port is held (the bind-fail-exit death loop fix stays).
- When the port is free, ``start_server_handler`` calls the launcher's
  ``launch(...)`` with the right kwargs (component_name, host, port,
  secrets_path).
- The launcher's ``build_server`` closure returns the module-level
  ``mcp`` instance — no inline ``FastMCP(...)`` rebuild, no
  session_lifecycle loss.
"""

from __future__ import annotations

from contextlib import nullcontext
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def fake_mcp() -> MagicMock:
    """A MagicMock that quacks like the module-level FastMCP instance."""
    return MagicMock(name="mcp")


# ---------------------------------------------------------------------------
# Port-held pre-bind check (unchanged by migration)
# ---------------------------------------------------------------------------


def test_start_server_handler_raises_systemexit_when_port_held(
    fake_mcp: MagicMock,
) -> None:
    """Pre-bind check fires BEFORE launch() is called.

    Regression pin for the bind-fail-exit death loop fix from
    ``session_buddy.cli.base:117-125``. The launcher must NOT be invoked
    when the port is held.
    """
    with (
        patch("session_buddy.cli.base._port_holder", return_value=(4242, "fake")),
        patch(
            "session_buddy.server_optimized.mcp",
            fake_mcp,
        ),
        patch("mcp_common.server.launch") as mock_launch,
    ):
        from session_buddy.cli.base import start_server_handler

        with pytest.raises(SystemExit) as exc_info:
            start_server_handler()

    assert "4242" in str(exc_info.value)
    mock_launch.assert_not_called()


# ---------------------------------------------------------------------------
# launch() wiring (new post-migration contract)
# ---------------------------------------------------------------------------


def test_start_server_handler_calls_launch_with_lambda_mcp(
    fake_mcp: MagicMock,
) -> None:
    """When the port is free, ``launch(...)`` is called exactly once with
    ``build_server`` returning the module-level ``mcp`` instance.
    """
    with (
        patch("session_buddy.cli.base._port_holder", return_value=None),
        patch(
            "session_buddy.server_optimized.mcp",
            fake_mcp,
        ),
        patch("asyncio.run") as mock_asyncio_run,
        patch("mcp_common.server.launch") as mock_launch,
    ):
        from session_buddy.cli.base import start_server_handler

        start_server_handler()

        # TWO asyncio.run calls, in this order: the Phase-3 component-boot
        # hook's fire-and-forget push of runtime facts to Oneiric, then the
        # launcher's run. The single-call assertion was written before the
        # boot hook existed and outlived it.
        assert mock_asyncio_run.call_count == 2
        mock_launch.assert_called_once()

        # The single positional arg to asyncio.run is the coroutine from
        # launch(...). Inspect what was passed to launch() directly.
        kwargs = mock_launch.call_args.kwargs
        assert kwargs["component_name"] == "session-buddy"
        assert kwargs["host"] == "127.0.0.1"
        assert kwargs["port"] == 8678
        # build_server is a zero-arg callable (variadic per REQ-003).
        #
        # It has to be CALLED while the patch is still in place: it returns
        # the module-level ``mcp``, which the patch replaces. Calling it
        # after the context exits reads the restored real FastMCP instance
        # instead, which is what this assertion used to do.
        assert kwargs["build_server"]() is fake_mcp


def test_start_server_handler_passes_component_name_session_buddy(
    fake_mcp: MagicMock,
) -> None:
    """``component_name`` is the fleet-standard identifier
    ``"session-buddy"`` (matches the value used in plists, logs,
    Akosha routing, and the design note's pre-warm surface)."""
    with (
        patch("session_buddy.cli.base._port_holder", return_value=None),
        patch(
            "session_buddy.server_optimized.mcp",
            fake_mcp,
        ),
        patch("asyncio.run"),
        patch("mcp_common.server.launch") as mock_launch,
    ):
        from session_buddy.cli.base import start_server_handler

        start_server_handler()

    assert mock_launch.call_args.kwargs["component_name"] == "session-buddy"


def test_start_server_handler_passes_secrets_path(
    fake_mcp: MagicMock,
) -> None:
    """``secrets_path`` defaults to ``~/.config/secrets.env``.

    Trap F from the launcher cookbook: the launcher reads this file via
    ``setdefault`` (additive — no regression for vars already set). The
    path is required so launchd-managed processes that don't inherit
    shell init files still get API keys.
    """
    from pathlib import Path

    with (
        patch("session_buddy.cli.base._port_holder", return_value=None),
        patch(
            "session_buddy.server_optimized.mcp",
            fake_mcp,
        ),
        patch("asyncio.run"),
        patch("mcp_common.server.launch") as mock_launch,
    ):
        from session_buddy.cli.base import start_server_handler

        start_server_handler()

    secrets_path = mock_launch.call_args.kwargs["secrets_path"]
    assert isinstance(secrets_path, Path)
    assert secrets_path == Path.home() / ".config" / "secrets.env"
    assert str(secrets_path).endswith(".config/secrets.env")


@pytest.mark.parametrize(
    ("headers", "expected_status"),
    [
        pytest.param({}, 200, id="native-client"),
        pytest.param({"Host": "untrusted.invalid:8678"}, 421, id="untrusted-host"),
        pytest.param(
            {"Origin": "http://untrusted.invalid"}, 403, id="untrusted-origin"
        ),
    ],
)
def test_default_http_start_validates_host_and_origin(
    monkeypatch: pytest.MonkeyPatch, headers: dict[str, str], expected_status: int
) -> None:
    """Check the actual HTTP app built by the CLI without opening a listener."""
    import fastmcp
    from httpx2 import ASGITransport, AsyncClient
    from uvicorn import Server

    from session_buddy.cli.base import start_server_handler
    from session_buddy.server_optimized import mcp

    for name in (
        "http_host_origin_protection",
        "http_allowed_hosts",
        "http_allowed_origins",
    ):
        default = type(fastmcp.settings).model_fields[name].default
        monkeypatch.setattr(fastmcp.settings, name, default)

    async def check_app(uvicorn_server: Server) -> None:
        async with AsyncClient(
            transport=ASGITransport(app=uvicorn_server.config.app),
            base_url="http://127.0.0.1:8678",
        ) as client:
            response = await client.get("/healthz", headers=headers)
        assert response.status_code == expected_status

    with (
        patch("session_buddy.cli.base._port_holder", return_value=None),
        patch("session_buddy.mcp.oneiric_runtime.report_runtime_to_oneiric"),
        patch("mcp_common.server.launcher.load_secrets", return_value={}),
        patch.object(mcp, "_lifespan_manager", return_value=nullcontext()),
    ):
        monkeypatch.setattr(Server, "serve", check_app)
        start_server_handler()


# ---------------------------------------------------------------------------
# Health body shape — REQ-005 patch-not-register
# ---------------------------------------------------------------------------


def test_health_handler_emits_launcher_field() -> None:
    """PATCH the existing /health handler to emit
    ``body["launcher"] = "mcp_common.server.launcher@<version>"``.

    Trap C: this is a PATCH on the existing handler, NOT a duplicate
    ``@app.custom_route("/health", ...)`` registration. The test asserts
    the field is present and the version string is the canonical mcp-common
    version (so editable-install drift doesn't lie about the build).
    """
    import asyncio
    import json

    import mcp_common

    from session_buddy.server_optimized import health_check

    request = MagicMock()

    # Force the "not initialized" branch so the body returns deterministically
    # without pulling the signer singleton or running the aggregator.
    with patch(
        "session_buddy.mcp.signer_feed.get_signer_feed_state",
        return_value=None,
    ):
        response = asyncio.run(health_check(request))

    body = json.loads(response.body)
    assert body["launcher"] == (f"mcp_common.server.launcher@{mcp_common.__version__}")
