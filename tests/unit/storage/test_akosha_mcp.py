"""Unit tests for AkoshaMCPClient failed-connect cleanup and timeout config."""

from __future__ import annotations

import asyncio

import pytest
from mcp_common.clients import MCPClientError

from session_buddy.storage import akosha_mcp
from session_buddy.storage.akosha_mcp import AkoshaMCPClient


@pytest.mark.asyncio
async def test_anyio_connect_unwind_translated_and_cleaned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    close_calls = 0

    async def fail_enter(self) -> None:
        raise asyncio.CancelledError("Cancelled via cancel scope test")

    async def flaky_close(self) -> None:
        nonlocal close_calls
        close_calls += 1
        if close_calls == 1:
            raise asyncio.CancelledError("Cancelled via cancel scope close")

    monkeypatch.setattr(
        akosha_mcp._AkoshaMCPTransport, "__aenter__", fail_enter
    )
    monkeypatch.setattr(akosha_mcp._AkoshaMCPTransport, "aclose", flaky_close)

    client = AkoshaMCPClient("http://127.0.0.1:1/mcp", timeout=1.0)
    try:
        with pytest.raises(MCPClientError, match="connection failed"):
            await client.__aenter__()
        assert close_calls == 2
        assert asyncio.current_task().cancelling() == 0
    finally:
        await client.http_client.aclose()


@pytest.mark.asyncio
async def test_genuine_caller_cancellation_propagates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    close_calls = 0

    async def cancel_enter(self) -> None:
        raise asyncio.CancelledError("caller requested shutdown")

    async def noop_close(self) -> None:
        nonlocal close_calls
        close_calls += 1

    monkeypatch.setattr(akosha_mcp._AkoshaMCPTransport, "__aenter__", cancel_enter)
    monkeypatch.setattr(akosha_mcp._AkoshaMCPTransport, "aclose", noop_close)

    client = AkoshaMCPClient("http://127.0.0.1:1/mcp", timeout=1.0)
    try:
        with pytest.raises(asyncio.CancelledError):
            await client.__aenter__()
        assert close_calls == 1
    finally:
        await client.http_client.aclose()


@pytest.mark.asyncio
async def test_exception_group_connect_failure_translated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail_enter(self) -> None:
        raise ExceptionGroup("connect failure", [OSError("connection refused")])

    async def noop_close(self) -> None:
        return None

    monkeypatch.setattr(
        akosha_mcp._AkoshaMCPTransport, "__aenter__", fail_enter
    )
    monkeypatch.setattr(akosha_mcp._AkoshaMCPTransport, "aclose", noop_close)

    client = AkoshaMCPClient("http://127.0.0.1:1/mcp", timeout=1.0)
    try:
        with pytest.raises(MCPClientError, match="connection failed"):
            await client.__aenter__()
    finally:
        await client.http_client.aclose()


@pytest.mark.asyncio
async def test_timeout_configures_http_client() -> None:
    client = AkoshaMCPClient("http://localhost:8682/mcp", timeout=12.5)
    try:
        assert client.http_client.timeout.connect == 12.5
        assert client.http_client.timeout.read == 12.5
        assert client.http_client.timeout.write == 12.5
    finally:
        await client.http_client.aclose()
